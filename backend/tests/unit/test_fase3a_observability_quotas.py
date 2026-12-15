"""Fase 3A unit tests: QuotaService, JSONB update, Prometheus /metrics, X-Request-ID & OTel."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from pydantic import ValidationError

from app.ai.tool_executor import OrgToolExecutor
from app.ai.tool_registry import get_tool
from app.core.observability import (
    PROMETHEUS_CONTENT_TYPE,
    MetricsRegistry,
    get_observability_status,
    setup_observability,
)
from app.schemas.observability import OrgQuotasUpdate
from app.services.quota_service import (
    DEFAULT_QUOTAS,
    QuotaExceededError,
    QuotaService,
    QuotaValidationError,
    extract_run_tokens,
    month_window,
    resolve_quotas,
)


class _FakeResult:
    def __init__(self, *, scalar: object = None, scalars_list: list[object] | None = None) -> None:
        self._scalar = scalar
        self._scalars_list = scalars_list if scalars_list is not None else []

    def scalar_one_or_none(self) -> object:
        return self._scalar

    def scalar_one(self) -> object:
        return self._scalar

    def scalars(self) -> list[object]:
        return list(self._scalars_list)


class _FakeSession:
    """Minimal AsyncSession stub that serves deterministic execute() results in order."""

    def __init__(self, results: list[_FakeResult]) -> None:
        self._results = list(results)
        self.added: list[object] = []
        self.flushed = 0

    async def execute(self, _stmt: object) -> _FakeResult:
        if not self._results:
            raise AssertionError("Unexpected extra execute() call in _FakeSession")
        return self._results.pop(0)

    def add(self, obj: object) -> None:
        self.added.append(obj)

    async def flush(self) -> None:
        self.flushed += 1


def test_resolve_quotas_defaults_and_overrides() -> None:
    assert resolve_quotas(None) == DEFAULT_QUOTAS
    merged = resolve_quotas(
        {
            "quotas": {
                "max_agent_runs_per_month": 0,
                "max_sandbox_runs_per_month": 25,
                "max_active_workflows": -5,  # invalid negative ignored
                "max_llm_tokens_per_month": True,  # bool ignored
            }
        }
    )
    assert merged["max_agent_runs_per_month"] == 0
    assert merged["max_sandbox_runs_per_month"] == 25
    assert merged["max_active_workflows"] == DEFAULT_QUOTAS["max_active_workflows"]
    assert merged["max_llm_tokens_per_month"] == DEFAULT_QUOTAS["max_llm_tokens_per_month"]


def test_extract_run_tokens_and_month_window() -> None:
    assert extract_run_tokens({"input_tokens": 1200, "output_tokens": 350}) == 1550
    assert extract_run_tokens({"prompt_tokens": 400, "completion_tokens": 100}) == 500
    assert extract_run_tokens({"total_tokens": 900}) == 900
    assert extract_run_tokens({"input_tokens": -10, "output_tokens": True}) == 0
    assert extract_run_tokens(None) == 0

    start, end, label = month_window(datetime(2026, 12, 18, 15, 30, tzinfo=UTC))
    assert start == datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
    assert end == datetime(2027, 1, 1, 0, 0, tzinfo=UTC)
    assert label == "2026-12"


async def test_quota_service_calculates_monthly_usage_and_enforces_limits() -> None:
    org_id = uuid.uuid4()
    org = SimpleNamespace(
        id=org_id,
        settings={
            "quotas": {
                "max_agent_runs_per_month": 2,
                "max_llm_tokens_per_month": 1000,
                "max_sandbox_runs_per_month": 0,  # unlimited
                "max_active_workflows": 5,
            }
        },
    )

    def _make_session() -> _FakeSession:
        return _FakeSession(
            [
                _FakeResult(scalar=org),
                _FakeResult(scalar=2),  # agent_runs
                _FakeResult(
                    scalars_list=[
                        {"input_tokens": 600, "output_tokens": 450},
                    ]
                ),  # token_usage rows
                _FakeResult(scalar=42),  # sandbox_runs
                _FakeResult(scalar=3),  # active workflows
            ]
        )

    summary = await QuotaService(_make_session(), org_id).get_org_usage_and_quotas(org_id)
    assert summary["usage"] == {
        "agent_runs": 2,
        "llm_tokens": 1050,
        "sandbox_runs": 42,
        "workflows": 3,
    }
    assert summary["utilization"]["agent_runs"] == 100.0
    assert summary["utilization"]["llm_tokens"] == 105.0
    assert summary["utilization"]["sandbox_runs"] == 0.0
    assert summary["utilization"]["workflows"] == 60.0

    # Agent runs at limit -> QuotaExceededError
    with pytest.raises(QuotaExceededError) as agent_exc:
        await QuotaService(_make_session(), org_id).check_quota(org_id, "agent_runs")
    assert agent_exc.value.resource == "agent_runs"
    assert agent_exc.value.used == 2
    assert agent_exc.value.limit == 2

    # LLM tokens above limit -> QuotaExceededError
    with pytest.raises(QuotaExceededError) as token_exc:
        await QuotaService(_make_session(), org_id).check_quota(org_id, "llm_tokens")
    assert token_exc.value.resource == "llm_tokens"

    # Sandbox limit is 0 (unlimited) -> allowed despite 42 runs
    await QuotaService(_make_session(), org_id).check_quota(org_id, "sandbox_runs")

    # Workflows under limit (3 < 5) -> allowed
    await QuotaService(_make_session(), org_id).check_quota(org_id, "workflows")


async def test_update_org_quotas_reassigns_jsonb_dict_and_records_audit() -> None:
    org_id = uuid.uuid4()
    actor_id = uuid.uuid4()
    original_settings = {"linear_ai_label": "ai-agent"}
    org = SimpleNamespace(id=org_id, settings=original_settings)

    session = _FakeSession(
        [
            _FakeResult(scalar=org),  # fetch org in update_org_quotas
            # subsequent get_org_usage_and_quotas()
            _FakeResult(scalar=org),
            _FakeResult(scalar=0),
            _FakeResult(scalars_list=[]),
            _FakeResult(scalar=0),
            _FakeResult(scalar=0),
        ]
    )

    with patch("app.services.quota_service.record_audit", new=AsyncMock()) as audit_mock:
        updated = await QuotaService(session, org_id).update_org_quotas(
            org_id,
            {"max_sandbox_runs_per_month": 25, "max_active_workflows": 0},
            actor_user_id=actor_id,
        )

    # INC-011: top-level JSONB dict must be replaced, never mutated in-place
    assert org.settings is not original_settings
    assert "quotas" not in original_settings
    assert org.settings["linear_ai_label"] == "ai-agent"
    assert org.settings["quotas"]["max_sandbox_runs_per_month"] == 25
    assert org.settings["quotas"]["max_active_workflows"] == 0
    assert updated["quotas"]["max_sandbox_runs_per_month"] == 25
    assert updated["quotas"]["max_active_workflows"] == 0

    audit_mock.assert_awaited_once()
    audit_kwargs = audit_mock.await_args.kwargs
    assert audit_kwargs["action"] == "org.quotas_updated"
    assert audit_kwargs["resource_type"] == "organization"
    assert audit_kwargs["resource_id"] == org_id
    assert audit_kwargs["actor_user_id"] == actor_id


async def test_update_org_quotas_rejects_invalid_values() -> None:
    org_id = uuid.uuid4()
    service = QuotaService(_FakeSession([]), org_id)

    with pytest.raises(QuotaValidationError):
        await service.update_org_quotas(org_id, {})
    with pytest.raises(QuotaValidationError):
        await service.update_org_quotas(org_id, {"unknown_quota": 10})
    with pytest.raises(QuotaValidationError):
        await service.update_org_quotas(org_id, {"max_active_workflows": -1})
    with pytest.raises(QuotaValidationError):
        await service.update_org_quotas(org_id, {"max_active_workflows": True})


async def test_observability_middleware_metrics_no_pii_and_toggle() -> None:
    registry = MetricsRegistry()
    test_app = FastAPI()

    @test_app.get("/items/{item_id}")
    async def get_item(item_id: str) -> dict[str, str]:
        return {"id": item_id}

    with patch.multiple(
        "app.core.observability.settings",
        otel_enabled=False,
        metrics_enabled=True,
        otel_service_name="sistemautomata-test",
    ):
        status_info = setup_observability(test_app, registry=registry)
        assert status_info["otel_enabled"] is False
        assert status_info["otel_active"] is False
        assert get_observability_status()["otel_active"] is False

        secret_uuid = "secret-tenant-99999999-aaaa-bbbb-cccc"
        transport = httpx.ASGITransport(app=test_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            res_auto = await client.get(f"/items/{secret_uuid}")
            assert res_auto.status_code == 200
            assert "x-request-id" in res_auto.headers
            assert len(res_auto.headers["x-request-id"]) >= 8

            res_custom = await client.get(
                f"/items/{secret_uuid}", headers={"X-Request-ID": "req-custom-123"}
            )
            assert res_custom.headers["x-request-id"] == "req-custom-123"

            # Unmatched path containing PII must be collapsed to /unmatched
            res_404 = await client.get("/users/alice@example.com/secret-token-xyz")
            assert res_404.status_code == 404

            registry.record_agent_run("succeeded")
            registry.record_llm_tokens(1234)
            registry.record_sandbox_run("succeeded")
            registry.set_approvals_pending(3)

            metrics_res = await client.get("/metrics")
            assert metrics_res.status_code == 200
            expected_prefix = PROMETHEUS_CONTENT_TYPE.split(";")[0]
            assert metrics_res.headers["content-type"].startswith(expected_prefix)
            body = metrics_res.text

            assert 'route="/items/{item_id}"' in body
            assert 'route="/unmatched"' in body
            assert "sistemautomata_http_request_duration_ms" in body
            assert 'sistemautomata_agent_runs_total{status="succeeded"} 1' in body
            assert "sistemautomata_llm_tokens_total 1234" in body
            assert 'sistemautomata_sandbox_runs_total{status="succeeded"} 1' in body
            assert "sistemautomata_approvals_pending 3" in body

            # Strict no-PII / no-secret assertions
            assert secret_uuid not in body
            assert "alice@example.com" not in body
            assert "secret-token-xyz" not in body

    # When metrics_enabled=False, GET /metrics must return 404
    with patch("app.core.observability.settings.metrics_enabled", False):
        transport = httpx.ASGITransport(app=test_app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            disabled_res = await client.get("/metrics")
            assert disabled_res.status_code == 404


def test_month_window_naive_datetime_and_strict_int_quota_schema() -> None:
    start, end, label = month_window(datetime(2026, 1, 1, 0, 15))
    assert start == datetime(2026, 1, 1, 0, 0, tzinfo=UTC)
    assert end == datetime(2026, 2, 1, 0, 0, tzinfo=UTC)
    assert label == "2026-01"

    # StrictInt must reject JSON booleans instead of coercing True -> 1
    with pytest.raises(ValidationError):
        OrgQuotasUpdate.model_validate({"max_active_workflows": True})


async def test_check_quotas_validates_multiple_resources_in_single_pass() -> None:
    org_id = uuid.uuid4()
    org = SimpleNamespace(
        id=org_id,
        settings={
            "quotas": {
                "max_agent_runs_per_month": 5,
                "max_llm_tokens_per_month": 500,
            }
        },
    )
    # Exactly 5 execute() calls total (single pass for both resources)
    session = _FakeSession(
        [
            _FakeResult(scalar=org),
            _FakeResult(scalar=1),
            _FakeResult(scalars_list=[{"input_tokens": 300, "output_tokens": 250}]),
            _FakeResult(scalar=0),
            _FakeResult(scalar=0),
        ]
    )
    with pytest.raises(QuotaExceededError) as exc_info:
        await QuotaService(session, org_id).check_quotas(org_id, ("agent_runs", "llm_tokens"))
    assert exc_info.value.resource == "llm_tokens"


async def test_metrics_approvals_sum_across_orgs_and_sse_excluded_from_latency() -> None:
    registry = MetricsRegistry()
    org_a = uuid.uuid4()
    org_b = uuid.uuid4()

    registry.set_approvals_pending(4, org_id=org_a)
    registry.set_approvals_pending(3, org_id=org_b)
    body = registry.render_prometheus()
    assert "sistemautomata_approvals_pending 7" in body
    assert str(org_a) not in body
    assert str(org_b) not in body

    # Updating org_b to 0 must leave org_a's 4 intact (no cross-tenant wipe)
    registry.set_approvals_pending(0, org_id=org_b)
    assert "sistemautomata_approvals_pending 4" in registry.render_prometheus()

    test_app = FastAPI()

    @test_app.get("/events")
    async def sse_events() -> StreamingResponse:
        async def _gen():
            yield "data: ping\n\n"

        return StreamingResponse(_gen(), media_type="text/event-stream")

    setup_observability(test_app, registry=registry)
    transport = httpx.ASGITransport(app=test_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        res = await client.get("/events")
        assert res.status_code == 200
        assert "x-request-id" in res.headers

    summary = registry.http_summary()
    assert summary["total_requests"] == 1
    assert summary["p50_ms"] == 0.0
    assert summary["p95_ms"] == 0.0
    assert summary["avg_ms"] == 0.0


async def test_org_tool_executor_sandbox_enforces_quota() -> None:
    org_id = uuid.uuid4()
    org = SimpleNamespace(id=org_id, settings={"quotas": {"max_sandbox_runs_per_month": 1}})
    session = _FakeSession(
        [
            _FakeResult(scalar=org),
            _FakeResult(scalar=0),
            _FakeResult(scalars_list=[]),
            _FakeResult(scalar=1),  # sandbox_runs already at limit
            _FakeResult(scalar=0),
        ]
    )
    executor = OrgToolExecutor(session, org_id)
    with patch("app.ai.tool_executor.record_audit", new=AsyncMock()):
        out = await executor(get_tool("sandbox_run"), {"commands": ["pytest -q"]})
    assert out["ok"] is False
    assert "sandbox_runs" in str(out.get("error", ""))
