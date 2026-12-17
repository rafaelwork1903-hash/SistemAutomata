"""Proactive Sentinel service — tenant-scoped anomaly detection and safe escalation.

Monitors per-organization operational health inside a single RLS-bound session:
* Dead-letter webhook deliveries (``WebhookDeliveryStatus.DEAD_LETTER``)
* Failed agent and workflow runs inside the lookback window
* Blocked or overdue tasks (``status == "blocked"`` or ``due_at < now``)
* Optional GitHub Actions CI workflow failures when a connected ``github``
  integration exists (credentials are read safely without logging tokens)

Safety contracts:
* **Linear gate (non-negotiable):** ``auto_launch_agent`` only launches runs on
  tasks where ``assignee_type == "agent"`` AND ``agent_label_authorized is True``
  and no active run already exists. Human tasks are never touched.
* **Alert deduplication:** Repeated detections within ``cooldown_minutes`` do not
  spam admins; cooldown state persists in ``Organization.settings["sentinel"]``
  via top-level dictionary reassignment (``INC-011``).
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors import ConnectorContext, get_connector
from app.core.config import settings
from app.db.models import (
    ActorType,
    AgentRun,
    AgentRunStatus,
    AssigneeType,
    Integration,
    IntegrationStatus,
    Membership,
    Organization,
    Provider,
    RunStatus,
    Task,
    TaskStatus,
    WebhookDelivery,
    WebhookDeliveryStatus,
    WorkflowRun,
)
from app.db.session import SessionLocal, tenant_session
from app.services.audit_service import record_audit
from app.services.notification_router import NotificationRouter
from app.services.quota_service import QuotaExceededError, QuotaService
from app.services.task_orchestrator import TaskOrchestrator

logger = logging.getLogger(__name__)

MIN_COOLDOWN_MINUTES = 15
MAX_COOLDOWN_MINUTES = 1440
DEFAULT_COOLDOWN_MINUTES = 60

ACTIVE_AGENT_RUN_STATUSES: tuple[str, ...] = (
    AgentRunStatus.QUEUED.value,
    AgentRunStatus.PLANNING.value,
    AgentRunStatus.EXECUTING.value,
    AgentRunStatus.WAITING_APPROVAL.value,
)

DEFAULT_SENTINEL_CONFIG: dict[str, Any] = {
    "enabled": False,
    "monitor_dlq": True,
    "monitor_blocked_tasks": True,
    "monitor_failed_runs": True,
    "monitor_github_ci": False,
    "auto_launch_agent": False,
    "cooldown_minutes": DEFAULT_COOLDOWN_MINUTES,
    "last_run_at": None,
    "last_alert_at": None,
}


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _parse_timestamp(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return _as_utc(parsed)


def _coerce_cooldown(value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return DEFAULT_COOLDOWN_MINUTES
    if value < MIN_COOLDOWN_MINUTES:
        return MIN_COOLDOWN_MINUTES
    if value > MAX_COOLDOWN_MINUTES:
        return MAX_COOLDOWN_MINUTES
    return value


def normalize_sentinel_config(org_settings: dict[str, Any] | None) -> dict[str, Any]:
    """Return a clean, bounded Sentinel configuration dictionary."""
    base = dict(DEFAULT_SENTINEL_CONFIG)
    if not isinstance(org_settings, dict):
        return base
    raw = org_settings.get("sentinel")
    if not isinstance(raw, dict):
        return base

    for bool_key in (
        "enabled",
        "monitor_dlq",
        "monitor_blocked_tasks",
        "monitor_failed_runs",
        "monitor_github_ci",
        "auto_launch_agent",
    ):
        if isinstance(raw.get(bool_key), bool):
            base[bool_key] = raw[bool_key]

    base["cooldown_minutes"] = _coerce_cooldown(raw.get("cooldown_minutes"))
    last_run = raw.get("last_run_at")
    last_alert = raw.get("last_alert_at")
    base["last_run_at"] = str(last_run) if last_run else None
    base["last_alert_at"] = str(last_alert) if last_alert else None
    return base


def _parse_github_repos(config: dict[str, Any] | None) -> list[tuple[str, str]]:
    """Extract unique ``(owner, repo)`` tuples from a GitHub integration config."""
    if not isinstance(config, dict):
        return []
    candidates: list[str] = []
    for key in ("default_repo", "repo", "repository"):
        val = config.get(key)
        if isinstance(val, str) and "/" in val:
            candidates.append(val.strip())
    owner = config.get("owner")
    repo_name = config.get("repo_name")
    if (
        isinstance(owner, str)
        and isinstance(repo_name, str)
        and owner.strip()
        and repo_name.strip()
    ):
        candidates.append(f"{owner.strip()}/{repo_name.strip()}")
    raw_repos = config.get("repos")
    if isinstance(raw_repos, list):
        for item in raw_repos:
            if isinstance(item, str) and "/" in item:
                candidates.append(item.strip())

    parsed: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for slug in candidates:
        parts = [part.strip() for part in slug.split("/") if part.strip()]
        if len(parts) == 2:
            pair = (parts[0], parts[1])
            if pair not in seen:
                seen.add(pair)
                parsed.append(pair)
    return parsed


def _build_alert_summary(
    *,
    org_name: str,
    dlq_count: int,
    failed_agent_count: int,
    failed_workflow_count: int,
    blocked_count: int,
    overdue_count: int,
    github_ci_count: int,
    launched_count: int,
) -> str:
    parts: list[str] = []
    if dlq_count:
        parts.append(f"{dlq_count} webhook(s) en dead-letter")
    if failed_agent_count or failed_workflow_count:
        parts.append(
            f"{failed_agent_count} corrida(s) de agente y "
            f"{failed_workflow_count} flujo(s) fallidos"
        )
    if blocked_count or overdue_count:
        parts.append(f"{blocked_count} tarea(s) bloqueadas y {overdue_count} vencida(s)")
    if github_ci_count:
        parts.append(f"{github_ci_count} fallo(s) recientes de CI en GitHub")
    if launched_count:
        parts.append(f"{launched_count} agente(s) lanzados automáticamente")
    detail = "; ".join(parts) if parts else "sin anomalías"
    return f"Centinela [{org_name}]: {detail}."


class SentinelService:
    """Tenant-scoped proactive anomaly detector and safe agent trigger."""

    def __init__(self, session: AsyncSession, org_id: str | uuid.UUID) -> None:
        self.session = session
        self.org_id = uuid.UUID(str(org_id))

    async def get_config(self) -> dict[str, Any]:
        org = await self.session.get(Organization, self.org_id)
        if org is None:
            raise LookupError(f"Organization {self.org_id} not found")
        return normalize_sentinel_config(org.settings)

    async def update_config(
        self,
        updates: dict[str, Any],
        *,
        actor_user_id: str | uuid.UUID | None = None,
    ) -> dict[str, Any]:
        org = await self.session.get(Organization, self.org_id)
        if org is None:
            raise LookupError(f"Organization {self.org_id} not found")

        base_settings = dict(org.settings) if isinstance(org.settings, dict) else {}
        prev_sentinel = (
            dict(base_settings.get("sentinel"))
            if isinstance(base_settings.get("sentinel"), dict)
            else {}
        )
        current = normalize_sentinel_config(base_settings)

        for key in (
            "enabled",
            "monitor_dlq",
            "monitor_blocked_tasks",
            "monitor_failed_runs",
            "monitor_github_ci",
            "auto_launch_agent",
            "cooldown_minutes",
        ):
            if key in updates and updates[key] is not None:
                current[key] = updates[key]

        new_sentinel = {
            **prev_sentinel,
            **current,
            "cooldown_minutes": _coerce_cooldown(current["cooldown_minutes"]),
        }
        # INC-011: assign a fresh top-level dict so SQLAlchemy JSONB marks settings dirty.
        org.settings = {**base_settings, "sentinel": new_sentinel}
        await self.session.flush()

        await record_audit(
            self.session,
            org_id=self.org_id,
            actor_user_id=actor_user_id,
            actor_type=ActorType.USER.value if actor_user_id else ActorType.SYSTEM.value,
            action="sentinel.config_updated",
            resource_type="organization",
            resource_id=org.id,
            data={
                "enabled": new_sentinel["enabled"],
                "monitor_dlq": new_sentinel["monitor_dlq"],
                "monitor_blocked_tasks": new_sentinel["monitor_blocked_tasks"],
                "monitor_failed_runs": new_sentinel["monitor_failed_runs"],
                "monitor_github_ci": new_sentinel["monitor_github_ci"],
                "auto_launch_agent": new_sentinel["auto_launch_agent"],
                "cooldown_minutes": new_sentinel["cooldown_minutes"],
            },
        )
        await self.session.flush()
        return normalize_sentinel_config(org.settings)

    async def run_analysis(
        self,
        *,
        now: datetime | None = None,
        actor_user_id: str | uuid.UUID | None = None,
        force_run: bool = False,
        github_connector_factory: Callable[[ConnectorContext], Any] | None = None,
    ) -> dict[str, Any]:
        """Scan tenant health, deduplicate alerts, and optionally launch authorized agents."""
        org = await self.session.get(Organization, self.org_id)
        if org is None:
            raise LookupError(f"Organization {self.org_id} not found")

        current_now = _as_utc(now or datetime.now(UTC))
        config = normalize_sentinel_config(org.settings)
        cooldown_minutes = int(config["cooldown_minutes"])
        lookback_cutoff = current_now - timedelta(minutes=max(cooldown_minutes, 60))

        findings: list[dict[str, Any]] = []
        dlq_dead_letters = 0
        failed_agent_runs = 0
        failed_workflow_runs = 0
        blocked_tasks = 0
        overdue_tasks = 0
        github_ci_failures = 0
        candidate_tasks: list[Task] = []

        if config["monitor_dlq"]:
            dlq_rows = (
                await self.session.execute(
                    select(WebhookDelivery)
                    .where(
                        WebhookDelivery.org_id == self.org_id,
                        WebhookDelivery.status == WebhookDeliveryStatus.DEAD_LETTER.value,
                    )
                    .order_by(WebhookDelivery.updated_at.desc())
                    .limit(20)
                )
            ).scalars().all()
            dlq_dead_letters = len(dlq_rows)
            for item in dlq_rows:
                findings.append(
                    {
                        "category": "dlq",
                        "resource_id": str(item.id),
                        "title": f"Webhook {item.provider}/{item.event_type} en dead-letter",
                        "detail": (item.last_error or "")[:240] or None,
                    }
                )

        if config["monitor_failed_runs"]:
            failed_agents = (
                await self.session.execute(
                    select(AgentRun)
                    .where(
                        AgentRun.org_id == self.org_id,
                        AgentRun.status == AgentRunStatus.FAILED.value,
                        func.coalesce(AgentRun.finished_at, AgentRun.updated_at) >= lookback_cutoff,
                    )
                    .order_by(AgentRun.updated_at.desc())
                    .limit(20)
                )
            ).scalars().all()
            failed_agent_runs = len(failed_agents)
            for run in failed_agents:
                findings.append(
                    {
                        "category": "failed_run",
                        "resource_id": str(run.id),
                        "title": f"Corrida de agente fallida ({run.provider}/{run.model})",
                        "detail": (run.error or "")[:240] or None,
                    }
                )

            failed_wfs = (
                await self.session.execute(
                    select(WorkflowRun)
                    .where(
                        WorkflowRun.org_id == self.org_id,
                        WorkflowRun.status == RunStatus.FAILED.value,
                        func.coalesce(WorkflowRun.finished_at, WorkflowRun.updated_at)
                        >= lookback_cutoff,
                    )
                    .order_by(WorkflowRun.updated_at.desc())
                    .limit(20)
                )
            ).scalars().all()
            failed_workflow_runs = len(failed_wfs)
            for wf_run in failed_wfs:
                findings.append(
                    {
                        "category": "failed_run",
                        "resource_id": str(wf_run.id),
                        "title": "Ejecución de workflow fallida",
                        "detail": (wf_run.error or "")[:240] or None,
                    }
                )

        if config["monitor_blocked_tasks"]:
            open_terminal_excluded = (TaskStatus.DONE.value, TaskStatus.CANCELLED.value)
            flagged_tasks = (
                await self.session.execute(
                    select(Task)
                    .where(
                        Task.org_id == self.org_id,
                        Task.status.notin_(open_terminal_excluded),
                        or_(
                            Task.status == TaskStatus.BLOCKED.value,
                            Task.due_at < current_now,
                        ),
                    )
                    .order_by(Task.updated_at.desc())
                    .limit(25)
                )
            ).scalars().all()
            candidate_tasks = list(flagged_tasks)
            for task in flagged_tasks:
                is_blocked = task.status == TaskStatus.BLOCKED.value
                is_overdue = task.due_at is not None and _as_utc(task.due_at) < current_now
                if is_blocked:
                    blocked_tasks += 1
                elif is_overdue:
                    overdue_tasks += 1
                findings.append(
                    {
                        "category": "blocked_task",
                        "resource_id": str(task.id),
                        "title": f"Tarea {'bloqueada' if is_blocked else 'vencida'}: {task.title}",
                        "detail": (
                            f"status={task.status}, assignee_type={task.assignee_type}, "
                            f"authorized={task.agent_label_authorized}"
                        ),
                    }
                )

        if config["monitor_github_ci"]:
            ci_findings = await self._check_github_ci(
                lookback_cutoff=lookback_cutoff,
                github_connector_factory=github_connector_factory,
            )
            github_ci_failures = len(ci_findings)
            findings.extend(ci_findings)

        launched_task_ids: list[str] = []
        if config["auto_launch_agent"] and (config["enabled"] or force_run):
            launched_task_ids = await self._auto_launch_authorized_tasks(
                candidate_tasks=candidate_tasks,
                actor_user_id=actor_user_id,
                current_now=current_now,
                monitor_blocked_tasks=bool(config["monitor_blocked_tasks"]),
            )

        total_findings = len(findings)
        alert_triggered = False
        deduplicated_cooldown = False
        recipients_count = 0

        base_settings = dict(org.settings) if isinstance(org.settings, dict) else {}
        prev_sentinel = (
            dict(base_settings.get("sentinel"))
            if isinstance(base_settings.get("sentinel"), dict)
            else {}
        )
        last_alert_at = _parse_timestamp(prev_sentinel.get("last_alert_at"))

        if total_findings > 0:
            if (
                last_alert_at is not None
                and current_now - last_alert_at < timedelta(minutes=cooldown_minutes)
            ):
                deduplicated_cooldown = True
            else:
                alert_triggered = True
                recipients_count = await self._dispatch_alert(
                    org=org,
                    now=current_now,
                    findings=findings,
                    summary_text=_build_alert_summary(
                        org_name=org.name,
                        dlq_count=dlq_dead_letters,
                        failed_agent_count=failed_agent_runs,
                        failed_workflow_count=failed_workflow_runs,
                        blocked_count=blocked_tasks,
                        overdue_count=overdue_tasks,
                        github_ci_count=github_ci_failures,
                        launched_count=len(launched_task_ids),
                    ),
                    counts={
                        "dlq_dead_letters": dlq_dead_letters,
                        "failed_agent_runs": failed_agent_runs,
                        "failed_workflow_runs": failed_workflow_runs,
                        "blocked_tasks": blocked_tasks,
                        "overdue_tasks": overdue_tasks,
                        "github_ci_failures": github_ci_failures,
                        "agents_launched": len(launched_task_ids),
                    },
                    actor_user_id=actor_user_id,
                )

        fingerprint_source = "|".join(
            sorted(f"{item['category']}:{item['resource_id']}" for item in findings)
        )
        fingerprint = (
            hashlib.sha256(fingerprint_source.encode("utf-8")).hexdigest()[:16]
            if findings
            else None
        )

        updated_sentinel = {
            **prev_sentinel,
            **config,
            "last_run_at": current_now.isoformat(),
            "last_alert_at": (
                current_now.isoformat()
                if alert_triggered
                else prev_sentinel.get("last_alert_at")
            ),
            "last_fingerprint": fingerprint,
        }
        # INC-011: always assign a fresh top-level dict so SQLAlchemy persists JSONB.
        org.settings = {**base_settings, "sentinel": updated_sentinel}
        await self.session.flush()

        return {
            "org_id": str(self.org_id),
            "checked_at": current_now.isoformat(),
            "enabled": bool(config["enabled"]),
            "dlq_dead_letters": dlq_dead_letters,
            "failed_agent_runs": failed_agent_runs,
            "failed_workflow_runs": failed_workflow_runs,
            "blocked_tasks": blocked_tasks,
            "overdue_tasks": overdue_tasks,
            "github_ci_failures": github_ci_failures,
            "total_findings": total_findings,
            "agents_launched": len(launched_task_ids),
            "launched_task_ids": launched_task_ids,
            "alert_triggered": alert_triggered,
            "deduplicated_cooldown": deduplicated_cooldown,
            "recipients": recipients_count,
            "findings": findings,
        }

    async def _check_github_ci(
        self,
        *,
        lookback_cutoff: datetime | None = None,
        github_connector_factory: Callable[[ConnectorContext], Any] | None = None,
    ) -> list[dict[str, Any]]:
        integrations = (
            await self.session.execute(
                select(Integration)
                .where(
                    Integration.org_id == self.org_id,
                    Integration.provider == Provider.GITHUB.value,
                    Integration.status == IntegrationStatus.CONNECTED.value,
                )
                .order_by(Integration.created_at.asc())
            )
        ).scalars().all()

        findings: list[dict[str, Any]] = []
        for integration in integrations:
            repos = _parse_github_repos(integration.config)
            if not repos:
                continue
            context = ConnectorContext(
                org_id=str(self.org_id),
                provider=Provider.GITHUB.value,
                config=integration.config or {},
                secret_envelope=integration.secret_envelope,
            )
            connector = (
                github_connector_factory(context)
                if github_connector_factory is not None
                else get_connector(Provider.GITHUB.value, context)
            )
            try:
                for owner, repo in repos[:5]:
                    res = await connector.list_workflow_runs(
                        owner, repo, status="failure", per_page=5
                    )
                    if not res.ok or not isinstance(res.data, dict):
                        continue
                    runs = res.data.get("workflow_runs") or []
                    if not isinstance(runs, list):
                        continue
                    for run in runs:
                        if not isinstance(run, dict):
                            continue
                        conclusion = str(run.get("conclusion") or run.get("status") or "").lower()
                        if conclusion not in ("failure", "timed_out", "startup_failure"):
                            continue
                        if lookback_cutoff is not None:
                            run_ts = _parse_timestamp(
                                run.get("updated_at") or run.get("created_at")
                            )
                            if run_ts is not None and run_ts < lookback_cutoff:
                                continue
                        run_id = str(run.get("id") or "")
                        wf_name = str(run.get("name") or "CI workflow")
                        findings.append(
                            {
                                "category": "github_ci",
                                "resource_id": f"{owner}/{repo}#{run_id or 'run'}",
                                "title": f"CI fallido en {owner}/{repo}: {wf_name}",
                                "detail": str(run.get("head_branch") or "")[:120] or None,
                            }
                        )
            except Exception:
                # Never leak encrypted envelopes or decrypted connector credentials in logs.
                logger.warning(
                    "Sentinel GitHub CI check failed for org=%s integration=%s",
                    self.org_id,
                    integration.id,
                )
            finally:
                await connector.close()
        return findings

    async def _auto_launch_authorized_tasks(
        self,
        *,
        candidate_tasks: list[Task],
        actor_user_id: str | uuid.UUID | None,
        current_now: datetime | None = None,
        monitor_blocked_tasks: bool = True,
    ) -> list[str]:
        """Launch agents strictly on anomalous tasks meeting the Linear authorization contract."""
        tasks = list(candidate_tasks)
        if not tasks:
            if monitor_blocked_tasks:
                return []
            effective_now = _as_utc(current_now or datetime.now(UTC))
            open_terminal_excluded = (TaskStatus.DONE.value, TaskStatus.CANCELLED.value)
            tasks = list(
                (
                    await self.session.execute(
                        select(Task)
                        .where(
                            Task.org_id == self.org_id,
                            Task.status.notin_(open_terminal_excluded),
                            Task.assignee_type == AssigneeType.AGENT.value,
                            Task.agent_label_authorized.is_(True),
                            or_(
                                Task.status == TaskStatus.BLOCKED.value,
                                Task.due_at < effective_now,
                            ),
                        )
                        .order_by(Task.updated_at.desc())
                        .limit(10)
                    )
                ).scalars().all()
            )

        eligible: list[Task] = [
            task
            for task in tasks
            if task.assignee_type == AssigneeType.AGENT.value
            and task.agent_label_authorized is True
            and task.status not in (TaskStatus.DONE.value, TaskStatus.CANCELLED.value)
        ]
        if not eligible:
            return []

        eligible_ids = [task.id for task in eligible]
        active_task_ids = set(
            (
                await self.session.execute(
                    select(AgentRun.task_id).where(
                        AgentRun.org_id == self.org_id,
                        AgentRun.task_id.in_(eligible_ids),
                        AgentRun.status.in_(ACTIVE_AGENT_RUN_STATUSES),
                    )
                )
            ).scalars().all()
        )

        orchestrator = TaskOrchestrator(self.session, self.org_id)
        quota_service = QuotaService(self.session, self.org_id)
        launched_ids: list[str] = []

        for task in eligible:
            if task.id in active_task_ids:
                continue
            # Double-check Linear gate invariant right before launching.
            if task.assignee_type != AssigneeType.AGENT.value or not task.agent_label_authorized:
                continue
            try:
                await quota_service.check_quotas(self.org_id, ("agent_runs", "llm_tokens"))
            except QuotaExceededError:
                logger.info("Sentinel skipped auto_launch for org=%s due to quota", self.org_id)
                break

            run = await orchestrator.start_agent_run(
                task.id,
                requested_by=str(actor_user_id) if actor_user_id else None,
                goal=(
                    f"Análisis proactivo Centinela sobre tarea autorizada '{task.title}': "
                    f"{task.description or 'diagnostica bloqueo o vencimiento y sugiere pasos.'}"
                ),
            )
            await record_audit(
                self.session,
                org_id=self.org_id,
                actor_user_id=actor_user_id,
                actor_type=ActorType.SYSTEM.value,
                action="sentinel.agent_launched",
                resource_type="agent_run",
                resource_id=run.id,
                data={
                    "task_id": str(task.id),
                    "linear_issue_id": task.linear_issue_id,
                    "agent_label_authorized": task.agent_label_authorized,
                },
            )
            if settings.agent_execution_mode == "worker":
                from app.workers.arq_worker import enqueue_job

                await enqueue_job(
                    "agent_run_execute",
                    org_id=str(self.org_id),
                    run_id=str(run.id),
                    user_id=str(actor_user_id) if actor_user_id else None,
                )
            launched_ids.append(str(task.id))
            active_task_ids.add(task.id)

        return launched_ids

    async def _dispatch_alert(
        self,
        *,
        org: Organization,
        now: datetime,
        findings: list[dict[str, Any]],
        summary_text: str,
        counts: dict[str, int],
        actor_user_id: str | uuid.UUID | None,
    ) -> int:
        recipients = list(
            (
                await self.session.execute(
                    select(Membership.user_id).where(
                        Membership.org_id == self.org_id,
                        Membership.role.in_(["OWNER", "ADMIN"]),
                    )
                )
            ).scalars().all()
        )
        router = NotificationRouter(self.session, self.org_id)
        for recipient_id in recipients:
            await router.dispatch(
                user_id=recipient_id,
                title=f"Alerta Centinela — {org.name}",
                body=summary_text,
                category="sentinel",
                data={
                    "org_id": str(self.org_id),
                    "counts": counts,
                    "finding_count": len(findings),
                },
                channels=["in_app", "email", "slack", "push"],
                now=now,
            )

        await record_audit(
            self.session,
            org_id=self.org_id,
            actor_user_id=actor_user_id,
            actor_type=ActorType.USER.value if actor_user_id else ActorType.SYSTEM.value,
            action="sentinel.alert_triggered",
            resource_type="organization",
            resource_id=org.id,
            data={
                "counts": counts,
                "finding_count": len(findings),
                "recipients": len(recipients),
            },
        )
        return len(recipients)

    @staticmethod
    async def run_scheduled_sweep(now: datetime | None = None) -> dict[str, int]:
        """Cron sweep: inspect every active organization with Sentinel enabled."""
        current = _as_utc(now or datetime.now(UTC))
        async with SessionLocal() as session:
            result = await session.execute(
                select(Organization.id).where(Organization.is_active.is_(True))
            )
            org_ids = [str(value) for value in result.scalars()]

        totals = {
            "organizations": len(org_ids),
            "analyzed": 0,
            "alerts_triggered": 0,
            "skipped": 0,
            "failed": 0,
        }
        for org_id in org_ids:
            try:
                async with tenant_session(org_id) as tenant_db:
                    org = await tenant_db.get(Organization, uuid.UUID(org_id))
                    if org is None or not org.is_active:
                        totals["skipped"] += 1
                        continue
                    cfg = normalize_sentinel_config(org.settings)
                    if not cfg["enabled"]:
                        totals["skipped"] += 1
                        continue
                    summary = await SentinelService(tenant_db, org.id).run_analysis(now=current)
                    totals["analyzed"] += 1
                    if summary["alert_triggered"]:
                        totals["alerts_triggered"] += 1
            except Exception:
                logger.exception("Sentinel sweep failed for org=%s", org_id)
                totals["failed"] += 1
        return totals


__all__ = [
    "DEFAULT_COOLDOWN_MINUTES",
    "DEFAULT_SENTINEL_CONFIG",
    "MAX_COOLDOWN_MINUTES",
    "MIN_COOLDOWN_MINUTES",
    "SentinelService",
    "normalize_sentinel_config",
]
