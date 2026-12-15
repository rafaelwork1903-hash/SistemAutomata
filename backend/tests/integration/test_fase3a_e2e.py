"""Fase 3A E2E coverage: Observability RBAC, quota updates + AuditLog, HTTP 429 & RLS."""

from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

from sqlalchemy import select

from app.core.security import create_access_token
from app.db.models import AuditLog, Membership, User
from app.db.session import tenant_session
from app.services.sandbox_service import SandboxExecutionResult


async def _make_role_auth(org_id: str, role: str) -> tuple[dict[str, str], str]:
    suffix = uuid.uuid4().hex[:10]
    user = User(
        email=f"{role.lower()}-{suffix}@fase3a.example",
        password_hash="not-used-in-api-tests",
        full_name=f"Fase3A {role}",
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


async def test_observability_endpoints_enforce_rbac(tenant) -> None:
    client, owner_auth = tenant["client"], tenant["auth"]
    member_auth, _ = await _make_role_auth(tenant["org_id"], "MEMBER")
    viewer_auth, _ = await _make_role_auth(tenant["org_id"], "VIEWER")
    admin_auth, _ = await _make_role_auth(tenant["org_id"], "ADMIN")

    for forbidden_auth in (member_auth, viewer_auth):
        assert (
            await client.get("/api/v1/observability/summary", headers=forbidden_auth)
        ).status_code == 403
        assert (
            await client.get("/api/v1/observability/quotas", headers=forbidden_auth)
        ).status_code == 403
        assert (
            await client.patch(
                "/api/v1/observability/quotas",
                headers=forbidden_auth,
                json={"max_active_workflows": 10},
            )
        ).status_code == 403

    for allowed_auth in (admin_auth, owner_auth):
        summary_resp = await client.get("/api/v1/observability/summary", headers=allowed_auth)
        assert summary_resp.status_code == 200
        assert "x-request-id" in summary_resp.headers
        body = summary_resp.json()
        assert body["org_id"] == tenant["org_id"]
        assert body["window_days"] == 7
        assert "quotas" in body
        assert "http_metrics" in body

        quotas_resp = await client.get("/api/v1/observability/quotas", headers=allowed_auth)
        assert quotas_resp.status_code == 200
        assert quotas_resp.json()["quotas"]["max_active_workflows"] == 50


async def test_patch_quotas_persists_and_writes_audit_log(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]

    patch_resp = await client.patch(
        "/api/v1/observability/quotas",
        headers=auth,
        json={
            "max_agent_runs_per_month": 120,
            "max_sandbox_runs_per_month": 15,
            "max_active_workflows": 8,
        },
    )
    assert patch_resp.status_code == 200, patch_resp.text
    updated = patch_resp.json()
    assert updated["quotas"]["max_agent_runs_per_month"] == 120
    assert updated["quotas"]["max_sandbox_runs_per_month"] == 15
    assert updated["quotas"]["max_active_workflows"] == 8

    # Verify persistence across a separate GET request (INC-011 JSONB dirty check)
    get_resp = await client.get("/api/v1/observability/quotas", headers=auth)
    assert get_resp.status_code == 200
    assert get_resp.json()["quotas"]["max_sandbox_runs_per_month"] == 15
    assert get_resp.json()["quotas"]["max_active_workflows"] == 8

    async with tenant_session(tenant["org_id"]) as session:
        logs = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.action == "org.quotas_updated",
                    AuditLog.resource_type == "organization",
                    AuditLog.resource_id == tenant["org_id"],
                )
            )
        ).scalars().all()
        assert len(logs) == 1
        assert str(logs[0].actor_user_id) == tenant["user_id"]
        assert logs[0].data["updated"]["max_sandbox_runs_per_month"] == 15


