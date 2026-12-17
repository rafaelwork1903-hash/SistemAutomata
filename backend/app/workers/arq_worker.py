"""ARQ worker — async job execution for agent runs and maintenance.

Jobs (enqueued by the API or the approval service):
* ``agent_run_execute``  — plan + execute an agent run (RLS tenant session)
* ``agent_resume``       — continue a run paused on the HITL gate
* ``workflow_run_execute`` — execute a workflow run
* ``watchdog_sweep``     — periodic stale-run reaper (cron)
* ``webhook_dlq_sweep``  — retry due webhook deliveries (cron)
* ``digest_sweep``       — send due organization digests (cron)
"""

import logging
import uuid
from datetime import UTC, datetime
from typing import Any, ClassVar

from arq import cron
from arq.connections import RedisSettings
from sqlalchemy import select

from app.ai.agent_runtime import AgentRuntime, RuntimeDeps
from app.ai.tool_executor import OrgToolExecutor
from app.api.v1.dlq import default_processor_factory
from app.api.v1.events import publish_event
from app.core.config import settings
from app.core.observability import metrics_registry
from app.db.models import (
    Membership,
    Organization,
    RunStatus,
    Workflow,
    WorkflowRun,
    WorkflowRunStep,
)
from app.db.session import SessionLocal, tenant_session
from app.services.audit_query_service import AuditQueryService, resolve_org_retention_days
from app.services.digest_service import DigestService
from app.services.notification_router import NotificationRouter
from app.services.quota_service import extract_run_tokens
from app.services.sentinel_service import SentinelService
from app.services.watchdog import Watchdog
from app.services.webhook_dlq import WebhookDLQService
from app.workflows.dag_engine import DAGEngine
from app.workflows.node_executors import NodeExecutorRegistry, build_workflow_services

logger = logging.getLogger(__name__)


async def _notifier_for(org_id: str, user_id: str | None = None):
    """Notifier adapter executed in its own tenant session per event."""

    async def notify(event: str, payload: dict[str, Any]) -> None:
        target_org = str(payload.get("org_id") or org_id)
        target_user = user_id or payload.get("user_id")
        channels = (
            ["in_app", "push", "slack", "email"]
            if event == "approval_requested"
            else ["in_app"]
        )
        async with tenant_session(target_org) as session:
            recipients: list[str] = [str(target_user)] if target_user else []
            if not recipients:
                result = await session.execute(
                    select(Membership.user_id)
                    .where(
                        Membership.org_id == uuid.UUID(target_org),
                        Membership.role.in_(["OWNER", "ADMIN"]),
                    )
                    .order_by(Membership.created_at.asc())
                )
                recipients = [str(row) for row in result.scalars()]
            if not recipients:
                logger.info("Skipping worker notification for %s (no target users)", event)
                return
            router = NotificationRouter(session, target_org)
            for recipient in recipients:
                await router.dispatch(
                    user_id=recipient,
                    title=f"Evento de agente: {event}",
                    body=str(payload.get("summary") or payload.get("approval_title") or ""),
                    category="approval" if event == "approval_requested" else "agent",
                    data={"event": event, **payload},
                    channels=channels,
                )

    return notify


