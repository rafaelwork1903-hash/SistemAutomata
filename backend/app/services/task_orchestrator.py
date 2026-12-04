"""Task orchestrator — task lifecycle, agent assignment and Linear sync."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agent_runtime import (
    AgentAuthorizationError,
    AgentRunNotFound,
    AgentRuntime,
    RuntimeDeps,
)
from app.db.models import AgentRun, AssigneeType, Task, TaskStatus

logger = logging.getLogger(__name__)


class TaskNotFound(LookupError):
    pass


class TaskOrchestrator:
    def __init__(self, session: AsyncSession, org_id: str | uuid.UUID):
        self.session = session
        self.org_id = str(org_id)

    # ------------------------------------------------------------- queries

    async def get(self, task_id: str | uuid.UUID) -> Task:
        task = await self.session.get(Task, uuid.UUID(str(task_id)))
        if task is None or str(task.org_id) != self.org_id:
            raise TaskNotFound(f"Task {task_id} not found")
        return task

    async def list(
        self,
        *,
        status: str | None = None,
        priority: str | None = None,
        assignee_type: str | None = None,
        assignee_user_id: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[Task], int]:
        conditions = [Task.org_id == uuid.UUID(self.org_id)]
        if status:
            conditions.append(Task.status == status)
        if priority:
            conditions.append(Task.priority == priority)
        if assignee_type:
            conditions.append(Task.assignee_type == assignee_type)
        if assignee_user_id:
            conditions.append(Task.assignee_user_id == uuid.UUID(assignee_user_id))
        total = (
            await self.session.execute(
                select(func.count()).select_from(Task).where(*conditions)
            )
        ).scalar_one()
        rows = await self.session.execute(
            select(Task)
            .where(*conditions)
            .order_by(Task.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(rows.scalars()), int(total)

    # ------------------------------------------------------------ lifecycle

    async def create(self, data: dict[str, Any], *, created_by: str | None = None) -> Task:
        metadata = data.pop("metadata", None) or {}
        task = Task(
            org_id=self.org_id,
            created_by=created_by,
            metadata_=metadata,
            **data,
        )
        self.session.add(task)
        await self.session.flush()
        return task

    async def update(self, task_id: str | uuid.UUID, data: dict[str, Any]) -> Task:
        task = await self.get(task_id)
        metadata = data.pop("metadata", None)
        if metadata is not None:
            task.metadata_ = {**task.metadata_, **metadata}
        new_status = data.get("status")
        for field, value in data.items():
            if value is not None:
                setattr(task, field, value)
        if new_status == TaskStatus.DONE.value and task.completed_at is None:
            task.completed_at = datetime.now(UTC)
        if new_status and new_status != TaskStatus.DONE.value:
            task.completed_at = None
        await self.session.flush()
        return task

    async def delete(self, task_id: str | uuid.UUID) -> None:
        task = await self.get(task_id)
        await self.session.delete(task)
        await self.session.flush()

    # ---------------------------------------------------------------- agents

    async def start_agent_run(
        self,
        task_id: str | uuid.UUID,
        *,
        requested_by: str | None = None,
        profile_name: str | None = None,
        goal: str | None = None,
        deps: RuntimeDeps | None = None,
    ) -> AgentRun:
        """Validate the Linear authorization gate and queue an agent run."""
        await self.get(task_id)  # 404 semantics for foreign tasks
        runtime = AgentRuntime(self.session, deps)
        try:
            return await runtime.start_run(
                org_id=self.org_id,
                task_id=str(task_id),
                requested_by=requested_by,
                profile_name=profile_name,
                goal_override=goal,
            )
        except AgentAuthorizationError:
            raise
        except AgentRunNotFound as exc:
            raise TaskNotFound(str(exc)) from exc

    async def agent_runs(self, task_id: str | uuid.UUID) -> list[AgentRun]:
        await self.get(task_id)
        result = await self.session.execute(
            select(AgentRun)
            .where(AgentRun.task_id == uuid.UUID(str(task_id)), AgentRun.org_id == uuid.UUID(self.org_id))
            .order_by(AgentRun.created_at.desc())
        )
        return list(result.scalars())

    # ---------------------------------------------------------------- linear

    async def attach_linear_issue(
        self,
        task_id: str | uuid.UUID,
        *,
        linear_issue_id: str,
        linear_team_key: str | None = None,
        authorized: bool = False,
    ) -> Task:
        """Bind a task to a Linear issue; ``authorized`` mirrors the agent label."""
        task = await self.get(task_id)
        task.linear_issue_id = linear_issue_id
        task.linear_team_key = linear_team_key
        task.agent_label_authorized = authorized
        await self.session.flush()
        return task

    async def authorize_agent_on_task(self, task_id: str | uuid.UUID, *, authorized: bool) -> Task:
        """Human grant/revocation of the agent label equivalent."""
        task = await self.get(task_id)
        task.agent_label_authorized = authorized
        if authorized and task.assignee_type != AssigneeType.AGENT.value:
            task.assignee_type = AssigneeType.AGENT.value
        await self.session.flush()
        return task


__all__ = ["AgentAuthorizationError", "TaskNotFound", "TaskOrchestrator"]
