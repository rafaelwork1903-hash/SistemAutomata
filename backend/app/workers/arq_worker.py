"""ARQ worker — async job execution for agent runs and maintenance.

Jobs (enqueued by the API or the approval service):
* ``agent_run_execute``  — plan + execute an agent run (RLS tenant session)
* ``agent_resume``       — continue a run paused on the HITL gate
* ``workflow_run_execute`` — execute a workflow run
* ``watchdog_sweep``     — periodic stale-run reaper (cron)
"""

import logging
from typing import Any, ClassVar

from arq import cron
from arq.connections import RedisSettings

from app.ai.agent_runtime import AgentRuntime, RuntimeDeps
from app.core.config import settings
from app.db.models import RunStatus, WorkflowRun
from app.db.session import tenant_session
from app.services.notification_router import NotificationRouter
from app.services.watchdog import Watchdog
from app.workflows.dag_engine import DAGEngine
from app.workflows.node_executors import NodeExecutorRegistry, WorkflowServices

logger = logging.getLogger(__name__)


async def _notifier_for(org_id: str, user_id: str | None):
    """Notifier adapter executed in its own tenant session per event."""

    async def notify(event: str, payload: dict[str, Any]) -> None:
        target_org = str(payload.get("org_id") or org_id)
        target_user = user_id or payload.get("user_id")
        if not target_user:
            logger.info("Skipping worker notification for %s (no target user_id)", event)
            return
        channels = (
            ["in_app", "push", "slack", "email"]
            if event == "approval_requested"
            else ["in_app"]
        )
        async with tenant_session(target_org) as session:
            router = NotificationRouter(session, target_org)
            await router.dispatch(
                user_id=target_user,
                title=f"Evento de agente: {event}",
                body=str(payload.get("summary") or payload.get("approval_title") or ""),
                category="agent",
                data={"event": event, **payload},
                channels=channels,
            )

    return notify


async def agent_run_execute(ctx: dict[str, Any], *, org_id: str, run_id: str) -> dict[str, Any]:
    """Execute an agent run to completion (or HITL pause)."""
    notifier = await _notifier_for(org_id, ctx.get("user_id"))
    deps = RuntimeDeps(notifier=notifier)
    async with tenant_session(org_id) as session:
        runtime = AgentRuntime(session, deps)
        run = await runtime.execute_run(run_id)
        return {"run_id": str(run.id), "status": run.status}


async def agent_resume(
    ctx: dict[str, Any],
    *,
    org_id: str,
    run_id: str,
    approved: bool,
    note: str | None = None,
) -> dict[str, Any]:
    """Resume a run paused on the Human-in-the-Loop gate."""
    notifier = await _notifier_for(org_id, ctx.get("user_id"))
    deps = RuntimeDeps(notifier=notifier)
    async with tenant_session(org_id) as session:
        runtime = AgentRuntime(session, deps)
        run = await runtime.resume_run(run_id, approved=approved, decision_note=note)
        return {"run_id": str(run.id), "status": run.status}


async def workflow_run_execute(
    ctx: dict[str, Any],
    *,
    org_id: str,
    run_id: str,
) -> dict[str, Any]:
    """Execute a previously created (pending) workflow run."""
    from datetime import UTC, datetime
    from uuid import UUID

    from app.db.models import Workflow

    async with tenant_session(org_id) as session:
        run = await session.get(WorkflowRun, UUID(run_id))
        if run is None:
            return {"run_id": run_id, "status": "missing"}

        workflow = await session.get(Workflow, run.workflow_id)
        if workflow is None:
            run.status = RunStatus.FAILED.value
            run.error = "workflow deleted"
            return {"run_id": run_id, "status": run.status}

        run.status = RunStatus.RUNNING.value
        services = WorkflowServices(org_id=org_id, extra={"session": session})
        engine = DAGEngine(NodeExecutorRegistry(services))
        summary = await engine.execute(workflow.definition, run.input or {})
        run.status = summary["status"]
        run.output = {"steps": summary["steps"]}
        run.finished_at = datetime.now(UTC)
        return {"run_id": run_id, "status": run.status}


async def watchdog_sweep(ctx: dict[str, Any]) -> dict[str, Any]:
    """Periodic stale-run reaper across all organizations."""
    return await Watchdog.sweep()


async def startup(ctx: dict[str, Any]) -> None:
    logger.info("ARQ worker starting (redis=%s)", settings.redis_url)


async def shutdown(ctx: dict[str, Any]) -> None:
    logger.info("ARQ worker stopped")


class WorkerSettings:
    """ARQ configuration (referenced by docker-compose command)."""

    functions: ClassVar[list] = [agent_run_execute, agent_resume, workflow_run_execute, watchdog_sweep]
    cron_jobs: ClassVar[list] = [
        cron(watchdog_sweep, minute={0, 10, 20, 30, 40, 50}, run_at_startup=False),
    ]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    on_startup = startup
    on_shutdown = shutdown
    max_jobs = 10
    job_timeout = 600
    max_tries = 3


async def enqueue_job(name: str, **kwargs: Any) -> str | None:
    """Helper for API-side enqueues; returns the job id (or None if Redis is down)."""
    try:
        from arq import create_pool

        pool = await create_pool(RedisSettings.from_dsn(settings.redis_url))
        try:
            job = await pool.enqueue_job(name, **kwargs)
            return job.job_id if job else None
        finally:
            await pool.aclose()
    except Exception:
        logger.warning("enqueue_job(%s) failed", name, exc_info=True)
        return None


__all__ = [
    "WorkerSettings",
    "agent_resume",
    "agent_run_execute",
    "enqueue_job",
    "watchdog_sweep",
    "workflow_run_execute",
]
