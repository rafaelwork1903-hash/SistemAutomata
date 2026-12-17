"""Unit tests for Fase 4A: Proactive Sentinel & Multi-Tenant API Rate Limiting."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from arq.worker import create_worker
from fastapi import FastAPI
from pydantic import ValidationError

from app.core.config import settings
from app.core.rate_limit import (
    RateLimitMiddleware,
    SlidingWindowRateLimiter,
)
from app.core.security import create_access_token
from app.db.models import AssigneeType, Organization, Task, TaskStatus
from app.schemas.observability import SentinelConfigUpdate
from app.services.sentinel_service import SentinelService, normalize_sentinel_config
from app.workers.arq_worker import WorkerSettings, sentinel_sweep


class _ScalarResult:
    def __init__(self, items: list):
        self._items = items

    def scalars(self) -> _ScalarResult:
        return self

    def all(self) -> list:
        return list(self._items)


def test_sentinel_config_schema_strict_validation() -> None:
    with pytest.raises(ValidationError):
        SentinelConfigUpdate(cooldown_minutes=14)
    with pytest.raises(ValidationError):
        SentinelConfigUpdate(cooldown_minutes=1441)
    with pytest.raises(ValidationError):
        SentinelConfigUpdate(cooldown_minutes=True)  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        SentinelConfigUpdate(enabled="yes")  # type: ignore[arg-type]
    with pytest.raises(ValidationError):
        SentinelConfigUpdate(unknown_field=True)  # type: ignore[call-arg]

    valid = SentinelConfigUpdate(enabled=True, auto_launch_agent=True, cooldown_minutes=30)
    assert valid.enabled is True
    assert valid.cooldown_minutes == 30


async def test_sentinel_linear_gate_never_launches_human_or_unauthorized_tasks() -> None:
    org_id = uuid.uuid4()
    human_task = Task(
        id=uuid.uuid4(),
        org_id=org_id,
        title="Human blocked task",
        status=TaskStatus.BLOCKED.value,
        assignee_type=AssigneeType.HUMAN.value,
        agent_label_authorized=False,
    )
    unauth_agent_task = Task(
        id=uuid.uuid4(),
        org_id=org_id,
        title="Unauthorized agent task",
        status=TaskStatus.BLOCKED.value,
        assignee_type=AssigneeType.AGENT.value,
        agent_label_authorized=False,
    )
    auth_agent_task = Task(
        id=uuid.uuid4(),
        org_id=org_id,
        title="Authorized agent task",
        status=TaskStatus.BLOCKED.value,
        assignee_type=AssigneeType.AGENT.value,
        agent_label_authorized=True,
    )

    session = MagicMock()
    session.flush = AsyncMock()
    # 1st execute: active_task_ids query (none)
    session.execute = AsyncMock(return_value=_ScalarResult([]))

    launched_calls: list[uuid.UUID] = []

    async def fake_start_agent_run(task_id: uuid.UUID, **_kwargs):
        launched_calls.append(task_id)
        return SimpleNamespace(id=uuid.uuid4(), task_id=task_id)

    service = SentinelService(session, org_id)
    with (
        patch("app.services.sentinel_service.QuotaService") as quota_cls,
        patch("app.services.sentinel_service.TaskOrchestrator") as orch_cls,
        patch("app.services.sentinel_service.record_audit", new=AsyncMock()) as audit_mock,
    ):
        quota_cls.return_value.check_quotas = AsyncMock()
        orch_cls.return_value.start_agent_run = AsyncMock(side_effect=fake_start_agent_run)
        with patch.object(settings, "agent_execution_mode", "inline"):
            launched = await service._auto_launch_authorized_tasks(
                candidate_tasks=[human_task, unauth_agent_task, auth_agent_task],
                actor_user_id=None,
            )

    assert launched == [str(auth_agent_task.id)]
    assert launched_calls == [auth_agent_task.id]
    assert human_task.id not in launched_calls
    assert unauth_agent_task.id not in launched_calls
    audit_mock.assert_awaited_once()


async def test_sentinel_cooldown_deduplication_and_jsonb_top_level_assignment() -> None:
    org_id = uuid.uuid4()
    initial_settings = {
        "linear_ai_label": "ai-agent",
        "sentinel": {
            "enabled": True,
            "monitor_dlq": True,
            "monitor_blocked_tasks": False,
            "monitor_failed_runs": False,
            "monitor_github_ci": False,
            "auto_launch_agent": False,
            "cooldown_minutes": 60,
        },
    }
    org = Organization(
        id=org_id,
        name="Sentinel Org",
        slug="sentinel-org",
        settings=initial_settings,
    )

    dlq_item = SimpleNamespace(
        id=uuid.uuid4(),
        provider="github",
        event_type="push",
        last_error="504 Gateway Timeout",
    )

    session = MagicMock()
    session.get = AsyncMock(return_value=org)
    session.flush = AsyncMock()
    # Calls to execute: 1) dlq_rows, 2) admin recipients (1st run), 3) dlq_rows (2nd run)
    admin_id = uuid.uuid4()
    session.execute = AsyncMock(
        side_effect=[
            _ScalarResult([dlq_item]),
            _ScalarResult([admin_id]),
            _ScalarResult([dlq_item]),
        ]
    )

    t0 = datetime(2026, 12, 16, 10, 0, 0, tzinfo=UTC)
    t1 = t0 + timedelta(minutes=20)

    service = SentinelService(session, org_id)
    with (
        patch("app.services.sentinel_service.NotificationRouter") as router_cls,
        patch("app.services.sentinel_service.record_audit", new=AsyncMock()) as audit_mock,
    ):
        router_cls.return_value.dispatch = AsyncMock(return_value=[])
        summary1 = await service.run_analysis(now=t0)
        summary2 = await service.run_analysis(now=t1)

    assert summary1["dlq_dead_letters"] == 1
    assert summary1["alert_triggered"] is True
    assert summary1["deduplicated_cooldown"] is False

    assert summary2["dlq_dead_letters"] == 1
    assert summary2["alert_triggered"] is False
    assert summary2["deduplicated_cooldown"] is True

    # INC-011: top-level dictionary must be reassigned (new dict object)
    assert org.settings is not initial_settings
    normalized = normalize_sentinel_config(org.settings)
    assert normalized["last_alert_at"] == t0.isoformat()
    assert normalized["last_run_at"] == t1.isoformat()
    audit_mock.assert_awaited_once()


def test_arq_worker_registers_sentinel_sweep_with_utc() -> None:
    worker = create_worker(WorkerSettings)
    assert sentinel_sweep in WorkerSettings.functions
    assert WorkerSettings.timezone is UTC

    cron_by_job = {job.coroutine: job for job in WorkerSettings.cron_jobs}
    assert sentinel_sweep in cron_by_job
    assert cron_by_job[sentinel_sweep].minute == {0, 15, 30, 45}
    assert cron_by_job[sentinel_sweep].run_at_startup is False

    sentinel_job = next(job for job in worker.cron_jobs if job.coroutine is sentinel_sweep)
    sentinel_job.calculate_next(datetime(2026, 12, 16, 10, 7, tzinfo=UTC))
    assert sentinel_job.next_run is not None
    assert sentinel_job.next_run.tzinfo is UTC
    assert sentinel_job.next_run.minute == 15


async def test_sliding_window_rate_limiter_redis_and_memory_fallback() -> None:
    clock = [1000.0]

    class _FakeRedis:
        def __init__(self) -> None:
            self.entries: dict[str, list[tuple[str, float]]] = {}

        async def eval(self, _script, _numkeys, key, now_ms, window_ms, limit, member, _ttl):
            cutoff = float(now_ms) - float(window_ms)
            items = [(m, s) for m, s in self.entries.get(key, []) if s > cutoff]
            self.entries[key] = items
            if len(items) < int(limit):
                items.append((str(member), float(now_ms)))
                return [1, int(limit) - len(items), 0]
            oldest = min(s for _, s in items)
            retry_sec = max(1, int(((oldest + float(window_ms)) - float(now_ms) + 999) // 1000))
            return [0, 0, retry_sec]

    limiter = SlidingWindowRateLimiter(
        redis_client=_FakeRedis(),
        window_seconds=60,
        time_fn=lambda: clock[0],
    )
    d1 = await limiter.check("api:org:1", limit=2)
    d2 = await limiter.check("api:org:1", limit=2)
    d3 = await limiter.check("api:org:1", limit=2)
    assert (d1.allowed, d1.remaining, d1.backend) == (True, 1, "redis")
    assert (d2.allowed, d2.remaining, d2.backend) == (True, 0, "redis")
    assert d3.allowed is False
    assert d3.retry_after >= 1

    # Advance past sliding window -> allowed again
    clock[0] += 61.0
    d4 = await limiter.check("api:org:1", limit=2)
    assert d4.allowed is True

    # Failing Redis falls back safely to in-memory window
    class _BrokenRedis:
        async def eval(self, *_args):
            raise ConnectionError("redis down")

    fallback_limiter = SlidingWindowRateLimiter(
        redis_client=_BrokenRedis(),
        window_seconds=60,
        time_fn=lambda: clock[0],
    )
    f1 = await fallback_limiter.check("api:org:2", limit=1)
    f2 = await fallback_limiter.check("api:org:2", limit=1)
    assert (f1.allowed, f1.backend) == (True, "memory")
    assert (f2.allowed, f2.backend, f2.remaining) == (False, "memory", 0)
    assert f2.retry_after >= 1


async def test_rate_limit_middleware_headers_429_and_exclusions() -> None:
    import httpx

    limiter = SlidingWindowRateLimiter(redis_url="", window_seconds=60)
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, limiter=limiter)

    @app.get("/health")
    async def _health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/metrics")
    async def _metrics() -> str:
        return "ok"

    @app.get("/api/v1/tasks")
    async def _tasks() -> dict[str, list]:
        return {"items": []}

    org_id = str(uuid.uuid4())
    token = create_access_token(str(uuid.uuid4()), org_id, "ADMIN")

    transport = httpx.ASGITransport(app=app)
    with (
        patch.object(settings, "rate_limit_enabled", True),
        patch.object(settings, "rate_limit_requests_per_minute", 2),
    ):
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            headers = {"Authorization": f"Bearer {token}"}
            r1 = await client.get("/api/v1/tasks", headers=headers)
            r2 = await client.get("/api/v1/tasks", headers=headers)
            r3 = await client.get("/api/v1/tasks", headers=headers)
            assert r1.status_code == 200
            assert r1.headers["x-ratelimit-remaining"] == "1"
            assert r2.status_code == 200
            assert r2.headers["x-ratelimit-remaining"] == "0"
            assert r3.status_code == 429
            assert int(r3.headers["retry-after"]) >= 1
            assert r3.headers["x-ratelimit-remaining"] == "0"
            assert "Rate limit exceeded" in json.loads(r3.text)["detail"]

            # /health and /metrics must always bypass throttling
            assert (await client.get("/health")).status_code == 200
            assert (await client.get("/metrics")).status_code == 200


async def test_rate_limit_ignores_unauthenticated_x_org_id_and_narrows_auth_bucket() -> None:
    """Regression INC-022: unauthenticated X-Org-ID cannot spoof tenant quota or bypass IP limit,
    and authenticated /api/v1/auth/me uses the tenant API bucket rather than the tight auth bucket.
    """
    import httpx

    limiter = SlidingWindowRateLimiter(redis_url="", window_seconds=60)
    app = FastAPI()
    app.add_middleware(RateLimitMiddleware, limiter=limiter)

    @app.get("/api/v1/tasks")
    async def _tasks() -> dict[str, list]:
        return {"items": []}

    @app.get("/api/v1/auth/me")
    async def _me() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/v1/auth/login")
    async def _login() -> dict[str, str]:
        return {"status": "ok"}

    victim_org_id = str(uuid.uuid4())
    victim_token = create_access_token(str(uuid.uuid4()), victim_org_id, "ADMIN")

    transport = httpx.ASGITransport(app=app)
    with (
        patch.object(settings, "rate_limit_enabled", True),
        patch.object(settings, "rate_limit_requests_per_minute", 3),
        patch.object(settings, "rate_limit_auth_per_minute", 1),
    ):
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            # Attacker spoofing victim X-Org-ID without a valid JWT hits IP bucket, not victim org
            for _ in range(3):
                resp = await client.get("/api/v1/tasks", headers={"X-Org-ID": victim_org_id})
                assert resp.status_code == 200
            spoofed_429 = await client.get(
                "/api/v1/tasks", headers={"X-Org-ID": str(uuid.uuid4())}
            )
            assert spoofed_429.status_code == 429

            # Victim tenant with valid JWT retains its full independent quota (limit=3)
            victim_headers = {"Authorization": f"Bearer {victim_token}"}
            me1 = await client.get("/api/v1/auth/me", headers=victim_headers)
            me2 = await client.get("/api/v1/auth/me", headers=victim_headers)
            assert me1.status_code == 200
            assert me1.headers["x-ratelimit-limit"] == "3"
            assert me1.headers["x-ratelimit-remaining"] == "2"
            assert me2.status_code == 200
            assert me2.headers["x-ratelimit-remaining"] == "1"

            # Public login still enforces the tight auth IP bucket (limit=1)
            login1 = await client.post("/api/v1/auth/login")
            login2 = await client.post("/api/v1/auth/login")
            assert login1.status_code == 200
            assert login2.status_code == 429


async def test_sentinel_skips_healthy_tasks_and_stale_github_ci_runs() -> None:
    """Regression INC-022: empty blocked candidates must not auto-launch healthy tasks,
    and GitHub CI failures older than lookback_cutoff must be skipped.
    """
    org_id = uuid.uuid4()
    session = MagicMock()
    session.execute = AsyncMock(side_effect=AssertionError("Fallback DB query must not run"))

    service = SentinelService(session, org_id)
    launched = await service._auto_launch_authorized_tasks(
        candidate_tasks=[],
        actor_user_id=None,
        monitor_blocked_tasks=True,
    )
    assert launched == []

    # Verify _check_github_ci filters out runs older than lookback_cutoff
    t_now = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
    cutoff = t_now - timedelta(hours=1)
    integration = SimpleNamespace(
        id=uuid.uuid4(),
        config={"default_repo": "acme/web"},
        secret_envelope={},
    )
    gh_session = MagicMock()
    gh_session.execute = AsyncMock(return_value=_ScalarResult([integration]))

    class _FakeGitHubConnector:
        async def list_workflow_runs(self, _owner: str, _repo: str, **_kwargs):
            return SimpleNamespace(
                ok=True,
                data={
                    "workflow_runs": [
                        {
                            "id": 101,
                            "name": "Old CI",
                            "conclusion": "failure",
                            "updated_at": "2026-12-10T00:00:00Z",
                            "head_branch": "main",
                        },
                        {
                            "id": 202,
                            "name": "Fresh CI",
                            "conclusion": "failure",
                            "updated_at": "2026-12-16T11:45:00Z",
                            "head_branch": "main",
                        },
                    ]
                },
            )

        async def close(self) -> None:
            return None

    gh_service = SentinelService(gh_session, org_id)
    ci_findings = await gh_service._check_github_ci(
        lookback_cutoff=cutoff,
        github_connector_factory=lambda _ctx: _FakeGitHubConnector(),
    )
    assert len(ci_findings) == 1
    assert ci_findings[0]["resource_id"] == "acme/web#202"

