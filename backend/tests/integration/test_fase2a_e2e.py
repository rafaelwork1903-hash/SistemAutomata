"""Fase 2A E2E coverage: DLQ isolation/RBAC/capture and digest administration."""

from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from unittest.mock import AsyncMock, patch

from sqlalchemy import func, select

from app.core.security import create_access_token
from app.db.models import AuditLog, Membership, Organization, User, WebhookDelivery
from app.db.session import SessionLocal, tenant_session
from app.services.notification_router import DispatchResult
from app.services.webhook_dlq import WebhookDLQService


def _sign_github(secret: str, body: bytes, event: str) -> dict[str, str]:
    signature = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return {
        "X-Hub-Signature-256": signature,
        "X-GitHub-Event": event,
        "Content-Type": "application/json",
    }


async def _make_role_auth(org_id: str, role: str) -> tuple[dict[str, str], str]:
    """Create a user with one membership and mint an org-scoped access token."""
    suffix = uuid.uuid4().hex[:10]
    user = User(
        email=f"{role.lower()}-{suffix}@fase2a.example",
        password_hash="not-used-in-api-tests",
        full_name=f"Fase2A {role}",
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


async def _seed_delivery(org_id: str, provider: str = "github") -> WebhookDelivery:
    async with tenant_session(org_id) as session:
        service = WebhookDLQService(session, org_id)
        delivery = await service.enqueue_failed(
            provider=provider,
            event_type="pull_request",
            endpoint_path=f"/api/v1/webhooks/github/{provider}",
            payload={"action": "opened"},
            error="integration failed",
            headers={"content-type": "application/json", "x-github-event": "pull_request"},
        )
        return delivery


async def test_webhook_deliveries_are_rls_isolated_between_tenants(
    tenant, second_tenant
) -> None:
    tenant_delivery = await _seed_delivery(tenant["org_id"])
    other_delivery = await _seed_delivery(second_tenant["org_id"])

    async with tenant_session(tenant["org_id"]) as session:
        visible = (await session.execute(select(WebhookDelivery))).scalars().all()
        assert [row.id for row in visible] == [tenant_delivery.id]
        assert all(row.org_id == uuid.UUID(tenant["org_id"]) for row in visible)

    async with tenant_session(second_tenant["org_id"]) as session:
        visible = (await session.execute(select(WebhookDelivery))).scalars().all()
        assert [row.id for row in visible] == [other_delivery.id]
        assert all(row.org_id == uuid.UUID(second_tenant["org_id"]) for row in visible)

    async with SessionLocal() as session:
        count = (
            await session.execute(select(func.count()).select_from(WebhookDelivery))
        ).scalar_one()
        assert count == 0

    listed = await tenant["client"].get("/api/v1/webhooks/dlq", headers=tenant["auth"])
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == str(tenant_delivery.id)

    other_listed = await second_tenant["client"].get(
        "/api/v1/webhooks/dlq", headers=second_tenant["auth"]
    )
    assert other_listed.status_code == 200
    assert other_listed.json()["total"] == 1
    assert other_listed.json()["items"][0]["id"] == str(other_delivery.id)

    cross_retry = await tenant["client"].post(
        f"/api/v1/webhooks/dlq/{other_delivery.id}/retry", headers=tenant["auth"]
    )
    assert cross_retry.status_code == 404
    cross_delete = await tenant["client"].delete(
        f"/api/v1/webhooks/dlq/{other_delivery.id}", headers=tenant["auth"]
    )
    assert cross_delete.status_code == 404


async def test_dlq_admin_endpoints_enforce_rbac(tenant) -> None:
    delivery = await _seed_delivery(tenant["org_id"])
    member_auth, _ = await _make_role_auth(tenant["org_id"], "MEMBER")
    viewer_auth, _ = await _make_role_auth(tenant["org_id"], "VIEWER")
    admin_auth, _ = await _make_role_auth(tenant["org_id"], "ADMIN")

    for forbidden_auth in (member_auth, viewer_auth):
        assert (
            await tenant["client"].get(
                "/api/v1/webhooks/dlq", headers=forbidden_auth
            )
        ).status_code == 403
        assert (
            await tenant["client"].post(
                f"/api/v1/webhooks/dlq/{delivery.id}/retry", headers=forbidden_auth
            )
        ).status_code == 403
        assert (
            await tenant["client"].delete(
                f"/api/v1/webhooks/dlq/{delivery.id}", headers=forbidden_auth
            )
        ).status_code == 403

    admin_list = await tenant["client"].get("/api/v1/webhooks/dlq", headers=admin_auth)
    assert admin_list.status_code == 200
    admin_retry = await tenant["client"].post(
        f"/api/v1/webhooks/dlq/{delivery.id}/retry", headers=admin_auth
    )
    assert admin_retry.status_code == 202
    admin_delete = await tenant["client"].delete(
        f"/api/v1/webhooks/dlq/{delivery.id}", headers=admin_auth
    )
    assert admin_delete.status_code == 204

    owner_delivery = await _seed_delivery(tenant["org_id"])
    owner_list = await tenant["client"].get(
        "/api/v1/webhooks/dlq", headers=tenant["auth"]
    )
    assert owner_list.status_code == 200
    owner_retry = await tenant["client"].post(
        f"/api/v1/webhooks/dlq/{owner_delivery.id}/retry", headers=tenant["auth"]
    )
    assert owner_retry.status_code == 202
    owner_delete = await tenant["client"].delete(
        f"/api/v1/webhooks/dlq/{owner_delivery.id}", headers=tenant["auth"]
    )
    assert owner_delete.status_code == 204


async def test_github_failure_captures_dlq_and_manual_retry_is_audited(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    webhook_secret = "fase2a-github-webhook-secret"
    created = await client.post(
        "/api/v1/integrations",
        headers=auth,
        json={
            "provider": "github",
            "name": "GitHub Fase 2A",
            "config": {"webhook_secret": webhook_secret},
            "secret": "github-fake-secret",
        },
    )
    assert created.status_code == 201
    org = await client.get("/api/v1/orgs/current", headers=auth)
    org_slug = org.json()["slug"]

    # ``repository`` must be a mapping; the truthy list triggers a real handler
    # failure and exercises the production capture path without mocking it.
    body = json.dumps({"action": "opened", "repository": [1]}).encode()
    response = await client.post(
        f"/api/v1/webhooks/github/{org_slug}",
        content=body,
        headers=_sign_github(webhook_secret, body, "pull_request"),
    )
    assert response.status_code == 500

    async with tenant_session(tenant["org_id"]) as session:
        delivery = (
            await session.execute(select(WebhookDelivery).order_by(WebhookDelivery.created_at.desc()))
        ).scalar_one()
        assert delivery.provider == "github"
        assert delivery.event_type == "pull_request"
        assert delivery.endpoint_path == f"/api/v1/webhooks/github/{org_slug}"
        assert delivery.payload == {"action": "opened", "repository": [1]}
        assert delivery.status == "pending"
        assert delivery.attempts == 1
        assert delivery.next_retry_at is not None
        assert delivery.headers["x-github-event"] == "pull_request"
        assert "x-hub-signature-256" not in delivery.headers
        assert "authorization" not in delivery.headers

        capture_logs = (
            await session.execute(
                select(AuditLog).where(AuditLog.action == "webhook.captured_dlq")
            )
        ).scalars().all()
        assert len(capture_logs) == 1
        assert capture_logs[0].resource_id == str(delivery.id)

    with patch(
        "app.api.v1.webhooks.replay_webhook_delivery", new=AsyncMock()
    ) as replay:
        retried = await client.post(
            f"/api/v1/webhooks/dlq/{delivery.id}/retry", headers=auth
        )
    assert retried.status_code == 202
    assert retried.json()["status"] == "succeeded"
    replay.assert_awaited_once()

    async with tenant_session(tenant["org_id"]) as session:
        delivery = await session.get(WebhookDelivery, delivery.id)
        assert delivery is not None
        assert delivery.status == "succeeded"
        assert delivery.processed_at is not None
        assert delivery.next_retry_at is None

        retry_logs = (
            await session.execute(
                select(AuditLog).where(AuditLog.action == "webhook.dlq.retried")
            )
        ).scalars().all()
        assert len(retry_logs) == 1
        assert retry_logs[0].resource_id == str(delivery.id)
        assert str(retry_logs[0].actor_user_id) == tenant["user_id"]


async def test_digest_send_enforces_admin_and_records_audit(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    member_auth, _ = await _make_role_auth(tenant["org_id"], "MEMBER")
    viewer_auth, _ = await _make_role_auth(tenant["org_id"], "VIEWER")
    admin_auth, admin_user_id = await _make_role_auth(tenant["org_id"], "ADMIN")

    dispatch = AsyncMock(
        return_value=[DispatchResult(channel="in_app", ok=True, detail=None)]
    )
    with patch.multiple(
        "app.services.digest_service.settings",
        gemini_api_key="",
        openai_api_key="",
        anthropic_api_key="",
    ), patch(
        "app.services.digest_service.NotificationRouter.dispatch", new=dispatch
    ):
        assert (
            await client.post(
                "/api/v1/orgs/digest/send",
                headers=member_auth,
                params=[("channels", "in_app")],
            )
        ).status_code == 403
        assert (
            await client.post(
                "/api/v1/orgs/digest/send",
                headers=viewer_auth,
                params=[("channels", "in_app")],
            )
        ).status_code == 403

        admin_response = await client.post(
            "/api/v1/orgs/digest/send",
            headers=admin_auth,
            params=[("channels", "in_app")],
        )
        assert admin_response.status_code == 202
        assert admin_response.json()["digest"]["metrics"]["tasks_created"] == 0
        assert admin_response.json()["digest"]["llm"] is None

        owner_response = await client.post(
            "/api/v1/orgs/digest/send",
            headers=auth,
            params=[("channels", "in_app")],
        )
        assert owner_response.status_code == 202

    assert dispatch.await_count == 4  # admin + owner recipients for each send

    async with tenant_session(tenant["org_id"]) as session:
        digest_logs = (
            await session.execute(
                select(AuditLog).where(AuditLog.action == "digest.sent")
            )
        ).scalars().all()
        assert len(digest_logs) == 2
        admin_log = next(log for log in digest_logs if str(log.actor_user_id) == admin_user_id)
        assert admin_log.resource_type == "organization"
        assert admin_log.resource_id == tenant["org_id"]
        assert admin_log.data["channels"] == ["in_app"]
        assert admin_log.data["window_hours"] == 24
        assert admin_log.data["recipients"] == 2

        organization = await session.get(Organization, uuid.UUID(tenant["org_id"]))
        assert organization is not None
        assert organization.settings["digest"]["last_sent_at"]
