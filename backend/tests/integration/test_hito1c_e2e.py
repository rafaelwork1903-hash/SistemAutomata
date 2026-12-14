"""Integration tests for Hito 1C (AuditLog RLS, Slack/GitHub webhooks, WorkflowServices)."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from unittest.mock import AsyncMock, patch
from urllib.parse import urlencode

from sqlalchemy import select

from app.ai.agent_runtime import RuntimeDeps
from app.connectors.base import ConnectorResult
from app.db.models import AuditLog, Organization
from app.db.session import tenant_session
from app.services.notification_router import DispatchResult
from tests.integration.test_api_flow import FakeLLM


def _sign_slack(secret: str, body: bytes, timestamp: str | None = None) -> dict[str, str]:
    ts = timestamp or str(int(time.time()))
    sig = "v0=" + hmac.new(secret.encode(), f"v0:{ts}:".encode() + body, hashlib.sha256).hexdigest()
    return {
        "X-Slack-Request-Timestamp": ts,
        "X-Slack-Signature": sig,
        "Content-Type": "application/x-www-form-urlencoded",
    }


def _sign_github(secret: str, body: bytes, event: str) -> dict[str, str]:
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return {
        "X-Hub-Signature-256": sig,
        "X-GitHub-Event": event,
        "Content-Type": "application/json",
    }


async def _org_slug(org_id: str) -> str:
    from app.db.session import SessionLocal

    async with SessionLocal() as session:
        org = await session.get(Organization, uuid.UUID(org_id))
        assert org is not None
        return org.slug


async def test_audit_log_persists_and_is_rls_isolated(tenant, second_tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    created = await client.post(
        "/api/v1/tasks",
        headers=auth,
        json={"title": "Audited task", "assignee_type": "human"},
    )
    assert created.status_code == 201

    async with tenant_session(tenant["org_id"]) as session:
        logs = (await session.execute(select(AuditLog))).scalars().all()
        assert any(log.action == "task.created" for log in logs)

    async with tenant_session(second_tenant["org_id"]) as other_session:
        other_logs = (await other_session.execute(select(AuditLog))).scalars().all()
        assert len(other_logs) == 0


async def test_slack_commands_and_hitl_interaction_webhooks(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    org_slug = await _org_slug(tenant["org_id"])
    signing_secret = "slack-signing-test-secret"

    reg_int = await client.post(
        "/api/v1/integrations",
        headers=auth,
        json={
            "provider": "slack",
            "name": "Slack Workspace",
            "config": {"signing_secret": signing_secret},
            "secret": "xoxb-fake-token",
        },
    )
    assert reg_int.status_code == 201

    # Invalid signature rejected
    bad_body = urlencode({"text": "help", "user_id": "U1"}).encode()
    bad_res = await client.post(
        f"/api/v1/webhooks/slack/commands/{org_slug}",
        content=bad_body,
        headers={"X-Slack-Request-Timestamp": str(int(time.time())), "X-Slack-Signature": "v0=bad"},
    )
    assert bad_res.status_code == 401

    # /automata task <title>
    task_body = urlencode({"text": "task Revisar factura 102", "user_id": "U1"}).encode()
    task_res = await client.post(
        f"/api/v1/webhooks/slack/commands/{org_slug}",
        content=task_body,
        headers=_sign_slack(signing_secret, task_body),
    )
    assert task_res.status_code == 200
    assert "Revisar factura 102" in task_res.json()["text"]

    # Create paused HITL approval via API and approve it via Slack interaction button
    ai_task = (
        await client.post(
            "/api/v1/tasks",
            headers=auth,
            json={"title": "Slack HITL", "assignee_type": "agent", "agent_label_authorized": True},
        )
    ).json()
    with patch("app.api.v1.agents._deps", return_value=RuntimeDeps(llm=FakeLLM(ai_task["id"]))):
        run = (await client.post("/api/v1/agents/runs", headers=auth, json={"task_id": ai_task["id"]})).json()
    assert run["status"] == "waiting_approval"
    approval = (await client.get("/api/v1/approvals?status=pending", headers=auth)).json()["items"][0]

    interaction_payload = json.dumps(
        {
            "user": {"id": "U1", "username": "rafael"},
            "actions": [{"action_id": "approve_action", "value": approval["id"]}],
        }
    )
    inter_body = urlencode({"payload": interaction_payload}).encode()
    with patch(
        "app.ai.tool_executor.GenericHTTPConnector.call",
        return_value=ConnectorResult(ok=True, data={"ping": "pong"}, status_code=200),
    ):
        inter_res = await client.post(
            f"/api/v1/webhooks/slack/interactions/{org_slug}",
            content=inter_body,
            headers=_sign_slack(signing_secret, inter_body),
        )
    assert inter_res.status_code == 200
    assert "approved" in inter_res.json()["text"]

    final_run = (await client.get(f"/api/v1/agents/runs/{run['id']}", headers=auth)).json()
    assert final_run["status"] == "succeeded"


async def test_github_webhook_creates_ci_task_and_runs_workflow(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    org_slug = await _org_slug(tenant["org_id"])
    webhook_secret = "gh-webhook-secret"

    reg_int = await client.post(
        "/api/v1/integrations",
        headers=auth,
        json={
            "provider": "github",
            "name": "GitHub Org",
            "config": {"webhook_secret": webhook_secret},
            "secret": "ghp_fake",
        },
    )
    assert reg_int.status_code == 201

    # Active workflow triggered by GitHub webhook
    wf = await client.post(
        "/api/v1/workflows",
        headers=auth,
        json={
            "name": "GH PR Notify",
            "trigger_type": "webhook",
            "definition": {
                "nodes": [
                    {"id": "t", "type": "webhook_trigger", "config": {"source": "github"}},
                    {
                        "id": "n",
                        "type": "notify_user",
                        "config": {"user_id": tenant["user_id"], "title": "PR #{{input.pr_number}}"},
                    },
                ],
                "edges": [{"source": "t", "target": "n"}],
            },
        },
    )
    assert wf.status_code == 201

    bad = await client.post(
        f"/api/v1/webhooks/github/{org_slug}",
        content=b"{}",
        headers={"X-Hub-Signature-256": "sha256=invalid", "X-GitHub-Event": "pull_request"},
    )
    assert bad.status_code == 401

    pr_body = json.dumps(
        {
            "action": "opened",
            "repository": {"full_name": "acme/web"},
            "pull_request": {"number": 15, "title": "Add auth", "html_url": "https://github.com/acme/web/pull/15"},
        }
    ).encode()
    pr_res = await client.post(
        f"/api/v1/webhooks/github/{org_slug}",
        content=pr_body,
        headers=_sign_github(webhook_secret, pr_body, "pull_request"),
    )
    assert pr_res.status_code == 202
    assert len(pr_res.json()["triggered_runs"]) == 1

    ci_body = json.dumps(
        {
            "action": "completed",
            "repository": {"full_name": "acme/web"},
            "workflow_run": {"name": "CI", "conclusion": "failure", "html_url": "https://github.com/acme/web/actions/runs/1"},
        }
    ).encode()
    ci_res = await client.post(
        f"/api/v1/webhooks/github/{org_slug}",
        content=ci_body,
        headers=_sign_github(webhook_secret, ci_body, "workflow_run"),
    )
    assert ci_res.status_code == 202
    assert ci_res.json()["created_task_id"] is not None


async def test_workflow_notify_user_node_wired(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    wf = await client.post(
        "/api/v1/workflows",
        headers=auth,
        json={
            "name": "Notify test",
            "trigger_type": "manual",
            "definition": {
                "nodes": [
                    {"id": "t", "type": "manual_trigger", "config": {}},
                    {
                        "id": "n",
                        "type": "notify_user",
                        "config": {
                            "user_id": "{{input.user_id}}",
                            "title": "Hola {{input.who}}",
                            "channels": ["in_app"],
                        },
                    },
                ],
                "edges": [{"source": "t", "target": "n"}],
            },
        },
    )
    assert wf.status_code == 201
    wf_id = wf.json()["id"]

    run_res = await client.post(
        f"/api/v1/workflows/{wf_id}/runs",
        headers=auth,
        json={"input": {"user_id": tenant["user_id"], "who": "Equipo"}},
    )
    assert run_res.status_code == 202
    assert run_res.json()["status"] == "succeeded"


async def test_profile_update_trims_name_persists_and_records_audit(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]

    response = await client.patch(
        "/api/v1/auth/me",
        headers=auth,
        json={"full_name": "  Ada Lovelace  "},
    )
    assert response.status_code == 200
    assert response.json()["id"] == tenant["user_id"]
    assert response.json()["full_name"] == "Ada Lovelace"

    blank = await client.patch(
        "/api/v1/auth/me",
        headers=auth,
        json={"full_name": "   "},
    )
    assert blank.status_code == 422

    current = await client.get("/api/v1/auth/me", headers=auth)
    assert current.status_code == 200
    assert current.json()["full_name"] == "Ada Lovelace"

    async with tenant_session(tenant["org_id"]) as session:
        log = (
            await session.execute(
                select(AuditLog).where(AuditLog.action == "user.profile_updated")
            )
        ).scalar_one()
        assert log.resource_type == "user"
        assert log.resource_id == tenant["user_id"]
        assert str(log.actor_user_id) == tenant["user_id"]


async def test_notification_test_deduplicates_channels_and_hides_connector_details(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    dispatch = AsyncMock(
        return_value=[
            DispatchResult(channel="in_app", ok=True),
            DispatchResult(channel="push", ok=False, detail="no push subscriptions"),
            DispatchResult(channel="email", ok=False, detail="smtp password=do-not-leak"),
        ]
    )

    with patch("app.api.v1.notifications.NotificationRouter.dispatch", new=dispatch):
        response = await client.post(
            "/api/v1/notifications/test",
            headers=auth,
            params=[
                ("channels", "in_app"),
                ("channels", "push"),
                ("channels", "email"),
                ("channels", "in_app"),
                ("channels", "push"),
            ],
        )

    assert response.status_code == 202
    assert response.json() == {
        "dispatched": [
            {"channel": "in_app", "ok": True, "detail": None},
            {"channel": "push", "ok": False, "detail": "no push subscriptions"},
            {"channel": "email", "ok": False, "detail": "dispatch_failed"},
        ]
    }
    assert "do-not-leak" not in response.text
    dispatch.assert_awaited_once()
    kwargs = dispatch.await_args.kwargs
    assert kwargs["user_id"] == uuid.UUID(tenant["user_id"])
    assert kwargs["channels"] == ["in_app", "push", "email"]
    assert kwargs["category"] == "test"
    assert kwargs["data"] == {"test": True}
