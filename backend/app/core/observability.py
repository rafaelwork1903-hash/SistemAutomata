"""OpenTelemetry bootstrap, HTTP request middleware, and Prometheus text metrics.

Designed to degrade cleanly to no-op when ``otel_enabled`` is ``False`` or when
optional OpenTelemetry packages are not installed. All exported Prometheus
metrics are strictly aggregate and never contain tenant IDs, PII, or secrets.
"""

from __future__ import annotations

import logging
import math
import re
import threading
import time
import uuid
from collections import defaultdict, deque
from typing import Any

from fastapi import FastAPI, HTTPException, Response, status
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import settings

logger = logging.getLogger(__name__)

PROMETHEUS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
_SAFE_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_SAFE_LABEL_RE = re.compile(r"[^A-Za-z0-9_/:{}.-]")


def _escape_prom_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


def _sanitize_request_id(raw: str | None) -> str:
    if raw:
        candidate = raw.strip()
        if _SAFE_REQUEST_ID_RE.match(candidate):
            return candidate
    return uuid.uuid4().hex


def _normalize_route_from_scope(scope: Scope) -> str:
    route = scope.get("route")
    path_template = getattr(route, "path", None)
    if isinstance(path_template, str) and path_template:
        return _SAFE_LABEL_RE.sub("_", path_template)[:120]
    raw_path = scope.get("path", "")
    if raw_path in ("/health", "/metrics", "/docs", "/openapi.json", "/redoc"):
        return raw_path
    return "/unmatched"


def _percentile(sorted_values: list[float], pct: float) -> float:
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return round(sorted_values[0], 2)
    rank = (pct / 100.0) * (len(sorted_values) - 1)
    lower = math.floor(rank)
    upper = math.ceil(rank)
    if lower == upper:
        return round(sorted_values[lower], 2)
    weight = rank - lower
    interpolated = sorted_values[lower] + weight * (sorted_values[upper] - sorted_values[lower])
    return round(interpolated, 2)


