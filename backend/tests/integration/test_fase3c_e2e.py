"""Fase 3C E2E tests against PostgreSQL + RLS: Marketplace RBAC, install, 429 & isolation."""

from __future__ import annotations

import uuid

from sqlalchemy import select

from app.core.security import create_access_token
from app.db.models import AuditLog, Membership, User, Workflow, WorkflowTemplate
from app.db.session import tenant_session


async def _make_role_auth(org_id: str, role: str) -> tuple[dict[str, str], str]:
    suffix = uuid.uuid4().hex[:10]
    user = User(
        email=f"{role.lower()}-{suffix}@fase3c.example",
        password_hash="not-used-in-api-tests",
        full_name=f"Fase3C {role}",
        is_active=True,
    )
    async with tenant_session(org_id) as session:
        session.add(user)
        await session.flush()
        session.add(
            Membership(
                org_id=uuid.UUID(org_id),
                user_id=user.id,
                role=role,
                is_default=False,
            )
        )
        await session.flush()
        user_id = str(user.id)
    token = create_access_token(user_id, org_id, role)
    return {"Authorization": f"Bearer {token}"}, user_id


def _sample_definition() -> dict:
    return {
        "nodes": [
            {
                "id": "trigger",
                "type": "webhook_trigger",
                "label": "Webhook In",
                "config": {},
                "position": {"x": 0, "y": 0},
            },
            {
                "id": "notify",
                "type": "slack_message",
                "label": "Notify Ops",
                "config": {"channel": "#ops", "text": "Event: {{input.summary}}"},
                "position": {"x": 220, "y": 0},
            },
        ],
        "edges": [{"source": "trigger", "target": "notify"}],
    }


async def test_marketplace_rbac_and_catalog_filtering(tenant) -> None:
    client, owner_auth = tenant["client"], tenant["auth"]
    member_auth, _ = await _make_role_auth(tenant["org_id"], "MEMBER")
    viewer_auth, _ = await _make_role_auth(tenant["org_id"], "VIEWER")
    admin_auth, _ = await _make_role_auth(tenant["org_id"], "ADMIN")

    # All authenticated roles can list unified catalog (4 system templates by default)
    for role_auth in (viewer_auth, member_auth, admin_auth, owner_auth):
        list_resp = await client.get("/api/v1/marketplace/templates", headers=role_auth)
        assert list_resp.status_code == 200, list_resp.text
        items = list_resp.json()
        assert len(items) >= 4
        assert any(item["template_ref"] == "incident_to_linear" for item in items)

    # Non-admins cannot query include_unpublished=true
    for non_admin in (viewer_auth, member_auth):
        assert (
            await client.get(
                "/api/v1/marketplace/templates?include_unpublished=true",
                headers=non_admin,
            )
        ).status_code == 403

        create_payload = {
            "slug": f"forbidden-{uuid.uuid4().hex[:6]}",
            "name": "Forbidden Template",
            "category": "operations",
            "definition": _sample_definition(),
        }
        assert (
            await client.post(
                "/api/v1/marketplace/templates", headers=non_admin, json=create_payload
            )
        ).status_code == 403
        assert (
            await client.post(
                "/api/v1/marketplace/templates/import",
                headers=non_admin,
                json={
                    "schema_version": "1.0",
                    "template": create_payload,
                },
            )
        ).status_code == 403

    # VIEWER cannot install a template (403); MEMBER can (201)
    assert (
        await client.post(
            "/api/v1/marketplace/templates/webhook_to_slack/install",
            headers=viewer_auth,
            json={"name": "Viewer Install Denied"},
        )
    ).status_code == 403

    member_install = await client.post(
        "/api/v1/marketplace/templates/webhook_to_slack/install",
        headers=member_auth,
        json={"name": "Member Installed Slack Flow"},
    )
    assert member_install.status_code == 201, member_install.text
    assert member_install.json()["name"] == "Member Installed Slack Flow"

    # ADMIN creates, patches (including unpublished), and deletes org template
    slug = f"admin-tpl-{uuid.uuid4().hex[:6]}"
    create_resp = await client.post(
        "/api/v1/marketplace/templates",
        headers=admin_auth,
        json={
            "slug": slug,
            "name": "Admin Ops Template",
            "description": "Created by admin",
            "category": "operations",
            "tags": ["ops", "slack"],
            "version": "1.0.0",
            "definition": _sample_definition(),
            "is_published": True,
        },
    )
    assert create_resp.status_code == 201, create_resp.text
    tpl_id = create_resp.json()["id"]

    # Non-admin cannot PATCH or DELETE org template
    assert (
        await client.patch(
            f"/api/v1/marketplace/templates/{tpl_id}",
            headers=member_auth,
            json={"version": "1.0.1"},
        )
    ).status_code == 403
    assert (
        await client.delete(
            f"/api/v1/marketplace/templates/{tpl_id}",
            headers=viewer_auth,
        )
    ).status_code == 403

    # ADMIN updates version and unpublishes -> hidden from MEMBER, visible to ADMIN
    patch_resp = await client.patch(
        f"/api/v1/marketplace/templates/{tpl_id}",
        headers=admin_auth,
        json={"version": "1.1.0", "is_published": False},
    )
    assert patch_resp.status_code == 200
    assert patch_resp.json()["version"] == "1.1.0"
    assert patch_resp.json()["is_published"] is False

    assert (
        await client.get(f"/api/v1/marketplace/templates/{tpl_id}", headers=member_auth)
    ).status_code == 404
    assert (
        await client.get(f"/api/v1/marketplace/templates/{tpl_id}", headers=admin_auth)
    ).status_code == 200

    del_resp = await client.delete(
        f"/api/v1/marketplace/templates/{tpl_id}", headers=admin_auth
    )
    assert del_resp.status_code == 204


