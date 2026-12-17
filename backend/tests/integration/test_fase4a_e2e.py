"""Fase 4A E2E tests against PostgreSQL + RLS: Sentinel & API Rate Limiting."""

from __future__ import annotations

import uuid
from unittest.mock import patch

from sqlalchemy import select

from app.core.config import settings
from app.core.rate_limit import default_rate_limiter
from app.core.security import create_access_token
from app.db.models import (
    ActorType,
    AgentRun,
    AuditLog,
    Membership,
    Notification,
    User,
    WebhookDelivery,
    WebhookDeliveryStatus,
)
from app.db.session import tenant_session
from app.services.sentinel_service import SentinelService


async def _make_role_auth(org_id: str, role: str) -> tuple[dict[str, str], str]:
    suffix = uuid.uuid4().hex[:10]
    user = User(
        email=f"{role.lower()}-{suffix}@fase4a.example",
        password_hash="not-used-in-api-tests",
        full_name=f"Fase4A {role}",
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


async def test_sentinel_endpoints_enforce_rbac_and_validation(tenant) -> None:
    client, owner_auth = tenant["client"], tenant["auth"]
    viewer_auth, _ = await _make_role_auth(tenant["org_id"], "VIEWER")
    member_auth, _ = await _make_role_auth(tenant["org_id"], "MEMBER")
    admin_auth, _ = await _make_role_auth(tenant["org_id"], "ADMIN")

    for non_admin in (viewer_auth, member_auth):
        assert (
            await client.get("/api/v1/orgs/sentinel/config", headers=non_admin)
        ).status_code == 403
        assert (
            await client.patch(
                "/api/v1/orgs/sentinel/config",
                headers=non_admin,
                json={"enabled": True},
            )
        ).status_code == 403
        assert (
            await client.post("/api/v1/orgs/sentinel/run", headers=non_admin)
        ).status_code == 403

    get_resp = await client.get("/api/v1/orgs/sentinel/config", headers=admin_auth)
    assert get_resp.status_code == 200
    assert get_resp.json()["enabled"] is False
    assert get_resp.json()["cooldown_minutes"] == 60

    # Strict validation: reject invalid cooldown bounds and booleans
    for bad_payload in (
        {"cooldown_minutes": 14},
        {"cooldown_minutes": 1441},
        {"cooldown_minutes": True},
        {"enabled": "true"},
    ):
        bad_resp = await client.patch(
            "/api/v1/orgs/sentinel/config",
            headers=owner_auth,
            json=bad_payload,
        )
        assert bad_resp.status_code == 422

    upd_resp = await client.patch(
        "/api/v1/orgs/sentinel/config",
        headers=owner_auth,
        json={
            "enabled": True,
            "monitor_dlq": True,
            "monitor_blocked_tasks": True,
            "monitor_failed_runs": True,
            "auto_launch_agent": True,
            "cooldown_minutes": 45,
        },
    )
    assert upd_resp.status_code == 200
    assert upd_resp.json()["enabled"] is True
    assert upd_resp.json()["cooldown_minutes"] == 45

    audit_resp = await client.get(
        "/api/v1/audit/logs",
        headers=owner_auth,
        params={"action": "sentinel.config_updated"},
    )
    assert audit_resp.status_code == 200
    assert audit_resp.json()["total"] >= 1


async def test_sentinel_run_linear_gate_cooldown_and_rls_isolation(
    tenant,
    second_tenant,
) -> None:
    client = tenant["client"]
    auth1 = tenant["auth"]
    auth2 = second_tenant["auth"]
    org1_id = tenant["org_id"]
    org2_id = second_tenant["org_id"]

    # Enable Sentinel with auto_launch_agent in tenant 1
    patch_resp = await client.patch(
        "/api/v1/orgs/sentinel/config",
        headers=auth1,
        json={
            "enabled": True,
            "monitor_dlq": True,
            "monitor_blocked_tasks": True,
            "monitor_failed_runs": True,
            "auto_launch_agent": True,
            "cooldown_minutes": 30,
        },
    )
    assert patch_resp.status_code == 200

    # Create human blocked task (never auto-launched),
    # unauthorized agent blocked task (never auto-launched),
    # authorized agent blocked task (MUST launch),
    # and healthy authorized agent todo task (must NEVER auto-launch).
    # Note: TaskCreate always starts in 'todo'; transition to 'blocked' via PATCH.
    human_resp = await client.post(
        "/api/v1/tasks",
        headers=auth1,
        json={"title": "Tarea humana bloqueada", "assignee_type": "human"},
    )
    assert human_resp.status_code == 201
    human_task_id = human_resp.json()["id"]
    assert (
        await client.patch(
            f"/api/v1/tasks/{human_task_id}",
            headers=auth1,
            json={"status": "blocked"},
        )
    ).status_code == 200

    unauth_resp = await client.post(
        "/api/v1/tasks",
        headers=auth1,
        json={"title": "Agente sin etiqueta", "assignee_type": "agent"},
    )
    assert unauth_resp.status_code == 201
    unauth_task_id = unauth_resp.json()["id"]
    assert (
        await client.patch(
            f"/api/v1/tasks/{unauth_task_id}",
            headers=auth1,
            json={"status": "blocked"},
        )
    ).status_code == 200

    auth_resp = await client.post(
        "/api/v1/tasks",
        headers=auth1,
        json={"title": "Agente autorizado", "assignee_type": "agent"},
    )
    assert auth_resp.status_code == 201
    auth_task_id = auth_resp.json()["id"]
    assert (
        await client.patch(
            f"/api/v1/tasks/{auth_task_id}",
            headers=auth1,
            json={"status": "blocked"},
        )
    ).status_code == 200
    assert (
        await client.post(
            f"/api/v1/tasks/{auth_task_id}/authorize-agent?authorized=true",
            headers=auth1,
        )
    ).status_code == 200

    healthy_resp = await client.post(
        "/api/v1/tasks",
        headers=auth1,
        json={"title": "Agente saludable todo", "assignee_type": "agent"},
    )
    assert healthy_resp.status_code == 201
    healthy_task_id = healthy_resp.json()["id"]
    assert (
        await client.post(
            f"/api/v1/tasks/{healthy_task_id}/authorize-agent?authorized=true",
            headers=auth1,
        )
    ).status_code == 200

    # Seed a dead_letter webhook in tenant 1 AND an isolated dead_letter webhook in tenant 2
    async with tenant_session(org1_id) as session:
        session.add(
            WebhookDelivery(
                org_id=uuid.UUID(org1_id),
                provider="github",
                event_type="pull_request",
                endpoint_path="/api/v1/webhooks/github",
                status=WebhookDeliveryStatus.DEAD_LETTER.value,
                attempts=5,
                max_attempts=5,
                last_error="Timeout in E2E",
            )
        )
    async with tenant_session(org2_id) as session:
        session.add(
            WebhookDelivery(
                org_id=uuid.UUID(org2_id),
                provider="slack",
                event_type="block_actions",
                endpoint_path="/api/v1/webhooks/slack",
                status=WebhookDeliveryStatus.DEAD_LETTER.value,
                attempts=5,
                max_attempts=5,
                last_error="Tenant2 DLQ",
            )
        )

    # Run Sentinel in tenant 1 -> detects only tenant 1 findings,
    # alerts admins, launches only auth_task_id
    run1 = await client.post("/api/v1/orgs/sentinel/run", headers=auth1)
    assert run1.status_code == 200, run1.text
    s1 = run1.json()
    assert s1["dlq_dead_letters"] == 1
    assert s1["blocked_tasks"] == 3
    assert s1["agents_launched"] == 1
    assert s1["launched_task_ids"] == [auth_task_id]
    assert human_task_id not in s1["launched_task_ids"]
    assert unauth_task_id not in s1["launched_task_ids"]
    assert healthy_task_id not in s1["launched_task_ids"]
    assert s1["alert_triggered"] is True
    assert s1["deduplicated_cooldown"] is False

    # Verify DB state: only auth_task_id received an AgentRun and tenant 2 stays untouched
    async with tenant_session(org1_id) as session:
        runs = (
            await session.execute(
                select(AgentRun).where(AgentRun.org_id == uuid.UUID(org1_id))
            )
        ).scalars().all()
        assert [str(r.task_id) for r in runs] == [auth_task_id]

        notifs = (
            await session.execute(
                select(Notification).where(
                    Notification.org_id == uuid.UUID(org1_id),
                    Notification.category == "sentinel",
                )
            )
        ).scalars().all()
        assert len(notifs) >= 1

        alert_audits = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.org_id == uuid.UUID(org1_id),
                    AuditLog.action == "sentinel.alert_triggered",
                    AuditLog.actor_type.in_([ActorType.USER.value, ActorType.SYSTEM.value]),
                )
            )
        ).scalars().all()
        assert len(alert_audits) == 1

    # Second immediate run -> deduplicated by cooldown and skips active task
    run2 = await client.post("/api/v1/orgs/sentinel/run", headers=auth1)
    assert run2.status_code == 200
    s2 = run2.json()
    assert s2["alert_triggered"] is False
    assert s2["deduplicated_cooldown"] is True
    assert s2["agents_launched"] == 0

    # Tenant 2 sees zero alerts/runs triggered by tenant 1
    run_t2 = await client.post("/api/v1/orgs/sentinel/run", headers=auth2)
    assert run_t2.status_code == 200
    assert run_t2.json()["dlq_dead_letters"] == 1
    assert run_t2.json()["blocked_tasks"] == 0

    # Scheduled sweep respects enabled flag (skips disabled tenant 2, analyzes enabled tenant 1)
    sweep_stats = await SentinelService.run_scheduled_sweep()
    assert sweep_stats["analyzed"] >= 1
    assert sweep_stats["skipped"] >= 1


async def test_api_rate_limiting_enforces_429_per_tenant_and_bypasses_health(
    tenant,
    second_tenant,
) -> None:
    client = tenant["client"]
    auth1 = tenant["auth"]
    auth2 = second_tenant["auth"]

    await default_rate_limiter.reset()
    with patch.object(settings, "rate_limit_requests_per_minute", 3):
        for expected_remaining in ("2", "1", "0"):
            ok_resp = await client.get("/api/v1/tasks", headers=auth1)
            assert ok_resp.status_code == 200
            assert ok_resp.headers.get("x-ratelimit-remaining") == expected_remaining

        limited = await client.get("/api/v1/tasks", headers=auth1)
        assert limited.status_code == 429
        assert int(limited.headers.get("retry-after", "0")) >= 1
        assert limited.headers.get("x-ratelimit-remaining") == "0"

        # Second tenant maintains an independent quota bucket
        t2_resp = await client.get("/api/v1/tasks", headers=auth2)
        assert t2_resp.status_code == 200
        assert t2_resp.headers.get("x-ratelimit-remaining") == "2"

        # /health and /metrics must never be rate limited
        assert (await client.get("/health")).status_code == 200
        assert (await client.get("/metrics")).status_code == 200
