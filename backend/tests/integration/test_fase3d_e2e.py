"""Fase 3D E2E tests against PostgreSQL + RLS: Audit Explorer, Export & Digest Config."""

from __future__ import annotations

import csv
import io
import uuid

from sqlalchemy import select

from app.core.security import create_access_token
from app.db.models import ActorType, AuditLog, Membership, User
from app.db.session import tenant_session
from app.services.audit_service import record_audit


async def _make_role_auth(org_id: str, role: str) -> tuple[dict[str, str], str]:
    suffix = uuid.uuid4().hex[:10]
    user = User(
        email=f"{role.lower()}-{suffix}@fase3d.example",
        password_hash="not-used-in-api-tests",
        full_name=f"Fase3D {role}",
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


async def test_audit_and_digest_rbac_enforcement(tenant) -> None:
    client, owner_auth = tenant["client"], tenant["auth"]
    viewer_auth, _ = await _make_role_auth(tenant["org_id"], "VIEWER")
    member_auth, _ = await _make_role_auth(tenant["org_id"], "MEMBER")
    admin_auth, _ = await _make_role_auth(tenant["org_id"], "ADMIN")

    for non_admin in (viewer_auth, member_auth):
        assert (await client.get("/api/v1/audit/logs", headers=non_admin)).status_code == 403
        assert (await client.get("/api/v1/audit/summary", headers=non_admin)).status_code == 403
        assert (
            await client.get("/api/v1/audit/export?fmt=csv", headers=non_admin)
        ).status_code == 403
        assert (
            await client.get("/api/v1/orgs/digest/config", headers=non_admin)
        ).status_code == 403
        assert (
            await client.patch(
                "/api/v1/orgs/digest/config",
                headers=non_admin,
                json={"enabled": True, "frequency": "daily", "channels": ["in_app"]},
            )
        ).status_code == 403

    for allowed_auth in (admin_auth, owner_auth):
        assert (await client.get("/api/v1/audit/logs", headers=allowed_auth)).status_code == 200
        assert (await client.get("/api/v1/audit/summary", headers=allowed_auth)).status_code == 200
        assert (
            await client.get("/api/v1/orgs/digest/config", headers=allowed_auth)
        ).status_code == 200


async def test_audit_filters_csv_formula_export_and_rls_isolation(
    tenant,
    second_tenant,
) -> None:
    client = tenant["client"]
    org1_id = tenant["org_id"]
    org2_id = second_tenant["org_id"]
    owner1_auth = tenant["auth"]
    owner2_auth = second_tenant["auth"]

    marker1 = f"org1-marker-{uuid.uuid4().hex[:8]}"
    marker2 = f"org2-secret-{uuid.uuid4().hex[:8]}"

    async with tenant_session(org1_id) as session:
        await record_audit(
            session,
            org_id=org1_id,
            actor_type="webhook",
            action="=CMD|calc",
            resource_type="webhook_delivery",
            resource_id="+100",
            detail=f"@SUM(1,2) {marker1}",
            data={"marker": marker1, "payload": "-1"},
        )

    async with tenant_session(org2_id) as session:
        await record_audit(
            session,
            org_id=org2_id,
            actor_type=ActorType.SYSTEM.value,
            action="org2.isolated_event",
            resource_type="task",
            resource_id="isolated-res",
            detail=marker2,
            data={"marker": marker2},
        )

    # Combined filters on tenant 1 match only the injected event
    resp = await client.get(
        "/api/v1/audit/logs",
        headers=owner1_auth,
        params={
            "actor_type": "webhook",
            "resource_type": "webhook_delivery",
            "search": marker1,
        },
    )
    assert resp.status_code == 200, resp.text
    page = resp.json()
    assert page["total"] == 1
    assert page["items"][0]["action"] == "=CMD|calc"

    # Tenant 2 must NEVER see tenant 1 entries (PostgreSQL RLS + explicit org_id)
    tenant2_logs = await client.get(
        "/api/v1/audit/logs",
        headers=owner2_auth,
        params={"search": marker1},
    )
    assert tenant2_logs.status_code == 200
    assert tenant2_logs.json()["total"] == 0

    # Tenant 1 must NEVER see tenant 2 entries
    tenant1_cross = await client.get(
        "/api/v1/audit/logs",
        headers=owner1_auth,
        params={"search": marker2},
    )
    assert tenant1_cross.status_code == 200
    assert tenant1_cross.json()["total"] == 0

    # Summary reflects events in tenant 1 window
    summary_resp = await client.get(
        "/api/v1/audit/summary", headers=owner1_auth, params={"hours": 24}
    )
    assert summary_resp.status_code == 200, summary_resp.text
    summary = summary_resp.json()
    assert summary["total_events"] >= 1
    assert summary["by_actor_type"].get("webhook", 0) >= 1

    # CSV export neutralizes formula cells and writes audit.exported
    csv_resp = await client.get(
        "/api/v1/audit/export",
        headers=owner1_auth,
        params={"fmt": "csv", "search": marker1},
    )
    assert csv_resp.status_code == 200, csv_resp.text
    assert "text/csv" in csv_resp.headers["content-type"]
    assert f'audit-logs-{org1_id}.csv' in csv_resp.headers["content-disposition"]
    parsed_csv = list(csv.reader(io.StringIO(csv_resp.text)))
    assert len(parsed_csv) == 2
    assert parsed_csv[1][4] == "'=CMD|calc"
    assert parsed_csv[1][6] == "'+100"
    assert parsed_csv[1][8].startswith("'@SUM(1,2)")

    # JSON export returns clean array and also logs audit.exported
    json_resp = await client.get(
        "/api/v1/audit/export",
        headers=owner1_auth,
        params={"fmt": "json", "search": marker1},
    )
    assert json_resp.status_code == 200, json_resp.text
    exported_rows = json_resp.json()
    assert len(exported_rows) == 1
    assert exported_rows[0]["action"] == "=CMD|calc"

    async with tenant_session(org1_id) as session:
        export_logs = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.org_id == uuid.UUID(org1_id),
                    AuditLog.action == "audit.exported",
                )
            )
        ).scalars().all()
        formats = {entry.data.get("format") for entry in export_logs}
        assert {"csv", "json"}.issubset(formats)


