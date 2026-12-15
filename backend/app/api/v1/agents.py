"""Agent endpoints — run lifecycle, profiles and the tool surface."""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select

from app.ai.agent_runtime import (
    AgentAuthorizationError,
    AgentRuntime,
    RuntimeDeps,
)
from app.ai.profiles import UnknownProfileError, list_profiles, resolve_profile
from app.ai.tool_executor import OrgToolExecutor
from app.ai.tool_registry import list_tools
from app.api.deps import TenantContext, get_tenant_context
from app.api.v1.events import publish_event
from app.core.config import settings
from app.core.observability import metrics_registry
from app.db.models import AgentRun, AgentRunStatus, AgentRunStep, Notification
from app.schemas import AgentRunCreate, AgentRunList, AgentRunRead
from app.services.audit_service import record_audit
from app.services.notification_router import NotificationRouter
from app.services.quota_service import QuotaExceededError, QuotaService, extract_run_tokens
from app.services.task_orchestrator import TaskNotFound, TaskOrchestrator
from app.workers.arq_worker import enqueue_job

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/agents", tags=["agents"])


def _deps(context: TenantContext) -> RuntimeDeps:
    async def notifier(event: str, payload: dict[str, Any]) -> None:
        """Route runtime events to the multichannel notification service."""
        router_service = NotificationRouter(context.session, payload.get("org_id") or context.org_id)
        title = {
            "approval_requested": "🛑 Un agente solicita tu aprobación",
            "run_finished": "🤖 Un agente finalizó su tarea",
        }.get(event, f"Evento de agente: {event}")
        channels = ["in_app", "push", "slack", "email"] if event == "approval_requested" else ["in_app"]
        await router_service.dispatch(
            user_id=payload.get("user_id") or context.user_id,
            title=title,
            body=str(payload.get("summary") or payload.get("approval_title") or ""),
            category="agent",
            data={"event": event, **payload},
            channels=channels,
        )

    executor = OrgToolExecutor(context.session, context.org_id, actor_user_id=context.user_id)
    return RuntimeDeps(
        tool_executor=executor,
        notifier=notifier,
        requested_by=str(context.user_id),
    )


async def _load_steps(context: TenantContext, run_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[AgentRunStep]]:
    """Preload run steps in one query (lazy loads are illegal in encoding)."""
    if not run_ids:
        return {}
    result = await context.session.execute(
        select(AgentRunStep)
        .where(AgentRunStep.run_id.in_(run_ids))
        .order_by(AgentRunStep.seq.asc())
    )
    grouped: dict[uuid.UUID, list[AgentRunStep]] = {}
    for step in result.scalars():
        grouped.setdefault(step.run_id, []).append(step)
    return grouped


@router.get("/profiles")
async def get_profiles() -> list[dict]:
    """Available LLM profiles (multi-LLM agnostic layer)."""
    return list_profiles()


@router.get("/tools")
async def get_tools() -> list[dict]:
    """The vetted tool surface agents can call (approval flags included)."""
    return list_tools()


@router.post("/runs", response_model=AgentRunRead, status_code=status.HTTP_202_ACCEPTED)
async def start_agent_run(
    payload: AgentRunCreate,
    context: TenantContext = Depends(get_tenant_context),
) -> AgentRunRead:
    """Queue an AI agent run for a task (validates the Linear authorization gate)."""
    quota_service = QuotaService(context.session, context.org_id)
    try:
        await quota_service.check_quota(context.org_id, "agent_runs")
        await quota_service.check_quota(context.org_id, "llm_tokens")
    except QuotaExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
        ) from exc

    try:
        run = await TaskOrchestrator(context.session, context.org_id).start_agent_run(
            payload.task_id,
            requested_by=str(context.user_id),
            profile_name=payload.provider if payload.provider in {p["provider"] for p in list_profiles()} else None,
            goal=payload.goal,
            deps=_deps(context),
        )
    except AgentAuthorizationError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except TaskNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc

    if payload.model:
        run.model = payload.model
    if payload.system_prompt:
        run.system_prompt = payload.system_prompt
    await context.session.flush()
    await record_audit(
        context.session,
        org_id=context.org_id,
        actor_user_id=context.user_id,
        action="agent.run_started",
        resource_type="agent_run",
        resource_id=run.id,
        data={"task_id": str(payload.task_id), "mode": settings.agent_execution_mode},
    )

    if settings.agent_execution_mode == "worker":
        job_id = await enqueue_job(
            "agent_run_execute",
            org_id=str(context.org_id),
            run_id=str(run.id),
            user_id=str(context.user_id),
        )
        if job_id is not None:
            metrics_registry.record_agent_run(run.status)
            steps = await _load_steps(context, [run.id])
            return AgentRunRead.from_run(run, steps=steps.get(run.id, []))

    deps = _deps(context)
    if isinstance(deps.tool_executor, OrgToolExecutor) and not deps.extra_tools:
        deps.extra_tools = {spec.name: spec for spec in await deps.tool_executor.discover_mcp_tools()}
    runtime = AgentRuntime(context.session, deps)
    try:
        run = await runtime.execute_run(str(run.id))
    except Exception as exc:
        logger.exception("Agent run %s failed", run.id)
        run.status = AgentRunStatus.FAILED.value
        run.error = str(exc)[:500]
        run.finished_at = datetime.now(UTC)
    metrics_registry.record_agent_run(run.status)
    metrics_registry.record_llm_tokens(extract_run_tokens(run.token_usage))
    steps = await _load_steps(context, [run.id])
    return AgentRunRead.from_run(run, steps=steps.get(run.id, []))


