"""Workflow endpoints — visual builder CRUD + run execution."""

import logging
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select

from app.api.deps import TenantContext, get_tenant_context
from app.api.v1.events import publish_event
from app.core.config import settings
from app.db.models import RunStatus, Workflow, WorkflowRun, WorkflowRunStep
from app.schemas import (
    WorkflowCreate,
    WorkflowDefinition,
    WorkflowRead,
    WorkflowRunCreate,
    WorkflowRunList,
    WorkflowRunRead,
    WorkflowUpdate,
)
from app.services.audit_service import record_audit
from app.services.quota_service import QuotaExceededError, QuotaService
from app.workers.arq_worker import enqueue_job
from app.workflows.dag_engine import DAGEngine, DAGValidationError
from app.workflows.node_executors import NodeExecutorRegistry, build_workflow_services
from app.workflows.templates import list_templates

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/workflows", tags=["workflows"])


async def _get_owned(context: TenantContext, workflow_id: uuid.UUID) -> Workflow:
    workflow = await context.session.get(Workflow, workflow_id)
    if workflow is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workflow not found")
    return workflow


@router.get("/templates")
async def get_templates() -> list[dict]:
    return list_templates()


@router.post("/from-template/{key}", response_model=WorkflowRead, status_code=status.HTTP_201_CREATED)
async def create_from_template(
    key: str,
    context: TenantContext = Depends(get_tenant_context),
) -> WorkflowRead:
    from app.workflows.templates import get_template

    template = get_template(key)
    if template is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Template not found")
    try:
        await QuotaService(context.session, context.org_id).check_quota(
            context.org_id, "workflows"
        )
    except QuotaExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
        ) from exc
    workflow = Workflow(
        org_id=context.org_id,
        name=template["name"],
        description=template["description"],
        definition=template["definition"],
        trigger_type=template["trigger_type"],
        created_by=context.user_id,
    )
    context.session.add(workflow)
    await context.session.flush()
    return WorkflowRead.model_validate(workflow)


@router.get("", response_model=list[WorkflowRead])
async def list_workflows(context: TenantContext = Depends(get_tenant_context)) -> list[WorkflowRead]:
    result = await context.session.execute(
        select(Workflow).order_by(Workflow.created_at.desc()).limit(200)
    )
    return [WorkflowRead.model_validate(workflow) for workflow in result.scalars()]


@router.post("", response_model=WorkflowRead, status_code=status.HTTP_201_CREATED)
async def create_workflow(
    payload: WorkflowCreate,
    context: TenantContext = Depends(get_tenant_context),
) -> WorkflowRead:
    try:
        await QuotaService(context.session, context.org_id).check_quota(
            context.org_id, "workflows"
        )
    except QuotaExceededError as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
        ) from exc
    workflow = Workflow(
        org_id=context.org_id,
        name=payload.name,
        description=payload.description,
        definition=payload.definition.model_dump(),
        trigger_type=payload.trigger_type,
        created_by=context.user_id,
    )
    context.session.add(workflow)
    await context.session.flush()
    return WorkflowRead.model_validate(workflow)


@router.get("/{workflow_id}", response_model=WorkflowRead)
async def get_workflow(workflow_id: uuid.UUID, context: TenantContext = Depends(get_tenant_context)) -> WorkflowRead:
    return WorkflowRead.model_validate(await _get_owned(context, workflow_id))


@router.patch("/{workflow_id}", response_model=WorkflowRead)
async def update_workflow(
    workflow_id: uuid.UUID,
    payload: WorkflowUpdate,
    context: TenantContext = Depends(get_tenant_context),
) -> WorkflowRead:
    workflow = await _get_owned(context, workflow_id)
    data = payload.model_dump(exclude_unset=True)
    if data.get("is_active") is True and not workflow.is_active:
        try:
            await QuotaService(context.session, context.org_id).check_quota(
                context.org_id, "workflows"
            )
        except QuotaExceededError as exc:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=str(exc)
            ) from exc
    if "definition" in data and data["definition"] is not None:
        try:
            WorkflowDefinition.model_validate(data["definition"])
        except Exception as exc:
            raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
        workflow.version += 1
    for field, value in data.items():
        if value is not None:
            setattr(workflow, field, value)
    return WorkflowRead.model_validate(workflow)


