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
from app.api.v1.events import publish_event
from app.connectors import ConnectorContext, get_connector
from app.db.models import (
    ActorType,
    AgentRun,
    AssigneeType,
    Integration,
    IntegrationStatus,
    Provider,
    Task,
    TaskStatus,
)
from app.services.audit_service import record_audit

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
        await self._sync_external_integrations(task, actor_user_id=created_by)
        await record_audit(
            self.session,
            org_id=self.org_id,
            actor_user_id=created_by,
            actor_type=ActorType.USER.value if created_by else ActorType.SYSTEM.value,
            action="task.created",
            resource_type="task",
            resource_id=task.id,
            data={
                "assignee_type": task.assignee_type,
                "agent_label_authorized": task.agent_label_authorized,
            },
        )
        await publish_event(
            self.org_id,
            "task.created",
            {
                "task_id": str(task.id),
                "title": task.title,
                "assignee_type": task.assignee_type,
                "agent_label_authorized": task.agent_label_authorized,
            },
        )
        return task

    async def _sync_external_integrations(
        self, task: Task, *, actor_user_id: str | None = None
    ) -> None:
        """Best-effort sync with connected Linear and Slack integrations."""
        result = await self.session.execute(
            select(Integration)
            .where(
                Integration.org_id == uuid.UUID(self.org_id),
                Integration.provider.in_([Provider.LINEAR.value, Provider.SLACK.value]),
                Integration.status == IntegrationStatus.CONNECTED.value,
            )
            .order_by(Integration.created_at.asc())
        )
        by_provider: dict[str, Integration] = {}
        for item in result.scalars():
            by_provider.setdefault(item.provider, item)
        if not by_provider:
            return

        linear_int = by_provider.get(Provider.LINEAR.value)
        if linear_int is not None and task.linear_issue_id is None:
            team_id = (linear_int.config or {}).get("default_team_id")
            if team_id:
                await self._sync_linear_issue(task, linear_int, str(team_id), actor_user_id)

        slack_int = by_provider.get(Provider.SLACK.value)
        if slack_int is not None:
            channel = (slack_int.config or {}).get("default_channel")
            if channel:
                await self._sync_slack_thread(task, slack_int, str(channel), actor_user_id)

    async def _sync_linear_issue(
        self,
        task: Task,
        integration: Integration,
        team_id: str,
        actor_user_id: str | None,
    ) -> None:
        connector = get_connector(
            Provider.LINEAR.value,
            ConnectorContext(
                org_id=self.org_id,
                provider=Provider.LINEAR.value,
                config=integration.config or {},
                secret_envelope=integration.secret_envelope,
            ),
        )
        try:
            label_ids: list[str] | None = None
            if task.assignee_type == AssigneeType.AGENT.value and task.agent_label_authorized:
                ai_label_name = str((integration.config or {}).get("ai_label") or "ai-agent").lower()
                labels_res = await connector.list_labels(team_id)
                if labels_res.ok and isinstance(labels_res.data, dict):
                    nodes = labels_res.data.get("nodes") or []
                    matched = [
                        lbl["id"]
                        for lbl in nodes
                        if isinstance(lbl, dict)
                        and str(lbl.get("name", "")).lower() == ai_label_name
                        and lbl.get("id")
                    ]
                    if matched:
                        label_ids = matched

            issue_res = await connector.create_issue(
                team_id=team_id,
                title=task.title,
                description=task.description or "",
                label_ids=label_ids,
            )
            if issue_res.ok and isinstance(issue_res.data, dict):
                if issue_res.data.get("id"):
                    task.linear_issue_id = str(issue_res.data["id"])
                task.metadata_ = {
                    **task.metadata_,
                    "linear_issue_url": issue_res.data.get("url"),
                    "linear_identifier": issue_res.data.get("identifier"),
                }
            else:
                logger.warning("Linear sync failed for task %s: %s", task.id, issue_res.error)
                await record_audit(
                    self.session,
                    org_id=self.org_id,
                    actor_user_id=actor_user_id,
                    actor_type=ActorType.SYSTEM.value,
                    action="task.linear_sync_failed",
                    resource_type="task",
                    resource_id=task.id,
                    detail=str(issue_res.error or "linear error")[:500],
                )
        except Exception as exc:  # noqa: BLE001 - best-effort sync never blocks task creation
            logger.warning("Linear sync exception for task %s: %s", task.id, exc)
            await record_audit(
                self.session,
                org_id=self.org_id,
                actor_user_id=actor_user_id,
                actor_type=ActorType.SYSTEM.value,
                action="task.linear_sync_failed",
                resource_type="task",
                resource_id=task.id,
                detail=str(exc)[:500],
            )
        finally:
            await connector.close()

    async def _sync_slack_thread(
        self,
        task: Task,
        integration: Integration,
        channel: str,
        actor_user_id: str | None,
    ) -> None:
        connector = get_connector(
            Provider.SLACK.value,
            ConnectorContext(
                org_id=self.org_id,
                provider=Provider.SLACK.value,
                config=integration.config or {},
                secret_envelope=integration.secret_envelope,
            ),
        )
        try:
            assignee_label = "Agente IA" if task.assignee_type == AssigneeType.AGENT.value else "Humano"
            linear_url = (task.metadata_ or {}).get("linear_issue_url")
            text = f"*Nueva tarea ({assignee_label}):* {task.title}"
            if linear_url:
                text += f"\nLinear: {linear_url}"
            slack_res = await connector.post_message(channel=channel, text=text)
            if slack_res.ok and isinstance(slack_res.data, dict):
                task.metadata_ = {
                    **task.metadata_,
                    "slack_channel_id": channel,
                    "slack_thread_ts": slack_res.data.get("ts"),
                }
            else:
                logger.warning("Slack sync failed for task %s: %s", task.id, slack_res.error)
                await record_audit(
                    self.session,
                    org_id=self.org_id,
                    actor_user_id=actor_user_id,
                    actor_type=ActorType.SYSTEM.value,
                    action="task.slack_sync_failed",
                    resource_type="task",
                    resource_id=task.id,
                    detail=str(slack_res.error or "slack error")[:500],
                )
        except Exception as exc:  # noqa: BLE001 - best-effort sync never blocks task creation
            logger.warning("Slack sync exception for task %s: %s", task.id, exc)
            await record_audit(
                self.session,
                org_id=self.org_id,
                actor_user_id=actor_user_id,
                actor_type=ActorType.SYSTEM.value,
                action="task.slack_sync_failed",
                resource_type="task",
                resource_id=task.id,
                detail=str(exc)[:500],
            )
        finally:
            await connector.close()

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
        await record_audit(
            self.session,
            org_id=self.org_id,
            action="task.agent_authorized" if authorized else "task.agent_revoked",
            resource_type="task",
            resource_id=task.id,
            data={"authorized": authorized},
        )
        await publish_event(
            self.org_id,
            "task.updated",
            {"task_id": str(task.id), "agent_label_authorized": task.agent_label_authorized},
        )
        return task


__all__ = ["AgentAuthorizationError", "TaskNotFound", "TaskOrchestrator"]
