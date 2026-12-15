"""Observability and per-organization quota admin endpoints (RLS + explicit org_id)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select

from app.api.deps import TenantContext, require_admin
from app.core.observability import get_observability_status, metrics_registry
from app.db.models import (
    AgentRun,
    AgentRunStatus,
    Approval,
    ApprovalStatus,
    RunStatus,
    SandboxRun,
    SandboxStatus,
    WebhookDelivery,
    WebhookDeliveryStatus,
    WorkflowRun,
)
from app.schemas.observability import (
    HttpMetricsSummary,
    ObservabilitySummaryRead,
    OrgQuotasRead,
    OrgQuotasUpdate,
    TelemetryStatusRead,
    WindowSuccessRate,
)
from app.services.quota_service import QuotaService, QuotaValidationError

router = APIRouter(prefix="/observability", tags=["observability"])


def _build_success_rate(
    counts_by_status: dict[str, int],
    *,
    succeeded_statuses: tuple[str, ...],
    failed_statuses: tuple[str, ...],
) -> WindowSuccessRate:
    total = sum(counts_by_status.values())
    succeeded = sum(counts_by_status.get(st, 0) for st in succeeded_statuses)
    failed = sum(counts_by_status.get(st, 0) for st in failed_statuses)
    completed = succeeded + failed
    rate = round((succeeded / completed) * 100.0, 1) if completed > 0 else 0.0
    return WindowSuccessRate(
        total=total,
        succeeded=succeeded,
        failed=failed,
        success_rate_pct=rate,
    )


async def _status_counts(
    context: TenantContext,
    model: type[AgentRun] | type[WorkflowRun] | type[SandboxRun],
    cutoff: datetime,
) -> dict[str, int]:
    stmt = (
        select(model.status, func.count())
        .where(model.org_id == context.org_id, model.created_at >= cutoff)
        .group_by(model.status)
    )
    rows = (await context.session.execute(stmt)).all()
    return {str(row[0]): int(row[1]) for row in rows}


@router.get("/summary", response_model=ObservabilitySummaryRead)
async def get_observability_summary(
    context: TenantContext = Depends(require_admin),
) -> ObservabilitySummaryRead:
    """Return 7-day execution health, DLQ dead-letters, pending approvals, HTTP latency & quotas."""
    window_days = 7
    cutoff = datetime.now(UTC) - timedelta(days=window_days)

    quota_service = QuotaService(context.session, context.org_id)
    quotas_data = await quota_service.get_org_usage_and_quotas(context.org_id)

    agent_counts = await _status_counts(context, AgentRun, cutoff)
    workflow_counts = await _status_counts(context, WorkflowRun, cutoff)
    sandbox_counts = await _status_counts(context, SandboxRun, cutoff)

    dlq_dead_letters = int(
        (
            await context.session.execute(
                select(func.count())
                .select_from(WebhookDelivery)
                .where(
                    WebhookDelivery.org_id == context.org_id,
                    WebhookDelivery.status == WebhookDeliveryStatus.DEAD_LETTER.value,
                )
            )
        ).scalar_one()
    )

    approvals_pending = int(
        (
            await context.session.execute(
                select(func.count())
                .select_from(Approval)
                .where(
                    Approval.org_id == context.org_id,
                    Approval.status == ApprovalStatus.PENDING.value,
                )
            )
        ).scalar_one()
    )
    metrics_registry.set_approvals_pending(approvals_pending, org_id=context.org_id)

    return ObservabilitySummaryRead(
        org_id=str(context.org_id),
        window_days=window_days,
        quotas=OrgQuotasRead.model_validate(quotas_data),
        agent_runs_7d=_build_success_rate(
            agent_counts,
            succeeded_statuses=(AgentRunStatus.SUCCEEDED.value,),
            failed_statuses=(AgentRunStatus.FAILED.value,),
        ),
        workflow_runs_7d=_build_success_rate(
            workflow_counts,
            succeeded_statuses=(RunStatus.SUCCEEDED.value,),
            failed_statuses=(RunStatus.FAILED.value,),
        ),
        sandbox_runs_7d=_build_success_rate(
            sandbox_counts,
            succeeded_statuses=(SandboxStatus.SUCCEEDED.value,),
            failed_statuses=(SandboxStatus.FAILED.value, SandboxStatus.TIMED_OUT.value),
        ),
        webhook_dlq_dead_letters=dlq_dead_letters,
        approvals_pending=approvals_pending,
        http_metrics=HttpMetricsSummary.model_validate(metrics_registry.http_summary()),
        telemetry=TelemetryStatusRead.model_validate(get_observability_status()),
    )


@router.get("/quotas", response_model=OrgQuotasRead)
async def get_org_quotas(
    context: TenantContext = Depends(require_admin),
) -> OrgQuotasRead:
    """Return configured monthly quotas and real-time usage for the active organization."""
    data = await QuotaService(context.session, context.org_id).get_org_usage_and_quotas(
        context.org_id
    )
    return OrgQuotasRead.model_validate(data)


@router.patch("/quotas", response_model=OrgQuotasRead)
async def update_org_quotas(
    payload: OrgQuotasUpdate,
    context: TenantContext = Depends(require_admin),
) -> OrgQuotasRead:
    """Update organization quotas (admin/owner only) and write an audit log entry."""
    updates = payload.model_dump(exclude_none=True)
    if not updates:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide at least one quota field to update",
        )
    service = QuotaService(context.session, context.org_id)
    try:
        updated = await service.update_org_quotas(
            context.org_id,
            updates,
            actor_user_id=context.user_id,
        )
    except QuotaValidationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return OrgQuotasRead.model_validate(updated)


__all__ = ["router"]