async def agent_run_execute(
    ctx: dict[str, Any],
    *,
    org_id: str,
    run_id: str,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Execute an agent run to completion (or HITL pause)."""
    target_user = user_id or ctx.get("user_id")
    notifier = await _notifier_for(org_id, target_user)
    async with tenant_session(org_id) as session:
        executor = OrgToolExecutor(session, org_id, actor_user_id=target_user)
        mcp_tools = {spec.name: spec for spec in await executor.discover_mcp_tools()}
        deps = RuntimeDeps(
            tool_executor=executor,
            notifier=notifier,
            extra_tools=mcp_tools,
            requested_by=target_user,
        )
        runtime = AgentRuntime(session, deps)
        run = await runtime.execute_run(run_id)
        metrics_registry.record_agent_run(run.status)
        metrics_registry.record_llm_tokens(extract_run_tokens(run.token_usage))
        return {"run_id": str(run.id), "status": run.status}


async def agent_resume(
    ctx: dict[str, Any],
    *,
    org_id: str,
    run_id: str,
    approved: bool,
    note: str | None = None,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Resume a run paused on the Human-in-the-Loop gate."""
    target_user = user_id or ctx.get("user_id")
    notifier = await _notifier_for(org_id, target_user)
    async with tenant_session(org_id) as session:
        executor = OrgToolExecutor(session, org_id, actor_user_id=target_user)
        mcp_tools = {spec.name: spec for spec in await executor.discover_mcp_tools()}
        deps = RuntimeDeps(
            tool_executor=executor,
            notifier=notifier,
            extra_tools=mcp_tools,
            requested_by=target_user,
        )
        runtime = AgentRuntime(session, deps)
        run = await runtime.resume_run(run_id, approved=approved, decision_note=note)
        metrics_registry.record_agent_run(run.status)
        metrics_registry.record_llm_tokens(extract_run_tokens(run.token_usage))
        return {"run_id": str(run.id), "status": run.status}


async def workflow_run_execute(
    ctx: dict[str, Any],
    *,
    org_id: str,
    run_id: str,
    user_id: str | None = None,
) -> dict[str, Any]:
    """Execute a previously created (pending) workflow run."""
    target_user = user_id or ctx.get("user_id")
    async with tenant_session(org_id) as session:
        run = await session.get(WorkflowRun, uuid.UUID(run_id))
        if run is None:
            return {"run_id": run_id, "status": "missing"}

        workflow = await session.get(Workflow, run.workflow_id)
        if workflow is None:
            run.status = RunStatus.FAILED.value
            run.error = "workflow deleted"
            run.finished_at = datetime.now(UTC)
            return {"run_id": run_id, "status": run.status}

        run.status = RunStatus.RUNNING.value
        run.started_at = run.started_at or datetime.now(UTC)
        services = build_workflow_services(
            session, org_id, user_id=target_user, enqueue=enqueue_job
        )
        engine = DAGEngine(NodeExecutorRegistry(services))
        summary = await engine.execute(workflow.definition, run.input or {})
        run.status = summary["status"]
        run.output = {"steps": summary["steps"]}
        run.finished_at = datetime.now(UTC)
        for index, step in enumerate(summary["steps"]):
            session.add(
                WorkflowRunStep(
                    org_id=run.org_id,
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
        await session.flush()
        await publish_event(
            org_id,
            "workflow.run_finished",
            {"workflow_id": str(workflow.id), "run_id": run_id, "status": run.status},
        )
        return {"run_id": run_id, "status": run.status}


async def watchdog_sweep(ctx: dict[str, Any]) -> dict[str, Any]:
    """Periodic stale-run reaper across all organizations."""
    return await Watchdog.sweep()


async def webhook_dlq_sweep(ctx: dict[str, Any]) -> dict[str, Any]:
    """Retry due webhook deliveries across every active organization."""
    return await WebhookDLQService.process_due_retries(default_processor_factory)


async def digest_sweep(ctx: dict[str, Any]) -> dict[str, int]:
    """Send organization digests whose daily/weekly schedule is due."""
    return await DigestService.run_scheduled_sweep()


async def audit_retention_sweep(ctx: dict[str, Any]) -> dict[str, int]:
    """Daily cron: purge expired audit logs per organization retention policy."""
    async with SessionLocal() as session:
        result = await session.execute(
            select(Organization.id).where(Organization.is_active.is_(True))
        )
        org_ids = [row for row in result.scalars()]

    orgs_checked = len(org_ids)
    orgs_swept = 0
    purged_logs = 0

    for org_id in org_ids:
        try:
            async with tenant_session(str(org_id)) as session:
                org = await session.get(Organization, org_id)
                retention_days = resolve_org_retention_days(
                    org.settings if org else None,
                    default_days=settings.default_audit_retention_days,
                )
                if retention_days <= 0:
                    continue
                deleted = await AuditQueryService(session, org_id).purge_expired_logs(
                    retention_days
                )
                orgs_swept += 1
                purged_logs += deleted
        except Exception:  # noqa: BLE001 - isolate per-tenant retention failure
            logger.warning("audit_retention_sweep failed for org=%s", org_id, exc_info=True)

    return {
        "orgs_checked": orgs_checked,
        "orgs_swept": orgs_swept,
        "purged_logs": purged_logs,
    }


async def sentinel_sweep(ctx: dict[str, Any]) -> dict[str, int]:
    """Periodic cron: run proactive Sentinel analysis for enabled organizations."""
    return await SentinelService.run_scheduled_sweep()


async def startup(ctx: dict[str, Any]) -> None:
    logger.info("ARQ worker starting (redis=%s)", settings.redis_url)


async def shutdown(ctx: dict[str, Any]) -> None:
    logger.info("ARQ worker stopped")


class WorkerSettings:
    """ARQ configuration (referenced by docker-compose command)."""

    functions: ClassVar[list] = [
        agent_run_execute,
        agent_resume,
        workflow_run_execute,
        watchdog_sweep,
        webhook_dlq_sweep,
        digest_sweep,
        audit_retention_sweep,
        sentinel_sweep,
    ]
    cron_jobs: ClassVar[list] = [
        cron(watchdog_sweep, minute={0, 10, 20, 30, 40, 50}, run_at_startup=False),
        cron(
            webhook_dlq_sweep,
            minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55},
            run_at_startup=False,
        ),
        cron(digest_sweep, minute={0}, run_at_startup=False),
        cron(audit_retention_sweep, hour={3}, minute={15}, run_at_startup=False),
        cron(sentinel_sweep, minute={0, 15, 30, 45}, run_at_startup=False),
    ]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)
    timezone = UTC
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
    "audit_retention_sweep",
    "digest_sweep",
    "enqueue_job",
    "sentinel_sweep",
    "watchdog_sweep",
    "webhook_dlq_sweep",
    "workflow_run_execute",
]
