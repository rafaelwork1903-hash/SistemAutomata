"""Approval service — Human-in-the-Loop gate for agents and workflows."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.events import publish_event
from app.db.models import ActorType, AgentRun, AgentRunStatus, Approval, ApprovalStatus
from app.services.audit_service import record_audit

logger = logging.getLogger(__name__)

EnqueueFn = Callable[..., Awaitable[Any]]


class ApprovalNotFound(LookupError):
    pass


class ApprovalAlreadyDecided(ValueError):
    pass


class ApprovalService:
    def __init__(
        self,
        session: AsyncSession,
        org_id: str | uuid.UUID,
        *,
        enqueue: EnqueueFn | None = None,
    ):
        self.session = session
        self.org_id = str(org_id)
        # async enqueuer (ARQ) used to resume paused agent runs after a decision
        self.enqueue = enqueue

    async def get(self, approval_id: str | uuid.UUID) -> Approval:
        approval = await self.session.get(Approval, uuid.UUID(str(approval_id)))
        if approval is None or str(approval.org_id) != self.org_id:
            raise ApprovalNotFound(f"Approval {approval_id} not found")
        return approval

    async def list(
        self,
        *,
        status: str | None = None,
        task_id: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[Approval], int]:
        conditions = [Approval.org_id == uuid.UUID(self.org_id)]
        if status:
            conditions.append(Approval.status == status)
        if task_id:
            conditions.append(Approval.task_id == uuid.UUID(task_id))
        total = (
            await self.session.execute(
                select(func.count()).select_from(Approval).where(*conditions)
            )
        ).scalar_one()
        rows = await self.session.execute(
            select(Approval)
            .where(*conditions)
            .order_by(Approval.requested_at.desc().nullslast(), Approval.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(rows.scalars()), int(total)

    async def create(self, data: dict[str, Any], *, requested_by: str | None = None) -> Approval:
        approval = Approval(
            org_id=self.org_id,
            requested_by=requested_by,
            requested_at=datetime.now(UTC),
            **data,
        )
        self.session.add(approval)
        await self.session.flush()
        return approval

    async def decide(
        self,
        approval_id: str | uuid.UUID,
        *,
        decided_by: str | uuid.UUID | None = None,
        approve: bool,
        note: str | None = None,
    ) -> Approval:
        """Record the decision; paused agent runs are resumed via the worker."""
        approval = await self.get(approval_id)
        if approval.status != ApprovalStatus.PENDING.value:
            raise ApprovalAlreadyDecided(f"Approval {approval_id} is already {approval.status}")

        approval.status = ApprovalStatus.APPROVED.value if approve else ApprovalStatus.REJECTED.value
        approval.decided_by = uuid.UUID(str(decided_by)) if decided_by else None
        approval.decision_note = note
        approval.decided_at = datetime.now(UTC)
        await self.session.flush()

        await record_audit(
            self.session,
            org_id=self.org_id,
            actor_user_id=decided_by,
            actor_type=ActorType.USER.value if decided_by else ActorType.SYSTEM.value,
            action="approval.approved" if approve else "approval.rejected",
            resource_type="approval",
            resource_id=approval.id,
            data={
                "agent_run_id": str(approval.agent_run_id) if approval.agent_run_id else None,
                "note": note or "",
            },
        )
        await publish_event(
            self.org_id,
            "approval.decided",
            {
                "approval_id": str(approval.id),
                "status": approval.status,
                "agent_run_id": str(approval.agent_run_id) if approval.agent_run_id else None,
            },
        )

        if approval.agent_run_id is not None:
            run = await self.session.get(AgentRun, approval.agent_run_id)
            if run is not None and run.status == AgentRunStatus.WAITING_APPROVAL.value:
                if self.enqueue is None:
                    logger.warning(
                        "Approval %s decided but no enqueuer wired; run %s stays paused",
                        approval.id,
                        run.id,
                    )
                else:
                    await self.enqueue(
                        "agent_resume",
                        org_id=str(run.org_id),
                        run_id=str(run.id),
                        approved=approve,
                        note=note,
                        user_id=str(decided_by) if decided_by else None,
                    )
        return approval

    async def expire_pending(self, *, now: datetime | None = None) -> int:
        """Expire approvals past their ``expires_at`` (watchdog helper)."""
        now = now or datetime.now(UTC)
        result = await self.session.execute(
            select(Approval).where(
                Approval.org_id == uuid.UUID(self.org_id),
                Approval.status == ApprovalStatus.PENDING.value,
                Approval.expires_at.is_not(None),
                Approval.expires_at < now,
            )
        )
        approvals = list(result.scalars())
        for approval in approvals:
            approval.status = ApprovalStatus.EXPIRED.value
            approval.decided_at = now
            if approval.agent_run_id is not None:
                run = await self.session.get(AgentRun, approval.agent_run_id)
                if run is not None and run.status == AgentRunStatus.WAITING_APPROVAL.value:
                    run.status = AgentRunStatus.FAILED.value
                    run.error = "approval_expired"
                    run.finished_at = now
        await self.session.flush()
        return len(approvals)


__all__ = [
    "ApprovalAlreadyDecided",
    "ApprovalNotFound",
    "ApprovalService",
    "EnqueueFn",
]
