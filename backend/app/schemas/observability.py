"""Pydantic schemas for observability telemetry summary and organization quotas."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt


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


class SentinelConfigRead(BaseModel):
    """Normalized organization proactive Sentinel configuration."""

    enabled: bool = False
    monitor_dlq: bool = True
    monitor_blocked_tasks: bool = True
    monitor_failed_runs: bool = True
    monitor_github_ci: bool = False
    auto_launch_agent: bool = False
    cooldown_minutes: int = Field(default=60, ge=15, le=1440)
    last_run_at: str | None = None
    last_alert_at: str | None = None


class SentinelConfigUpdate(BaseModel):
    """Validated update payload for organization Sentinel settings."""

    model_config = ConfigDict(extra="forbid")

    enabled: StrictBool | None = None
    monitor_dlq: StrictBool | None = None
    monitor_blocked_tasks: StrictBool | None = None
    monitor_failed_runs: StrictBool | None = None
    monitor_github_ci: StrictBool | None = None
    auto_launch_agent: StrictBool | None = None
    cooldown_minutes: StrictInt | None = Field(default=None, ge=15, le=1440)


class SentinelFindingItem(BaseModel):
    category: str
    resource_id: str
    title: str
    detail: str | None = None


class SentinelRunSummaryRead(BaseModel):
    org_id: str
    checked_at: str
    enabled: bool
    dlq_dead_letters: int = 0
    failed_agent_runs: int = 0
    failed_workflow_runs: int = 0
    blocked_tasks: int = 0
    overdue_tasks: int = 0
    github_ci_failures: int = 0
    total_findings: int = 0
    agents_launched: int = 0
    launched_task_ids: list[str] = Field(default_factory=list)
    alert_triggered: bool = False
    deduplicated_cooldown: bool = False
    recipients: int = 0
    findings: list[SentinelFindingItem] = Field(default_factory=list)


__all__ = [
    "HttpMetricsSummary",
    "ObservabilitySummaryRead",
    "OrgQuotasRead",
    "OrgQuotasUpdate",
    "QuotaLimitsRead",
    "QuotaUsageRead",
    "QuotaUtilizationRead",
    "SentinelConfigRead",
    "SentinelConfigUpdate",
    "SentinelFindingItem",
    "SentinelRunSummaryRead",
    "TelemetryStatusRead",
    "WindowSuccessRate",
]
