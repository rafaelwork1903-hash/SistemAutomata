"""Unit coverage for Fase 2A: webhook DLQ behavior and scheduled digests."""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.api.v1.webhooks import _safe_headers, replay_webhook_delivery
from app.db.models import Organization, WebhookDelivery, WebhookDeliveryStatus
from app.services.digest_service import DigestService
from app.services.webhook_dlq import WebhookDLQService, next_retry_delay
from app.workers.arq_worker import WorkerSettings, digest_sweep, webhook_dlq_sweep


def _scalar_result(value: object) -> MagicMock:
    result = MagicMock()
    result.scalar_one.return_value = value
    return result


class _AsyncContext:
    def __init__(self, value: object):
        self.value = value

    async def __aenter__(self):
        return self.value

    async def __aexit__(self, *_args: object) -> None:
        return None


class TestWebhookDLQBehavior:
    @pytest.mark.parametrize(
        ("attempts", "expected"),
        [
            (1, 60),
            (2, 120),
            (3, 240),
            (6, 1920),
            (7, 3600),
            (8, 3600),
            (0, 60),
        ],
    )
    def test_next_retry_delay_is_exponential_and_capped(
        self, attempts: int, expected: int
    ) -> None:
        assert next_retry_delay(attempts) == expected

    async def test_retry_exhaustion_transitions_to_dead_letter(self) -> None:
        org_id = uuid.uuid4()
        delivery = WebhookDelivery(
            id=uuid.uuid4(),
            org_id=org_id,
            provider="github",
            event_type="pull_request",
            endpoint_path="/api/v1/webhooks/github/acme",
            headers={},
            payload={"action": "opened"},
            status=WebhookDeliveryStatus.RETRYING.value,
            attempts=2,
            max_attempts=3,
        )
        session = MagicMock()
        session.get = AsyncMock(return_value=delivery)
        session.flush = AsyncMock()
        processor = AsyncMock(side_effect=RuntimeError("still failing"))
        service = WebhookDLQService(session, org_id)

        with patch.object(service, "_notify_dead_letter", new=AsyncMock()) as notify, patch(
            "app.services.webhook_dlq.record_audit", new=AsyncMock()
        ) as audit:
            result = await service.retry_delivery(delivery.id, processor)

        assert result.status == WebhookDeliveryStatus.DEAD_LETTER.value
        assert result.attempts == 3
        assert result.last_error == "still failing"
        notify.assert_awaited_once_with(result)
        assert audit.await_args.kwargs["action"] == "webhook.dlq.dead_letter"

    async def test_successful_retry_marks_delivery_succeeded(self) -> None:
        org_id = uuid.uuid4()
        delivery = WebhookDelivery(
            id=uuid.uuid4(),
            org_id=org_id,
            provider="github",
            event_type="pull_request",
            endpoint_path="/api/v1/webhooks/github/acme",
            headers={},
            payload={"action": "opened"},
            status=WebhookDeliveryStatus.RETRYING.value,
            attempts=1,
            max_attempts=5,
        )
        session = MagicMock()
        session.get = AsyncMock(return_value=delivery)
        session.flush = AsyncMock()
        processor = AsyncMock()
        service = WebhookDLQService(session, org_id)

        with patch("app.services.webhook_dlq.record_audit", new=AsyncMock()) as audit:
            result = await service.retry_delivery(delivery.id, processor)

        assert result.status == WebhookDeliveryStatus.SUCCEEDED.value
        assert result.attempts == 1
        assert result.processed_at is not None
        assert result.next_retry_at is None
        assert audit.await_args.kwargs["action"] == "webhook.dlq.retried"

    async def test_replay_workflow_delivery_reuses_stored_payload(self) -> None:
        org_id = uuid.uuid4()
        org = Organization(
            id=org_id,
            name="Acme",
            slug="acme",
            plan="free",
            settings={},
        )
        workflow = SimpleNamespace(
            id=uuid.uuid4(),
            org_id=org_id,
            webhook_token="hook-token",
            is_active=True,
        )
        result = MagicMock()
        result.scalar_one_or_none.return_value = workflow
        session = MagicMock()
        session.get = AsyncMock(return_value=org)
        session.execute = AsyncMock(return_value=result)
        delivery = WebhookDelivery(
            id=uuid.uuid4(),
            org_id=org_id,
            provider="workflow",
            event_type="trigger_workflow",
            endpoint_path="/api/v1/webhooks/workflow/hook-token",
            headers={},
            payload={"token": "hook-token", "payload": {"title": "Deploy"}},
            status=WebhookDeliveryStatus.PENDING.value,
            attempts=1,
            max_attempts=5,
        )

        with patch(
            "app.api.v1.webhooks._process_workflow_trigger", new=AsyncMock()
        ) as process:
            await replay_webhook_delivery(session, org_id, delivery)

        process.assert_awaited_once_with(session, workflow, {"title": "Deploy"})

    def test_safe_headers_keep_allowlist_and_strip_secrets(self) -> None:
        headers = {
            "Content-Type": "application/json",
            "User-Agent": "GitHub-Hookshot",
            "X-GitHub-Event": "pull_request",
            "X-Slack-Request-Timestamp": "1700000000",
            "Authorization": "Bearer secret",
            "Cookie": "session=secret",
            "X-Hub-Signature-256": "sha256=secret",
            "X-Slack-Signature": "v0=secret",
        }

        assert _safe_headers(headers) == {
            "content-type": "application/json",
            "user-agent": "GitHub-Hookshot",
            "x-github-event": "pull_request",
            "x-slack-request-timestamp": "1700000000",
        }