async def test_digest_config_persistence_and_audit_log(tenant, second_tenant) -> None:
    client = tenant["client"]
    org1_id = tenant["org_id"]
    owner1_auth = tenant["auth"]
    owner2_auth = second_tenant["auth"]

    # Reject enabled=True without channels
    invalid = await client.patch(
        "/api/v1/orgs/digest/config",
        headers=owner1_auth,
        json={"enabled": True, "frequency": "daily", "channels": []},
    )
    assert invalid.status_code == 422

    # Save valid digest config for tenant 1
    saved = await client.patch(
        "/api/v1/orgs/digest/config",
        headers=owner1_auth,
        json={"enabled": True, "frequency": "weekly", "channels": ["in_app", "slack"]},
    )
    assert saved.status_code == 200, saved.text
    assert saved.json() == {
        "enabled": True,
        "frequency": "weekly",
        "channels": ["in_app", "slack"],
        "last_sent_at": None,
    }

    # Tenant 2 retains independent default config
    org2_cfg = await client.get("/api/v1/orgs/digest/config", headers=owner2_auth)
    assert org2_cfg.status_code == 200
    assert org2_cfg.json()["enabled"] is False

    # Send manual digest updates last_sent_at and later config PATCH preserves it
    sent = await client.post("/api/v1/orgs/digest/send?window_hours=24", headers=owner1_auth)
    assert sent.status_code == 202, sent.text

    after_send = await client.get("/api/v1/orgs/digest/config", headers=owner1_auth)
    assert after_send.status_code == 200
    last_sent_at = after_send.json()["last_sent_at"]
    assert last_sent_at is not None

    patched_again = await client.patch(
        "/api/v1/orgs/digest/config",
        headers=owner1_auth,
        json={"enabled": False, "frequency": "daily", "channels": []},
    )
    assert patched_again.status_code == 200
    assert patched_again.json()["last_sent_at"] == last_sent_at

    # Verify audit trail recorded digest.config_updated
    async with tenant_session(org1_id) as session:
        logs = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.org_id == uuid.UUID(org1_id),
                    AuditLog.action == "digest.config_updated",
                )
            )
        ).scalars().all()
        assert len(logs) >= 2
