"""Watchdog — reaps stale agent/workflow runs and expired approvals.

Runs inside the ARQ worker periodically. Because application rows are RLS
protected, the sweep iterates organizations (the ``organizations`` table is
not tenant-scoped) and opens one tenant session per org.
"""

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select

from app.core.config import settings
from app.db.models import (
    AgentRun,
    AgentRunStatus,
    Approval,
    ApprovalStatus,
    Organization,
    RunStatus,
    WorkflowRun,
)
from app.db.session import SessionLocal, tenant_session

logger = logging.getLogger(__name__)

STALE_STATUSES_AGENT = (AgentRunStatus.QUEUED, AgentRunStatus.PLANNING, AgentRunStatus.EXECUTING)
STALE_STATUSES_WORKFLOW = (RunStatus.PENDING, RunStatus.RUNNING)


class Watchdog:
    @staticmethod
    async def sweep(stale_minutes: int | None = None) -> dict[str, Any]:
        """Sweep every organization; returns aggregate counters."""
        stale_minutes = stale_minutes or settings.watchdog_stale_minutes
        cutoff = datetime.now(UTC) - timedelta(minutes=stale_minutes)

        async with SessionLocal() as session:
            result = await session.execute(select(Organization.id).where(Organization.is_active.is_(True)))
            org_ids = [str(row) for row in result.scalars()]

        totals: dict[str, Any] = {
            "organizations": len(org_ids),
            "agent_runs_failed": 0,
            "workflow_runs_failed": 0,
            "approvals_expired": 0,
        }
        for org_id in org_ids:
            try:
                counts = await Watchdog.sweep_org(org_id, cutoff)
            except Exception:
                logger.exception("Watchdog sweep failed for org %s", org_id)
                continue
            for key in totals:
                if key in counts:
                    totals[key] += counts[key]
        return {**totals, "stale_minutes": stale_minutes}

    @staticmethod
    async def sweep_org(org_id: str, cutoff: datetime | None = None) -> dict[str, int]:
        cutoff = cutoff or datetime.now(UTC) - timedelta(minutes=settings.watchdog_stale_minutes)
        counters = {"agent_runs_failed": 0, "workflow_runs_failed": 0, "approvals_expired": 0}
        async with tenant_session(org_id) as session:
            result = await session.execute(
                select(AgentRun).where(
                    AgentRun.status.in_([status.value for status in STALE_STATUSES_AGENT]),
                    AgentRun.started_at.is_not(None),
                    AgentRun.started_at < cutoff,
                )
            )
            for run in result.scalars():
                run.status = AgentRunStatus.FAILED.value
                run.error = f"stale: no progress for {settings.watchdog_stale_minutes}m"
                run.finished_at = datetime.now(UTC)
                counters["agent_runs_failed"] += 1

            result = await session.execute(
                select(WorkflowRun).where(
                    WorkflowRun.status.in_([status.value for status in STALE_STATUSES_WORKFLOW]),
                    WorkflowRun.started_at.is_not(None),
                    WorkflowRun.started_at < cutoff,
                )
            )
            for run in result.scalars():
                run.status = RunStatus.FAILED.value
                run.error = f"stale: no progress for {settings.watchdog_stale_minutes}m"
                run.finished_at = datetime.now(UTC)
                counters["workflow_runs_failed"] += 1

            approval_service_module = Approval
            result = await session.execute(
                select(approval_service_module).where(
                    approval_service_module.status == ApprovalStatus.PENDING.value,
                    approval_service_module.expires_at.is_not(None),
                    approval_service_module.expires_at < datetime.now(UTC),
                )
            )
            for approval in result.scalars():
                approval.status = ApprovalStatus.EXPIRED.value
                approval.decided_at = datetime.now(UTC)
                counters["approvals_expired"] += 1

        logger.info("Watchdog org %s: %s", org_id, counters)
        return counters

    @staticmethod
    async def sweep_org_by_id(org_id: str | uuid.UUID) -> dict[str, int]:
        return await Watchdog.sweep_org(str(org_id))


__all__ = ["Watchdog"]