class TestDigestService:
    async def test_build_digest_is_deterministic_without_llm(self) -> None:
        org_id = uuid.uuid4()
        org = Organization(
            id=org_id,
            name="Acme",
            slug="acme",
            plan="free",
            settings={},
        )
        session = MagicMock()
        session.get = AsyncMock(return_value=org)
        session.execute = AsyncMock(
            side_effect=[
                _scalar_result(3),
                _scalar_result(2),
                _scalar_result(1),
                _scalar_result(4),
                _scalar_result(1),
                _scalar_result(5),
                _scalar_result(2),
            ]
        )

        with patch.multiple(
            "app.services.digest_service.settings",
            gemini_api_key="",
            openai_api_key="",
            anthropic_api_key="",
        ), patch(
            "app.services.digest_service.LLMRouter.complete", new=AsyncMock()
        ) as llm:
            digest = await DigestService(session, org_id).build_org_digest(window_hours=24)

        assert digest["metrics"] == {
            "tasks_created": 3,
            "tasks_completed": 2,
            "tasks_blocked": 1,
            "agent_runs_succeeded": 4,
            "agent_runs_failed": 1,
            "approvals_pending": 5,
            "webhook_dead_letters": 2,
        }
        assert digest["summary"].startswith("Digest de Acme — últimas 24 horas:")
        assert "3 tareas creadas" in digest["summary"]
        assert digest["llm"] is None
        llm.assert_not_awaited()

    def test_channel_resolution_validates_explicit_requests(self) -> None:
        assert DigestService._resolve_channels(None, {}) == ["in_app", "email", "slack"]
        assert DigestService._resolve_channels(None, {"channels": []}) == [
            "in_app",
            "email",
            "slack",
        ]
        assert DigestService._resolve_channels(
            None, {"channels": ["in_app", "invalid"]}
        ) == ["in_app", "email", "slack"]
        assert DigestService._resolve_channels(["in_app", "in_app"], {}) == ["in_app"]
        with pytest.raises(ValueError, match="At least one"):
            DigestService._resolve_channels([], {})
        with pytest.raises(ValueError, match="Unsupported"):
            DigestService._resolve_channels(["carrier-pigeon"], {})

    async def test_scheduled_sweep_honors_daily_and_weekly_intervals(self) -> None:
        now = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
        organizations = [
            Organization(
                id=uuid.uuid4(),
                name="Daily due",
                slug="daily-due",
                plan="free",
                is_active=True,
                settings={"digest": {"enabled": True, "frequency": "daily"}},
            ),
            Organization(
                id=uuid.uuid4(),
                name="Daily boundary",
                slug="daily-boundary",
                plan="free",
                is_active=True,
                settings={
                    "digest": {
                        "enabled": True,
                        "frequency": "daily",
                        "last_sent_at": (now - timedelta(hours=24)).isoformat(),
                    }
                },
            ),
            Organization(
                id=uuid.uuid4(),
                name="Daily recent",
                slug="daily-recent",
                plan="free",
                is_active=True,
                settings={
                    "digest": {
                        "enabled": True,
                        "frequency": "daily",
                        "last_sent_at": (now - timedelta(hours=23)).isoformat(),
                    }
                },
            ),
            Organization(
                id=uuid.uuid4(),
                name="Weekly boundary",
                slug="weekly-boundary",
                plan="free",
                is_active=True,
                settings={
                    "digest": {
                        "enabled": True,
                        "frequency": "weekly",
                        "last_sent_at": (now - timedelta(hours=168)).isoformat(),
                    }
                },
            ),
            Organization(
                id=uuid.uuid4(),
                name="Weekly recent",
                slug="weekly-recent",
                plan="free",
                is_active=True,
                settings={
                    "digest": {
                        "enabled": True,
                        "frequency": "weekly",
                        "last_sent_at": (now - timedelta(hours=167)).isoformat(),
                    }
                },
            ),
            Organization(
                id=uuid.uuid4(),
                name="Weekly due",
                slug="weekly-due",
                plan="free",
                is_active=True,
                settings={
                    "digest": {
                        "enabled": True,
                        "frequency": "weekly",
                        "last_sent_at": (now - timedelta(hours=169)).isoformat(),
                    }
                },
            ),
            Organization(
                id=uuid.uuid4(),
                name="Unknown frequency",
                slug="unknown-frequency",
                plan="free",
                is_active=True,
                settings={"digest": {"enabled": True, "frequency": "monthly"}},
            ),
            Organization(
                id=uuid.uuid4(),
                name="Disabled",
                slug="disabled",
                plan="free",
                is_active=True,
                settings={"digest": {"enabled": False, "frequency": "daily"}},
            ),
        ]
        global_session = MagicMock()
        global_result = MagicMock()
        global_result.scalars.return_value = [org.id for org in organizations]
        global_session.execute = AsyncMock(return_value=global_result)
        org_by_id = {str(org.id): org for org in organizations}

        @asynccontextmanager
        async def fake_tenant_session(org_id: str):
            class TenantSession:
                async def get(self, _model, _identifier):
                    return org_by_id[str(org_id)]

            yield TenantSession()

        send = AsyncMock(return_value={"digest": {}, "recipients": 1, "dispatched": []})
        with patch(
            "app.services.digest_service.SessionLocal",
            return_value=_AsyncContext(global_session),
        ), patch(
            "app.services.digest_service.tenant_session", side_effect=fake_tenant_session
        ), patch.object(DigestService, "send_org_digest", new=send):
            totals = await DigestService.run_scheduled_sweep(now=now)

        assert totals == {
            "organizations": 8,
            "sent": 4,
            "skipped": 4,
            "failed": 0,
        }
        assert send.await_count == 4
        sent_windows = sorted(call.kwargs["window_hours"] for call in send.await_args_list)
        assert sent_windows == [24, 24, 168, 168]