async def test_publish_from_workflow_install_quota_429_and_audit(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    org_id = tenant["org_id"]

    # 1. Create a real workflow in the org
    wf_resp = await client.post(
        "/api/v1/workflows",
        headers=auth,
        json={
            "name": "ERP Invoice Sync",
            "description": "Synchronizes approved ERP invoices to Slack",
            "trigger_type": "webhook",
            "definition": _sample_definition(),
        },
    )
    assert wf_resp.status_code == 201, wf_resp.text
    source_wf_id = wf_resp.json()["id"]

    # 2. Publish workflow into Marketplace
    slug = f"erp-invoice-sync-{uuid.uuid4().hex[:6]}"
    pub_resp = await client.post(
        f"/api/v1/marketplace/templates/from-workflow/{source_wf_id}",
        headers=auth,
        json={
            "slug": slug,
            "category": "erp",
            "tags": ["erp", "billing"],
            "version": "1.0.0",
        },
    )
    assert pub_resp.status_code == 201, pub_resp.text
    tpl = pub_resp.json()
    tpl_id = tpl["id"]
    assert tpl["slug"] == slug
    assert tpl["category"] == "erp"
    assert tpl["required_integrations"] == ["slack"]
    assert tpl["install_count"] == 0

    # 3. Install template -> creates Workflow + increments install_count
    install_resp = await client.post(
        f"/api/v1/marketplace/templates/{tpl_id}/install",
        headers=auth,
        json={"name": "Cloned ERP Sync"},
    )
    assert install_resp.status_code == 201, install_resp.text
    cloned_wf_id = install_resp.json()["id"]
    assert install_resp.json()["name"] == "Cloned ERP Sync"

    detail_resp = await client.get(f"/api/v1/marketplace/templates/{tpl_id}", headers=auth)
    assert detail_resp.status_code == 200
    assert detail_resp.json()["install_count"] == 1

    # 4. Configure max_active_workflows = 2 (current active workflows = 2) -> next install MUST 429
    quota_resp = await client.patch(
        "/api/v1/observability/quotas",
        headers=auth,
        json={"max_active_workflows": 2},
    )
    assert quota_resp.status_code == 200, quota_resp.text

    blocked_install = await client.post(
        f"/api/v1/marketplace/templates/{tpl_id}/install",
        headers=auth,
        json={"name": "Should Exceed Quota"},
    )
    assert blocked_install.status_code == 429, blocked_install.text

    # Verify AuditLogs + Workflow + install_count intact under RLS
    async with tenant_session(org_id) as session:
        tpl_row = (
            await session.execute(
                select(WorkflowTemplate).where(WorkflowTemplate.id == uuid.UUID(tpl_id))
            )
        ).scalar_one()
        assert tpl_row.install_count == 1

        cloned_row = (
            await session.execute(select(Workflow).where(Workflow.id == uuid.UUID(cloned_wf_id)))
        ).scalar_one()
        assert cloned_row.name == "Cloned ERP Sync"

        audits = list(
            (
                await session.execute(
                    select(AuditLog.action).where(AuditLog.org_id == uuid.UUID(org_id))
                )
            ).scalars()
        )
        assert "marketplace.template_published" in audits
        assert "marketplace.template_installed" in audits


async def test_export_import_roundtrip_security_and_rls_isolation(tenant, second_tenant) -> None:
    client = tenant["client"]
    auth_a = tenant["auth"]
    auth_b = second_tenant["auth"]

    # Reject embedded secret, outer metadata secret, non-string metadata & cyclic DAG
    secret_resp = await client.post(
        "/api/v1/marketplace/templates",
        headers=auth_a,
        json={
            "slug": f"bad-secret-{uuid.uuid4().hex[:6]}",
            "name": "Leaks API Key",
            "category": "alerts",
            "definition": {
                "nodes": [
                    {
                        "id": "n1",
                        "type": "http_request",
                        "label": "Call",
                        "config": {"api_key": "sk-live-do-not-store"},
                    }
                ],
                "edges": [],
            },
        },
    )
    assert secret_resp.status_code == 422

    bad_meta_import = await client.post(
        "/api/v1/marketplace/templates/import",
        headers=auth_a,
        json={
            "schema_version": "1.0",
            "template": {
                "slug": f"bad-meta-{uuid.uuid4().hex[:6]}",
                "name": {"unexpected": "object"},
                "definition": _sample_definition(),
            },
        },
    )
    assert bad_meta_import.status_code == 422

    outer_secret_import = await client.post(
        "/api/v1/marketplace/templates/import",
        headers=auth_a,
        json={
            "schema_version": "1.0",
            "template": {
                "slug": f"outer-secret-{uuid.uuid4().hex[:6]}",
                "name": "Outer Secret Template",
                "api_key": "sk-live-outer-secret",
                "definition": _sample_definition(),
            },
        },
    )
    assert outer_secret_import.status_code == 422

    cyclic_import = await client.post(
        "/api/v1/marketplace/templates/import",
        headers=auth_a,
        json={
            "schema_version": "1.0",
            "template": {
                "slug": f"cyclic-{uuid.uuid4().hex[:6]}",
                "name": "Cyclic Flow",
                "category": "custom",
                "trigger_type": "manual",
                "version": "1.0.0",
                "definition": {
                    "nodes": [
                        {"id": "a", "type": "transform", "label": "A", "config": {}},
                        {"id": "b", "type": "transform", "label": "B", "config": {}},
                    ],
                    "edges": [
                        {"source": "a", "target": "b"},
                        {"source": "b", "target": "a"},
                    ],
                },
            },
        },
    )
    assert cyclic_import.status_code == 422

    # Create valid template in Tenant A
    slug_a = f"tenant-a-tpl-{uuid.uuid4().hex[:6]}"
    tpl_a = await client.post(
        "/api/v1/marketplace/templates",
        headers=auth_a,
        json={
            "slug": slug_a,
            "name": "Tenant A Private Template",
            "description": "Portable workflow",
            "category": "engineering",
            "tags": ["ci", "portable"],
            "version": "1.0.0",
            "definition": _sample_definition(),
        },
    )
    assert tpl_a.status_code == 201, tpl_a.text
    tpl_a_id = tpl_a.json()["id"]

    # Export JSON bundle from Tenant A
    export_resp = await client.get(
        f"/api/v1/marketplace/templates/{tpl_a_id}/export",
        headers=auth_a,
    )
    assert export_resp.status_code == 200, export_resp.text
    bundle = export_resp.json()
    assert bundle["schema_version"] == "1.0"
    assert bundle["template"]["slug"] == slug_a

    # Strict RLS isolation: Tenant B cannot see, export, patch, delete, or install Tenant A's tpl
    b_list = await client.get(
        "/api/v1/marketplace/templates?source=organization",
        headers=auth_b,
    )
    assert b_list.status_code == 200
    assert all(item["id"] != tpl_a_id for item in b_list.json())

    for method, url, kwargs in (
        ("get", f"/api/v1/marketplace/templates/{tpl_a_id}", {}),
        ("get", f"/api/v1/marketplace/templates/{slug_a}", {}),
        ("get", f"/api/v1/marketplace/templates/{tpl_a_id}/export", {}),
        ("patch", f"/api/v1/marketplace/templates/{tpl_a_id}", {"json": {"name": "Hijack"}}),
        ("delete", f"/api/v1/marketplace/templates/{tpl_a_id}", {}),
        ("post", f"/api/v1/marketplace/templates/{tpl_a_id}/install", {"json": {}}),
    ):
        resp = await getattr(client, method)(url, headers=auth_b, **kwargs)
        assert resp.status_code == 404, f"{method} {url} leaked across tenants: {resp.status_code}"

    # Tenant B imports the exported JSON bundle cleanly into its own isolated org
    import_resp = await client.post(
        "/api/v1/marketplace/templates/import",
        headers=auth_b,
        json=bundle,
    )
    assert import_resp.status_code == 201, import_resp.text
    imported_b = import_resp.json()
    assert imported_b["org_id"] == second_tenant["org_id"]
    assert imported_b["id"] != tpl_a_id
    assert imported_b["slug"] == slug_a