@router.delete("/{workflow_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workflow(workflow_id: uuid.UUID, context: TenantContext = Depends(get_tenant_context)) -> None:
    workflow = await _get_owned(context, workflow_id)
    await context.session.delete(workflow)


@router.post("/{workflow_id}/runs", response_model=WorkflowRunRead, status_code=status.HTTP_202_ACCEPTED)
async def start_run(
    workflow_id: uuid.UUID,
    payload: WorkflowRunCreate,
    context: TenantContext = Depends(get_tenant_context),
) -> WorkflowRunRead:
    """Create a run and execute it inline (worker offload is an upgrade path)."""
    workflow = await _get_owned(context, workflow_id)
    if not workflow.is_active:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Workflow is disabled")

    try:
        WorkflowDefinition.model_validate(workflow.definition)
    except Exception as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    run = WorkflowRun(
        org_id=context.org_id,
        workflow_id=workflow.id,
        status=RunStatus.PENDING.value if settings.agent_execution_mode == "worker" else RunStatus.RUNNING.value,
        input=payload.input,
        triggered_by=context.user_id,
        started_at=datetime.now(UTC),
    )
    context.session.add(run)
    await context.session.flush()
    await record_audit(
        context.session,
        org_id=context.org_id,
        actor_user_id=context.user_id,
        action="workflow.run_started",
        resource_type="workflow_run",
        resource_id=run.id,
        data={"workflow_id": str(workflow.id), "mode": settings.agent_execution_mode},
    )

    if settings.agent_execution_mode == "worker":
        job_id = await enqueue_job(
            "workflow_run_execute",
            org_id=str(context.org_id),
            run_id=str(run.id),
            user_id=str(context.user_id),
        )
        if job_id is not None:
            return WorkflowRunRead.from_run(run, steps=[])
        run.status = RunStatus.RUNNING.value

    services = build_workflow_services(
        context.session,
        str(context.org_id),
        user_id=str(context.user_id),
        enqueue=enqueue_job,
    )
    registry = NodeExecutorRegistry(services)
    engine = DAGEngine(registry)

    async def on_step(run_step) -> None:  # StepOutcome
        pass  # steps are persisted after completion (single write per step)

    try:
        summary = await engine.execute(workflow.definition, payload.input, on_step=on_step)
    except DAGValidationError as exc:
        run.status = RunStatus.FAILED.value
        run.error = str(exc)
        run.finished_at = datetime.now(UTC)
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    run.status = summary["status"]
    run.output = {"steps": summary["steps"]}
    run.finished_at = datetime.now(UTC)
    for index, step in enumerate(summary["steps"]):
        context.session.add(
            WorkflowRunStep(
                org_id=context.org_id,
                run_id=run.id,
                seq=index,
                node_id=str(step["node_id"]),
                node_type=str(step["node_type"]),
                status=str(step["status"]),
                output=dict(step.get("output") or {}),
                error=step.get("error"),
                finished_at=run.finished_at,
            )
        )
    await context.session.flush()
    await publish_event(
        context.org_id,
        "workflow.run_finished",
        {"workflow_id": str(workflow.id), "run_id": str(run.id), "status": run.status},
    )
    steps_result = await context.session.execute(
        select(WorkflowRunStep).where(WorkflowRunStep.run_id == run.id).order_by(WorkflowRunStep.seq.asc())
    )
    return WorkflowRunRead.from_run(run, steps=list(steps_result.scalars()))


@router.get("/{workflow_id}/runs", response_model=WorkflowRunList)
async def list_runs(
    workflow_id: uuid.UUID,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=25, ge=1, le=100),
    context: TenantContext = Depends(get_tenant_context),
) -> WorkflowRunList:
    await _get_owned(context, workflow_id)
    total = (
        await context.session.execute(
            select(func.count())
            .select_from(WorkflowRun)
            .where(WorkflowRun.workflow_id == workflow_id)
        )
    ).scalar_one()
    result = await context.session.execute(
        select(WorkflowRun)
        .where(WorkflowRun.workflow_id == workflow_id)
        .order_by(WorkflowRun.created_at.desc())
        .offset(offset)
        .limit(limit)
    )
    runs = list(result.scalars())
    steps_by_run: dict[uuid.UUID, list[WorkflowRunStep]] = {}
    if runs:
        steps_result = await context.session.execute(
            select(WorkflowRunStep)
            .where(WorkflowRunStep.run_id.in_([run.id for run in runs]))
            .order_by(WorkflowRunStep.seq.asc())
        )
        for step in steps_result.scalars():
            steps_by_run.setdefault(step.run_id, []).append(step)
    return WorkflowRunList(
        items=[WorkflowRunRead.from_run(run, steps=steps_by_run.get(run.id, [])) for run in runs],
        total=int(total),
    )


@router.get("/runs/{run_id}", response_model=WorkflowRunRead)
async def get_run(run_id: uuid.UUID, context: TenantContext = Depends(get_tenant_context)) -> WorkflowRunRead:
    run = await context.session.get(WorkflowRun, run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Run not found")
    steps_result = await context.session.execute(
        select(WorkflowRunStep).where(WorkflowRunStep.run_id == run.id).order_by(WorkflowRunStep.seq.asc())
    )
    return WorkflowRunRead.from_run(run, steps=list(steps_result.scalars()))


_ = settings  # reserved for worker-offload config
__all__ = ["router"]