async def test_quota_enforcement_returns_429_for_sandbox_and_workflows_with_rls_isolation(
    tenant, second_tenant
) -> None:
    client, auth = tenant["client"], tenant["auth"]

    # Configure tight quotas on tenant only: 1 sandbox run and 1 active workflow
    patch_resp = await client.patch(
        "/api/v1/observability/quotas",
        headers=auth,
        json={"max_sandbox_runs_per_month": 1, "max_active_workflows": 1},
    )
    assert patch_resp.status_code == 200

    # --- Sandbox quota enforcement (1st succeeds, 2nd returns 429) ---
    with (
        patch("app.services.sandbox_service.settings.sandbox_enabled", True),
        patch(
            "app.services.sandbox_service.DockerSandboxRunner.run",
            new=AsyncMock(
                return_value=SandboxExecutionResult(
                    exit_code=0, stdout="ok", stderr="", duration_ms=20
                )
            ),
        ),
        patch(
            "app.services.sandbox_service.DockerSandboxRunner.cleanup",
            new=AsyncMock(),
        ),
    ):
        first_sb = await client.post(
            "/api/v1/sandbox/exec",
            headers=auth,
            json={"commands": ["echo first"]},
        )
        assert first_sb.status_code == 200, first_sb.text

        second_sb = await client.post(
            "/api/v1/sandbox/exec",
            headers=auth,
            json={"commands": ["echo blocked"]},
        )
        assert second_sb.status_code == 429

    # --- Workflow quota enforcement (1st succeeds, 2nd & template return 429) ---
    wf_payload = {
        "name": "Quota Workflow 1",
        "description": "Initial active workflow",
        "trigger_type": "manual",
        "definition": {
            "nodes": [
                {
                    "id": "n1",
                    "type": "manual_trigger",
                    "label": "Start",
                    "config": {},
                }
            ],
            "edges": [],
        },
    }
    first_wf = await client.post("/api/v1/workflows", headers=auth, json=wf_payload)
    assert first_wf.status_code == 201, first_wf.text

    second_wf = await client.post(
        "/api/v1/workflows",
        headers=auth,
        json={**wf_payload, "name": "Quota Workflow 2"},
    )
    assert second_wf.status_code == 429

    tpl_wf = await client.post(
        "/api/v1/workflows/from-template/webhook_to_slack",
        headers=auth,
    )
    assert tpl_wf.status_code == 429

    # Deactivating wf1 allows creating wf2, but reactivating wf1 must be blocked with 429
    first_wf_id = first_wf.json()["id"]
    disable_resp = await client.patch(
        f"/api/v1/workflows/{first_wf_id}",
        headers=auth,
        json={"is_active": False},
    )
    assert disable_resp.status_code == 200
    replacement_wf = await client.post(
        "/api/v1/workflows",
        headers=auth,
        json={**wf_payload, "name": "Quota Workflow Replacement"},
    )
    assert replacement_wf.status_code == 201
    reactivate_resp = await client.patch(
        f"/api/v1/workflows/{first_wf_id}",
        headers=auth,
        json={"is_active": True},
    )
    assert reactivate_resp.status_code == 429

    # Boolean quota values must be rejected with 422 (StrictInt)
    bool_resp = await client.patch(
        "/api/v1/observability/quotas",
        headers=auth,
        json={"max_active_workflows": True},
    )
    assert bool_resp.status_code == 422

    # --- Tenant isolation: second_tenant is unaffected by tenant's limits & usage ---
    other_summary = await second_tenant["client"].get(
        "/api/v1/observability/summary", headers=second_tenant["auth"]
    )
    assert other_summary.status_code == 200
    other_body = other_summary.json()
    assert other_body["org_id"] == second_tenant["org_id"]
    assert other_body["quotas"]["usage"]["sandbox_runs"] == 0
    assert other_body["quotas"]["usage"]["workflows"] == 0
    assert other_body["quotas"]["quotas"]["max_active_workflows"] == 50

    other_wf = await second_tenant["client"].post(
        "/api/v1/workflows",
        headers=second_tenant["auth"],
        json={**wf_payload, "name": "Other Tenant Workflow"},
    )
    assert other_wf.status_code == 201

    # --- Setting 0 = unlimited restores workflow creation on tenant ---
    unlimited_resp = await client.patch(
        "/api/v1/observability/quotas",
        headers=auth,
        json={"max_active_workflows": 0},
    )
    assert unlimited_resp.status_code == 200
    third_wf = await client.post(
        "/api/v1/workflows",
        headers=auth,
        json={**wf_payload, "name": "Unlimited Workflow"},
    )
    assert third_wf.status_code == 201

    # --- Prometheus /metrics endpoint exposes aggregate metrics without tenant IDs ---
    metrics_resp = await client.get("/metrics")
    assert metrics_resp.status_code == 200
    assert "sistemautomata_http_requests_total" in metrics_resp.text
    assert tenant["org_id"] not in metrics_resp.text
    assert second_tenant["org_id"] not in metrics_resp.text