class MetricsRegistry:
    """Thread-safe in-memory aggregate metrics store with Prometheus exposition."""

    def __init__(self, *, max_latency_samples: int = 2048) -> None:
        self._lock = threading.Lock()
        self._max_latency_samples = max_latency_samples
        self._http_requests: dict[tuple[str, str, int], int] = defaultdict(int)
        self._http_errors_5xx: int = 0
        self._http_latencies_ms: deque[float] = deque(maxlen=max_latency_samples)
        self._agent_runs: dict[str, int] = defaultdict(int)
        self._llm_tokens_total: int = 0
        self._sandbox_runs: dict[str, int] = defaultdict(int)
        self._approvals_pending: int = 0
        self._approvals_pending_by_org: dict[str, int] = {}

    def reset(self) -> None:
        with self._lock:
            self._http_requests.clear()
            self._http_errors_5xx = 0
            self._http_latencies_ms = deque(maxlen=self._max_latency_samples)
            self._agent_runs.clear()
            self._llm_tokens_total = 0
            self._sandbox_runs.clear()
            self._approvals_pending = 0
            self._approvals_pending_by_org.clear()

    def record_http_request(
        self,
        *,
        method: str,
        route: str,
        status_code: int,
        duration_ms: float,
        record_latency: bool = True,
    ) -> None:
        clean_method = method.upper()[:16]
        clean_route = _SAFE_LABEL_RE.sub("_", route)[:120] or "/unmatched"
        with self._lock:
            self._http_requests[(clean_method, clean_route, int(status_code))] += 1
            if int(status_code) >= 500:
                self._http_errors_5xx += 1
            if record_latency:
                self._http_latencies_ms.append(max(0.0, float(duration_ms)))

    def record_agent_run(self, run_status: str) -> None:
        label = _SAFE_LABEL_RE.sub("_", str(run_status).lower())[:32] or "unknown"
        with self._lock:
            self._agent_runs[label] += 1

    def record_llm_tokens(self, tokens: int) -> None:
        if tokens <= 0:
            return
        with self._lock:
            self._llm_tokens_total += int(tokens)

    def record_sandbox_run(self, run_status: str) -> None:
        label = _SAFE_LABEL_RE.sub("_", str(run_status).lower())[:32] or "unknown"
        with self._lock:
            self._sandbox_runs[label] += 1

    def set_approvals_pending(
        self,
        count: int,
        *,
        org_id: str | uuid.UUID | None = None,
    ) -> None:
        safe_count = max(0, int(count))
        with self._lock:
            if org_id is None:
                self._approvals_pending_by_org.clear()
                self._approvals_pending = safe_count
            else:
                self._approvals_pending_by_org[str(org_id)] = safe_count
                self._approvals_pending = sum(self._approvals_pending_by_org.values())

    def http_summary(self) -> dict[str, Any]:
        with self._lock:
            total = sum(self._http_requests.values())
            errors_5xx = self._http_errors_5xx
            samples = sorted(self._http_latencies_ms)
        avg_ms = round(sum(samples) / len(samples), 2) if samples else 0.0
        return {
            "total_requests": total,
            "errors_5xx": errors_5xx,
            "p50_ms": _percentile(samples, 50.0),
            "p95_ms": _percentile(samples, 95.0),
            "avg_ms": avg_ms,
        }

    def render_prometheus(self) -> str:
        with self._lock:
            http_items = sorted(self._http_requests.items())
            errors_5xx = self._http_errors_5xx
            samples = sorted(self._http_latencies_ms)
            agent_items = sorted(self._agent_runs.items())
            llm_tokens = self._llm_tokens_total
            sandbox_items = sorted(self._sandbox_runs.items())
            approvals_pending = self._approvals_pending

        p50 = _percentile(samples, 50.0)
        p95 = _percentile(samples, 95.0)

        lines: list[str] = [
            "# HELP sistemautomata_http_requests_total Total HTTP requests by route and status",
            "# TYPE sistemautomata_http_requests_total counter",
        ]
        for (method, route, code), count in http_items:
            m = _escape_prom_label(method)
            r = _escape_prom_label(route)
            lines.append(
                f'sistemautomata_http_requests_total{{method="{m}",route="{r}",status="{code}"}}'
                f" {count}"
            )

        lines.extend(
            [
                "# HELP sistemautomata_http_errors_5xx_total Total HTTP 5xx responses",
                "# TYPE sistemautomata_http_errors_5xx_total counter",
                f"sistemautomata_http_errors_5xx_total {errors_5xx}",
                "# HELP sistemautomata_http_request_duration_ms HTTP request latency summary (ms)",
                "# TYPE sistemautomata_http_request_duration_ms gauge",
                f'sistemautomata_http_request_duration_ms{{quantile="0.5"}} {p50}',
                f'sistemautomata_http_request_duration_ms{{quantile="0.95"}} {p95}',
                "# HELP sistemautomata_agent_runs_total Total agent runs observed by status",
                "# TYPE sistemautomata_agent_runs_total counter",
            ]
        )
        for run_status, count in agent_items:
            s = _escape_prom_label(run_status)
            lines.append(f'sistemautomata_agent_runs_total{{status="{s}"}} {count}')

        lines.extend(
            [
                "# HELP sistemautomata_llm_tokens_total Total LLM tokens consumed",
                "# TYPE sistemautomata_llm_tokens_total counter",
                f"sistemautomata_llm_tokens_total {llm_tokens}",
                "# HELP sistemautomata_sandbox_runs_total Total sandbox runs observed by status",
                "# TYPE sistemautomata_sandbox_runs_total counter",
            ]
        )
        for run_status, count in sandbox_items:
            s = _escape_prom_label(run_status)
            lines.append(f'sistemautomata_sandbox_runs_total{{status="{s}"}} {count}')

        lines.extend(
            [
                "# HELP sistemautomata_approvals_pending Current pending HITL approvals gauge",
                "# TYPE sistemautomata_approvals_pending gauge",
                f"sistemautomata_approvals_pending {approvals_pending}",
            ]
        )
        return "\n".join(lines) + "\n"


metrics_registry = MetricsRegistry()
_otel_active: bool = False