@router.get("/runs", response_model=AgentRunList)
async def list_agent_runs(
    status_filter: str | None = Query(default=None, alias="status"),
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
    context: TenantContext = Depends(get_tenant_context),
) -> AgentRunList:
    conditions = [AgentRun.org_id == context.org_id]
    if status_filter:
        conditions.append(AgentRun.status == status_filter)
    total = (
        await context.session.execute(
            select(func.count()).select_from(AgentRun).where(*conditions)
        )
    ).scalar_one()
    result = await context.session.execute(
        select(AgentRun).where(*conditions).order_by(AgentRun.created_at.desc()).offset(offset).limit(limit)
    )
    runs = list(result.scalars())
    steps = await _load_steps(context, [run.id for run in runs])
    return AgentRunList(
        items=[AgentRunRead.from_run(run, steps=steps.get(run.id, [])) for run in runs],
        total=int(total),
    )


@router.get("/runs/{run_id}", response_model=AgentRunRead)
async def get_agent_run(run_id: uuid.UUID, context: TenantContext = Depends(get_tenant_context)) -> AgentRunRead:
    run = await context.session.get(AgentRun, run_id)
    if run is None or run.org_id != context.org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent run not found")
    steps = await _load_steps(context, [run.id])
    return AgentRunRead.from_run(run, steps=steps.get(run.id, []))


@router.post("/runs/{run_id}/cancel", response_model=AgentRunRead)
async def cancel_agent_run(run_id: uuid.UUID, context: TenantContext = Depends(get_tenant_context)) -> AgentRunRead:
    run = await context.session.get(AgentRun, run_id)
    if run is None or run.org_id != context.org_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent run not found")
    if run.status in (AgentRunStatus.SUCCEEDED.value, AgentRunStatus.FAILED.value, AgentRunStatus.CANCELLED.value):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"Run already {run.status}")
    run.status = AgentRunStatus.CANCELLED.value
    run.finished_at = datetime.now(UTC)
    await record_audit(
        context.session,
        org_id=context.org_id,
        actor_user_id=context.user_id,
        action="agent.run_cancelled",
        resource_type="agent_run",
        resource_id=run.id,
    )
    await publish_event(
        context.org_id,
        "agent.cancelled",
        {"agent_run_id": str(run.id), "status": run.status},
    )
    steps = await _load_steps(context, [run.id])
    return AgentRunRead.from_run(run, steps=steps.get(run.id, []))


@router.get("/notifications/recent", response_model=list[dict])
async def recent_agent_notifications(
    limit: int = Query(default=10, ge=1, le=50),
    context: TenantContext = Depends(get_tenant_context),
) -> list[dict]:
    result = await context.session.execute(
        select(Notification)
        .where(
            Notification.org_id == context.org_id,
            Notification.user_id == context.user_id,
            Notification.category == "agent",
        )
        .order_by(Notification.created_at.desc())
        .limit(limit)
    )
    return [
        {
            "id": str(notification.id),
            "title": notification.title,
            "body": notification.body,
            "created_at": notification.created_at.isoformat(),
        }
        for notification in result.scalars()
    ]


_ = (UnknownProfileError, resolve_profile)  # re-exported for future org defaults
__all__ = ["router"]
