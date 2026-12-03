"""Task endpoints — the operational panel's core CRUD + agent assignment."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.deps import TenantContext, get_tenant_context, require_role
from app.core.rbac import Role
from app.db.models import TASK_PRIORITIES, TASK_STATUSES
from app.schemas import TaskCreate, TaskList, TaskRead, TaskUpdate
from app.services.notification_router import NotificationRouter
from app.services.task_orchestrator import TaskNotFound, TaskOrchestrator

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _orchestrator(context: TenantContext) -> TaskOrchestrator:
    return TaskOrchestrator(context.session, context.org_id)


@router.get("", response_model=TaskList)
async def list_tasks(
    status_filter: str | None = Query(default=None, alias="status"),
    priority: str | None = None,
    assignee_type: str | None = None,
    assignee_user_id: str | None = None,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    context: TenantContext = Depends(get_tenant_context),
) -> TaskList:
    if status_filter and status_filter not in TASK_STATUSES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown status")
    if priority and priority not in TASK_PRIORITIES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown priority")
    tasks, total = await _orchestrator(context).list(
        status=status_filter,
        priority=priority,
        assignee_type=assignee_type,
        assignee_user_id=assignee_user_id,
        offset=offset,
        limit=limit,
    )
    return TaskList(items=[TaskRead.from_task(task) for task in tasks], total=total)


@router.post("", response_model=TaskRead, status_code=status.HTTP_201_CREATED)
async def create_task(
    payload: TaskCreate,
    context: TenantContext = Depends(get_tenant_context),
) -> TaskRead:
    data = payload.model_dump()
    if data["priority"] not in TASK_PRIORITIES:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown priority")
    if data["assignee_type"] not in ("human", "agent"):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown assignee_type")
    if data["assignee_type"] == "agent":
        # Agent-assigned tasks require the explicit authorization flag.
        data.setdefault("agent_label_authorized", True)
    task = await _orchestrator(context).create(data, created_by=str(context.user_id))
    return TaskRead.from_task(task)


@router.get("/{task_id}", response_model=TaskRead)
async def get_task(task_id: uuid.UUID, context: TenantContext = Depends(get_tenant_context)) -> TaskRead:
    try:
        task = await _orchestrator(context).get(task_id)
    except TaskNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return TaskRead.from_task(task)


@router.patch("/{task_id}", response_model=TaskRead)
async def update_task(
    task_id: uuid.UUID,
    payload: TaskUpdate,
    context: TenantContext = Depends(get_tenant_context),
) -> TaskRead:
    data = payload.model_dump(exclude_unset=True)
    try:
        task = await _orchestrator(context).update(task_id, data)
    except TaskNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return TaskRead.from_task(task)


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(task_id: uuid.UUID, context: TenantContext = Depends(get_tenant_context)) -> None:
    try:
        await _orchestrator(context).delete(task_id)
    except TaskNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc


@router.post("/{task_id}/authorize-agent", response_model=TaskRead)
async def authorize_agent(
    task_id: uuid.UUID,
    authorized: bool = True,
    context: TenantContext = Depends(require_role(Role.ADMIN)),
) -> TaskRead:
    """Human grant/revocation of the agent-execution authorization (Linear label equivalent)."""
    try:
        task = await _orchestrator(context).authorize_agent_on_task(task_id, authorized=authorized)
    except TaskNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    return TaskRead.from_task(task)


@router.post("/{task_id}/notify", status_code=status.HTTP_202_ACCEPTED)
async def notify_assignee(
    task_id: uuid.UUID,
    channels: list[str] = Query(default=["in_app"]),
    context: TenantContext = Depends(get_tenant_context),
) -> dict:
    """Send a multichannel notification about this task to its assignee."""
    try:
        task = await _orchestrator(context).get(task_id)
    except TaskNotFound as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if task.assignee_user_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Task has no human assignee")
    router_service = NotificationRouter(context.session, context.org_id)
    results = await router_service.dispatch(
        user_id=task.assignee_user_id,
        title=f"Tarea: {task.title}",
        body=task.description or "",
        category="task",
        data={"task_id": str(task.id), "status": task.status},
        task_id=task.id,
        channels=channels,
    )
    return {
        "dispatched": [
            {"channel": r.channel, "ok": r.ok, "detail": r.detail} for r in results
        ]
    }


__all__ = ["router"]