class ObservabilityMiddleware:
    """Pure ASGI middleware that injects X-Request-ID and records HTTP metrics."""

    def __init__(self, app: ASGIApp, *, registry: MetricsRegistry | None = None) -> None:
        self.app = app
        self.registry = registry or metrics_registry

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming_id: str | None = None
        for key, value in scope.get("headers", []):
            if key.lower() == b"x-request-id":
                incoming_id = value.decode("latin-1", errors="ignore")
                break
        request_id = _sanitize_request_id(incoming_id)
        scope.setdefault("state", {})["request_id"] = request_id

        status_code = 500
        is_event_stream = False
        start = time.perf_counter()

        async def send_wrapper(message: Message) -> None:
            nonlocal status_code, is_event_stream
            if message["type"] == "http.response.start":
                status_code = int(message.get("status", 500))
                headers = list(message.get("headers", []))
                for k, v in headers:
                    if k.lower() == b"content-type" and b"text/event-stream" in v.lower():
                        is_event_stream = True
                if not any(k.lower() == b"x-request-id" for k, _ in headers):
                    headers.append((b"x-request-id", request_id.encode("ascii")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            duration_ms = (time.perf_counter() - start) * 1000.0
            route = _normalize_route_from_scope(scope)
            if route != "/metrics":
                self.registry.record_http_request(
                    method=str(scope.get("method", "GET")),
                    route=route,
                    status_code=status_code,
                    duration_ms=duration_ms,
                    record_latency=not is_event_stream,
                )


def _init_opentelemetry(app: FastAPI) -> bool:
    """Initialize OpenTelemetry tracer when enabled; degrade to no-op safely."""
    global _otel_active
    if not settings.otel_enabled:
        _otel_active = False
        return False

    if getattr(app.state, "_otel_initialized", False):
        _otel_active = True
        return True

    try:
        from opentelemetry import trace
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError:
        logger.warning(
            "OTEL_ENABLED=true but opentelemetry-sdk is not installed; degrading to no-op"
        )
        _otel_active = False
        return False

    resource = Resource.create({"service.name": settings.otel_service_name})
    provider = TracerProvider(resource=resource)

    endpoint = settings.otel_exporter_otlp_endpoint.strip()
    if endpoint:
        try:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

            exporter = OTLPSpanExporter(endpoint=endpoint)
            provider.add_span_processor(BatchSpanProcessor(exporter))
        except ImportError:
            logger.warning(
                "OTLP exporter package not installed; continuing with in-process tracer only"
            )

    trace.set_tracer_provider(provider)

    if app.middleware_stack is None:
        try:
            from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

            FastAPIInstrumentor.instrument_app(app)
        except Exception:
            logger.debug("FastAPIInstrumentor unavailable; skipping auto-instrumentation")
    else:
        logger.warning(
            "Skipping FastAPIInstrumentor because middleware_stack is already built"
        )

    app.state._otel_initialized = True
    _otel_active = True
    logger.info("OpenTelemetry tracer initialized for service %s", settings.otel_service_name)
    return True


def register_observability_routes_and_middleware(
    app: FastAPI,
    *,
    registry: MetricsRegistry | None = None,
) -> None:
    """Attach HTTP observability middleware and /metrics route idempotently."""
    active_registry = registry or metrics_registry
    if (
        not getattr(app.state, "_observability_middleware_added", False)
        and app.middleware_stack is None
    ):
        app.add_middleware(ObservabilityMiddleware, registry=active_registry)
        app.state._observability_middleware_added = True

    if not getattr(app.state, "_observability_metrics_route_added", False):
        has_metrics = any(getattr(r, "path", None) == "/metrics" for r in app.routes)
        if not has_metrics:

            @app.get("/metrics", tags=["system"], include_in_schema=False)
            async def prometheus_metrics() -> Response:
                if not settings.metrics_enabled:
                    raise HTTPException(
                        status_code=status.HTTP_404_NOT_FOUND,
                        detail="Metrics endpoint disabled",
                    )
                return Response(
                    content=active_registry.render_prometheus(),
                    media_type=PROMETHEUS_CONTENT_TYPE,
                )

        app.state._observability_metrics_route_added = True

    if settings.otel_enabled and app.middleware_stack is None:
        _init_opentelemetry(app)


def setup_observability(
    app: FastAPI,
    *,
    registry: MetricsRegistry | None = None,
) -> dict[str, Any]:
    """Configure observability middleware, /metrics endpoint, and optional OTel tracer.

    Safe to invoke both before app startup and inside the FastAPI lifespan.
    """
    register_observability_routes_and_middleware(app, registry=registry)
    otel_active = _init_opentelemetry(app)
    return {
        "otel_enabled": bool(settings.otel_enabled),
        "otel_active": otel_active,
        "otel_service_name": settings.otel_service_name,
        "metrics_enabled": bool(settings.metrics_enabled),
    }


def get_observability_status() -> dict[str, Any]:
    return {
        "otel_enabled": bool(settings.otel_enabled),
        "otel_active": bool(_otel_active and settings.otel_enabled),
        "otel_service_name": settings.otel_service_name,
        "metrics_enabled": bool(settings.metrics_enabled),
    }


__all__ = [
    "PROMETHEUS_CONTENT_TYPE",
    "MetricsRegistry",
    "ObservabilityMiddleware",
    "get_observability_status",
    "metrics_registry",
    "register_observability_routes_and_middleware",
    "setup_observability",
]
