"""Approval endpoints — the Human-in-the-Loop gate inbox."""

import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.ai.agent_runtime import AgentRuntime, RuntimeDeps
from app.ai.tool_executor import OrgToolExecutor
from app.api.deps import TenantContext, get_tenant_context
from app.core.config import settings
from app.schemas import ApprovalCreate, ApprovalDecision, ApprovalList, ApprovalRead
from app.services.approval_service import (
    ApprovalAlreadyDecided,
    ApprovalNotFound,
    ApprovalService,
)
from app.services.notification_router import NotificationRouter
from app.workers.arq_worker import enqueue_job

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/approvals", tags=["approvals"])


def _service(context: TenantContext) -> ApprovalService:
    return ApprovalService(context.session, context.org_id)


def _resumer(context: TenantContext):
    """Resume a paused run via ARQ worker (when enabled) or inline with real OrgToolExecutor."""

    async def enqueue(name: str, **kwargs) -> str | None:
        if name != "agent_resume":
            return None
        if settings.agent_execution_mode == "worker":
            job_id = await enqueue_job(
                "agent_resume",
                org_id=str(kwargs["org_id"]),
                run_id=str(kwargs["run_id"]),
                approved=bool(kwargs["approved"]),
                note=kwargs.get("note"),
                user_id=str(context.user_id),
            )
            if job_id is not None:
                return job_id

        executor = OrgToolExecutor(context.session, context.org_id, actor_user_id=context.user_id)
        mcp_tools = {spec.name: spec for spec in await executor.discover_mcp_tools()}
        runtime = AgentRuntime(
            context.session,
            RuntimeDeps(
                tool_executor=executor,
                notifier=_notifier(context),
                extra_tools=mcp_tools,
                requested_by=str(context.user_id),
            ),
        )
        run = await runtime.resume_run(
            kwargs["run_id"], approved=kwargs["approved"], decision_note=kwargs.get("note")
        )
        return f"inline:{run.status}"

    return enqueue


def _notifier(context: TenantContext):
    async def notify(event: str, payload: dict) -> None:
        service = NotificationRouter(context.session, payload.get("org_id") or context.org_id)
        title = {
            "approval_requested": "🛑 Un agente solicita tu aprobación",
            "run_finished": "🤖 Un agente finalizó su tarea",
        }.get(event, f"Evento de agente: {event}")
        channels = (
            ["in_app", "push", "slack", "email"]
            if event == "approval_requested"
            else ["in_app"]
        )
        await service.dispatch(
            user_id=payload.get("user_id") or context.user_id,
            title=title,
            body=str(payload.get("summary") or payload.get("approval_title") or ""),
            category="approval" if event == "approval_requested" else "agent",
            data={"event": event, **payload},
            channels=channels,
        )

    return notify


@router.get("", response_model=ApprovalList)
async def list_approvals(
    status_filter: str | None = Query(default=None, alias="status"),
    task_id: str | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
    context: TenantContext = Depends(get_tenant_context),
) -> ApprovalList:
    approvals, total = await _service(context).list(
        status=status_filter, task_id=task_id, offset=offset, limit=limit
    )
    return ApprovalList(
        items=[ApprovalRead.from_approval(approval) for approval in approvals], total=total
    )


@router.post("", response_model=ApprovalRead, status_code=status.HTTP_201_CREATED)
async def create_approval(
    payload: ApprovalCreate,
    context: TenantContext = Depends(get_tenant_context),
) -> ApprovalRead:
    approval = await _service(context).create(payload.model_dump(), requested_by=str(context.user_id))
    return ApprovalRead.from_approval(approval)


@router.get("/{approval_id}", response_model=ApprovalRead)
async def get_approval(
    approval_id: uuid.UUID,
    context: TenantContext = Depends(get_tenant_context),
) -> ApprovalRead:
    try:
        approval = await _service(context).get(approval_id)
    except ApprovalNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return ApprovalRead.from_approval(approval)


@router.post("/{approval_id}/decide", response_model=ApprovalRead)
async def decide_approval(
    approval_id: uuid.UUID,
    payload: ApprovalDecision,
    context: TenantContext = Depends(get_tenant_context),
) -> ApprovalRead:
    """Approve or reject; paused agent runs resume immediately (inline)."""
    try:
        approval = await ApprovalService(
            context.session, context.org_id, enqueue=_resumer(context)
        ).decide(
            approval_id,
            decided_by=context.user_id,
            approve=payload.approve,
            note=payload.note,
        )
    except ApprovalNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ApprovalAlreadyDecided as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - resume failures shouldn't lose the decision
        logger.warning("Agent resume after approval %s failed: %s", approval_id, exc)
        approval = await _service(context).get(approval_id)
    return ApprovalRead.from_approval(approval)




__all__ = ["router"]
