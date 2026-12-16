"""Fase 3E E2E tests against PostgreSQL + RLS: preferences, mobile push & audit retention."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import httpx
from sqlalchemy import select, update

from app.connectors.mobile_push import MobilePushConnector
from app.core.security import create_access_token
from app.db.models import ActorType, AuditLog, Membership, MobilePushDevice, Organization, User
from app.db.session import tenant_session
from app.services.audit_query_service import AuditQueryService
from app.services.audit_service import record_audit
from app.services.notification_router import NotificationRouter


async def _make_role_auth(org_id: str, role: str) -> tuple[dict[str, str], str]:
    suffix = uuid.uuid4().hex[:10]
    user = User(
        email=f"{role.lower()}-{suffix}@fase3e.example",
        password_hash="not-used-in-api-tests",
        full_name=f"Fase3E {role}",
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


async def test_audit_retention_rbac_validation_and_persistence(tenant) -> None:
    client, owner_auth = tenant["client"], tenant["auth"]
    viewer_auth, _ = await _make_role_auth(tenant["org_id"], "VIEWER")
    member_auth, _ = await _make_role_auth(tenant["org_id"], "MEMBER")
    admin_auth, _ = await _make_role_auth(tenant["org_id"], "ADMIN")

    for non_admin in (viewer_auth, member_auth):
        assert (await client.get("/api/v1/audit/retention", headers=non_admin)).status_code == 403
        assert (
            await client.patch(
                "/api/v1/audit/retention",
                headers=non_admin,
                json={"retention_days": 90},
            )
        ).status_code == 403

    get_default = await client.get("/api/v1/audit/retention", headers=admin_auth)
    assert get_default.status_code == 200
    assert get_default.json() == {"retention_days": 0, "auto_purge_enabled": False}

    # Strict validation: reject 1..29 and booleans
    for bad_days in (15, 29, True, False, 3651):
        bad_resp = await client.patch(
            "/api/v1/audit/retention",
            headers=admin_auth,
            json={"retention_days": bad_days},
        )
        assert bad_resp.status_code == 422

    # Update to 90 days -> persisted in Organization.settings + AuditLog entry
    upd_resp = await client.patch(
        "/api/v1/audit/retention",
        headers=owner_auth,
        json={"retention_days": 90},
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json() == {"retention_days": 90, "auto_purge_enabled": True}

    async with tenant_session(tenant["org_id"]) as session:
        org = await session.get(Organization, uuid.UUID(tenant["org_id"]))
        assert org is not None
        assert org.settings.get("audit_retention") == {"retention_days": 90}

    logs_resp = await client.get(
        "/api/v1/audit/logs",
        headers=owner_auth,
        params={"action": "audit.retention_updated"},
    )
    assert logs_resp.status_code == 200
    assert logs_resp.json()["total"] >= 1


async def test_preferences_and_mobile_devices_tenant_isolation_and_router_suppression(
    tenant,
    second_tenant,
) -> None:
    client = tenant["client"]
    auth1 = tenant["auth"]
    auth2 = second_tenant["auth"]

    # Upsert quiet hours covering current hour in tenant 1
    now_utc = datetime.now(UTC)
    quiet_start = (now_utc - timedelta(hours=1)).strftime("%H:%M")
    quiet_end = (now_utc + timedelta(hours=2)).strftime("%H:%M")
    pref_resp = await client.put(
        "/api/v1/notifications/preferences",
        headers=auth1,
        json={
            "channels_enabled": {"in_app": True, "email": True, "slack": True, "push": True},
            "quiet_hours_enabled": True,
            "quiet_start": quiet_start,
            "quiet_end": quiet_end,
            "timezone": "UTC",
            "bypass_critical_hitl": True,
        },
    )
    assert pref_resp.status_code == 200, pref_resp.text
    assert pref_resp.json()["quiet_hours_enabled"] is True

    # Register mobile device -> token must be masked
    raw_token = f"ExponentPushToken[e2e-secret-{uuid.uuid4().hex[:12]}]"
    dev_resp = await client.post(
        "/api/v1/notifications/devices",
        headers=auth1,
        json={
            "platform": "expo",
            "token": raw_token,
            "device_name": "E2E Phone",
            "app_version": "1.5.0",
        },
    )
    assert dev_resp.status_code == 201, dev_resp.text
    device_payload = dev_resp.json()
    device_id = device_payload["id"]
    assert "token" not in device_payload
    assert raw_token not in device_payload["token_masked"]

    # Second tenant cannot list or delete tenant 1's device (RLS + org_id/user_id scope)
    list_t2 = await client.get("/api/v1/notifications/devices", headers=auth2)
    assert list_t2.status_code == 200
    assert all(d["id"] != device_id for d in list_t2.json())
    assert (
        await client.delete(f"/api/v1/notifications/devices/{device_id}", headers=auth2)
    ).status_code == 404

    # Dispatch via NotificationRouter during quiet hours:
    # 1) general -> in_app persisted, push suppressed with quiet_hours_active
    # 2) approval -> bypass_critical_hitl=True allows push, DeviceNotRegistered deactivates device
    def expo_unregistered_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "status": "error",
                        "message": "Device not registered",
                        "details": {"error": "DeviceNotRegistered"},
                    }
                ]
            },
        )

    async with tenant_session(tenant["org_id"]) as session:
        router = NotificationRouter(session, tenant["org_id"])
        quiet_res = await router.dispatch(
            user_id=tenant["user_id"],
            title="E2E Quiet Test",
            body="Should suppress push",
            category="general",
            channels=["in_app", "push"],
            now=now_utc,
        )
        quiet_map = {r.channel: r for r in quiet_res}
        assert quiet_map["in_app"].ok is True
        assert quiet_map["push"].ok is False
        assert quiet_map["push"].detail == "quiet_hours_active"

        transport = httpx.MockTransport(expo_unregistered_handler)
        async with httpx.AsyncClient(transport=transport) as mock_http:
            with patch("app.services.notification_router.MobilePushConnector") as cls_mock:
                cls_mock.return_value = MobilePushConnector(client=mock_http)
                await router.dispatch(
                    user_id=tenant["user_id"],
                    title="E2E HITL Approval",
                    body="Bypass quiet hours",
                    category="approval",
                    channels=["in_app", "push"],
                    now=now_utc,
                )

    async with tenant_session(tenant["org_id"]) as session:
        stored_device = await session.get(MobilePushDevice, uuid.UUID(device_id))
        assert stored_device is not None
        assert stored_device.is_active is False

    # Cleanup device via API
    del_resp = await client.delete(f"/api/v1/notifications/devices/{device_id}", headers=auth1)
    assert del_resp.status_code == 204


async def test_audit_purge_expired_logs_respects_rls_isolation(tenant, second_tenant) -> None:
    org1_id = tenant["org_id"]
    org2_id = second_tenant["org_id"]
    old_ts = datetime.now(UTC) - timedelta(days=120)

    async with tenant_session(org1_id) as session:
        old_entry = await record_audit(
            session,
            org_id=org1_id,
            actor_type=ActorType.SYSTEM.value,
            action="e2e.old_org1",
            resource_type="task",
            data={"marker": "old-org1"},
        )
        await session.execute(
            update(AuditLog).where(AuditLog.id == old_entry.id).values(created_at=old_ts)
        )

    async with tenant_session(org2_id) as session:
        other_old = await record_audit(
            session,
            org_id=org2_id,
            actor_type=ActorType.SYSTEM.value,
            action="e2e.old_org2",
            resource_type="task",
            data={"marker": "old-org2"},
        )
        await session.execute(
            update(AuditLog).where(AuditLog.id == other_old.id).values(created_at=old_ts)
        )
        other_old_id = other_old.id

    async with tenant_session(org1_id) as session:
        deleted = await AuditQueryService(session, org1_id).purge_expired_logs(90)
        assert deleted >= 1
        purged_event = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.org_id == uuid.UUID(org1_id),
                    AuditLog.action == "audit.purged",
                )
            )
        ).scalar_one_or_none()
        assert purged_event is not None

    # Tenant 2's old audit log must remain intact
    async with tenant_session(org2_id) as session:
        still_there = await session.get(AuditLog, other_old_id)
        assert still_there is not None
