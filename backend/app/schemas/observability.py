"""Pydantic schemas for observability telemetry summary and organization quotas."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, StrictInt


class QuotaLimitsRead(BaseModel):
    max_agent_runs_per_month: int = Field(ge=0)
    max_llm_tokens_per_month: int = Field(ge=0)
    max_sandbox_runs_per_month: int = Field(ge=0)
    max_active_workflows: int = Field(ge=0)


class QuotaUsageRead(BaseModel):
    agent_runs: int = Field(ge=0)
    llm_tokens: int = Field(ge=0)
    sandbox_runs: int = Field(ge=0)
    workflows: int = Field(ge=0)


class QuotaUtilizationRead(BaseModel):
    agent_runs: float = Field(ge=0.0)
    llm_tokens: float = Field(ge=0.0)
    sandbox_runs: float = Field(ge=0.0)
    workflows: float = Field(ge=0.0)


class OrgQuotasRead(BaseModel):
    org_id: str
    period: str
    period_start: str
    period_end: str
    quotas: QuotaLimitsRead
    usage: QuotaUsageRead
    utilization: QuotaUtilizationRead
    unlimited_convention: str = "0 = unlimited"


class OrgQuotasUpdate(BaseModel):
    """Partial update payload for organization quotas (``0`` = unlimited)."""

    model_config = ConfigDict(extra="forbid")

    max_agent_runs_per_month: StrictInt | None = Field(default=None, ge=0)
    max_llm_tokens_per_month: StrictInt | None = Field(default=None, ge=0)
    max_sandbox_runs_per_month: StrictInt | None = Field(default=None, ge=0)
    max_active_workflows: StrictInt | None = Field(default=None, ge=0)


class WindowSuccessRate(BaseModel):
    total: int = 0
    succeeded: int = 0
    failed: int = 0
    success_rate_pct: float = 0.0


class HttpMetricsSummary(BaseModel):
    total_requests: int = 0
    errors_5xx: int = 0
    p50_ms: float = 0.0
    p95_ms: float = 0.0
    avg_ms: float = 0.0


class TelemetryStatusRead(BaseModel):
    otel_enabled: bool
    otel_active: bool
    otel_service_name: str
    metrics_enabled: bool


class ObservabilitySummaryRead(BaseModel):
    org_id: str
    window_days: int = 7
    quotas: OrgQuotasRead
    agent_runs_7d: WindowSuccessRate
    workflow_runs_7d: WindowSuccessRate
    sandbox_runs_7d: WindowSuccessRate
    webhook_dlq_dead_letters: int = 0
    approvals_pending: int = 0
    http_metrics: HttpMetricsSummary
    telemetry: TelemetryStatusRead


__all__ = [
    "HttpMetricsSummary",
    "ObservabilitySummaryRead",
    "OrgQuotasRead",
    "OrgQuotasUpdate",
    "QuotaLimitsRead",
    "QuotaUsageRead",
    "QuotaUtilizationRead",
    "TelemetryStatusRead",
    "WindowSuccessRate",
]