def test_worker_registers_dlq_and_digest_jobs() -> None:
    from arq.worker import create_worker

    assert webhook_dlq_sweep in WorkerSettings.functions
    assert digest_sweep in WorkerSettings.functions
    assert WorkerSettings.timezone is UTC

    cron_by_job = {job.coroutine: job for job in WorkerSettings.cron_jobs}
    assert cron_by_job[webhook_dlq_sweep].minute == set(range(0, 60, 5))
    assert cron_by_job[digest_sweep].minute == {0}
    assert all(job.run_at_startup is False for job in WorkerSettings.cron_jobs)

    worker = create_worker(WorkerSettings)
    now = datetime.now(tz=worker.timezone)
    assert now.tzinfo is UTC
    for cron_job in worker.cron_jobs:
        cron_job.calculate_next(now)
        assert cron_job.next_run is not None
        assert cron_job.next_run.tzinfo is UTC


async def test_github_webhook_dlq_capture_does_not_touch_expired_orm_after_rollback() -> None:
    """Regression INC-013: rollback expires ORM objects; DLQ capture must use cached org_id."""
    import hashlib
    import hmac
    import json

    from fastapi import HTTPException

    from app.api.v1.webhooks import github_webhook

    org_id = uuid.uuid4()
    expired = False

    class _ExpiringOrg:
        @property
        def id(self) -> uuid.UUID:
            if expired:
                raise RuntimeError("MissingGreenlet simulation: expired ORM access after rollback")
            return org_id

    session = MagicMock()

    async def _rollback() -> None:
        nonlocal expired
        expired = True

    session.rollback = AsyncMock(side_effect=_rollback)
    session.commit = AsyncMock()

    secret = "gh-secret"
    body = json.dumps({"action": "opened", "repository": [1]}).encode()
    sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()

    request = MagicMock()
    request.body = AsyncMock(return_value=body)
    request.headers = {
        "x-hub-signature-256": sig,
        "x-github-event": "pull_request",
    }
    request.url = SimpleNamespace(path="/api/v1/webhooks/github/acme")

    integration = SimpleNamespace(id=uuid.uuid4(), config={"webhook_secret": secret})
    capture = AsyncMock()
    set_rls = AsyncMock()

    with (
        patch(
            "app.api.v1.webhooks._resolve_org_by_slug",
            new=AsyncMock(return_value=_ExpiringOrg()),
        ),
        patch(
            "app.api.v1.webhooks._get_connected_integration",
            new=AsyncMock(return_value=integration),
        ),
        patch("app.api.v1.webhooks.set_rls_org", new=set_rls),
        patch("app.api.v1.webhooks._capture_dlq", new=capture),
        pytest.raises(HTTPException) as exc_info,
    ):
        await github_webhook("acme", request, session)

    assert exc_info.value.status_code == 500
    set_rls.assert_awaited_once_with(session, org_id)
    capture.assert_awaited_once()
    assert capture.await_args.args[1] == org_id
    assert capture.await_args.args[4] == "/api/v1/webhooks/github/acme"
    session.commit.assert_awaited_once()
