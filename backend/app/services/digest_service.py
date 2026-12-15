"""Digest service — tenant-scoped operational metrics and scheduled reports.

A digest aggregates real data for one organization, renders a deterministic
plain-text summary and can optionally enrich that summary through the
multi-LLM router.  Scheduled delivery is implemented as an ARQ cron sweep:
each organization is evaluated in its own RLS-bound tenant session and only
active ``digest.enabled`` organizations whose daily/weekly interval has
elapsed receive a digest.

RLS contract (INC-004): every organization-scoped query filters explicitly by
``org_id`` and runs inside a session bound to that organization.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm_router import LLMRouter
from app.ai.profiles import REGISTRY, LLMProfile, UnknownProfileError, resolve_profile
from app.core.config import settings
from app.db.models import (
    CHANNELS,
    ActorType,
    AgentRun,
    AgentRunStatus,
    Approval,
    ApprovalStatus,
    Membership,
    Organization,
    Task,
    TaskStatus,
    WebhookDelivery,
    WebhookDeliveryStatus,
)
from app.db.session import SessionLocal, tenant_session
from app.services.audit_service import record_audit
from app.services.notification_router import NotificationRouter

logger = logging.getLogger(__name__)

DEFAULT_DIGEST_CHANNELS: tuple[str, ...] = ("in_app", "email", "slack")
DIGEST_INTERVALS: dict[str, timedelta] = {
    "daily": timedelta(hours=24),
    "weekly": timedelta(hours=168),
}
DIGEST_WINDOW_HOURS: dict[str, int] = {
    "daily": 24,
    "weekly": 168,
}


def _as_utc(value: datetime) -> datetime:
    """Normalize a datetime to timezone-aware UTC."""
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _parse_timestamp(value: Any) -> datetime | None:
    """Parse an ISO-8601 timestamp, returning ``None`` when it is invalid."""
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return _as_utc(parsed)


def _configured_profile(digest_settings: dict[str, Any]) -> LLMProfile | None:
    """Return an LLM profile only when its provider API key is configured."""
    requested = digest_settings.get("llm_profile")
    if requested:
        try:
            profile = resolve_profile(str(requested))
        except UnknownProfileError:
            profile = None
        if profile is not None and _provider_has_key(profile.provider):
            return profile

    for profile_name in ("gemini-flash", "gpt-4o-mini", "claude-haiku"):
        profile = REGISTRY[profile_name]
        if _provider_has_key(profile.provider):
            return profile
    return None


def _provider_has_key(provider: str) -> bool:
    return {
        "gemini": bool(settings.gemini_api_key),
        "openai": bool(settings.openai_api_key),
        "anthropic": bool(settings.anthropic_api_key),
    }.get(provider, False)


def _deterministic_summary(
    *,
    org_name: str,
    window_hours: int,
    metrics: dict[str, int],
) -> str:
    return (
        f"Digest de {org_name} — últimas {window_hours} horas: "
        f"{metrics['tasks_created']} tareas creadas, "
        f"{metrics['tasks_completed']} completadas y "
        f"{metrics['tasks_blocked']} bloqueadas; "
        f"{metrics['agent_runs_succeeded']} corridas de agente exitosas y "
        f"{metrics['agent_runs_failed']} fallidas; "
        f"{metrics['approvals_pending']} aprobaciones pendientes en la ventana; "
        f"{metrics['webhook_dead_letters']} webhooks en dead-letter dentro de la ventana."
    )


class DigestService:
    """Build and deliver operational digests for one organization."""

    def __init__(self, session: AsyncSession, org_id: str | uuid.UUID):
        self.session = session
        self.org_id = uuid.UUID(str(org_id))

    async def build_org_digest(self, window_hours: int = 24) -> dict[str, Any]:
        """Aggregate this organization's operational metrics for a time window.

        Event metrics use their event timestamp.  For state-only models
        (blocked tasks, pending approvals and dead-letter deliveries) the
        closest transition timestamp is used: ``updated_at`` for tasks and
        deliveries, and ``requested_at``/``created_at`` for approvals.
        """
        if not 1 <= int(window_hours) <= 168:
            raise ValueError("window_hours must be between 1 and 168")

        hours = int(window_hours)
        now = datetime.now(UTC)
        cutoff = now - timedelta(hours=hours)
        org = await self.session.get(Organization, self.org_id)
        if org is None:
            raise LookupError(f"Organization {self.org_id} not found")

        metrics = {
            "tasks_created": await self._count(
                select(func.count())
                .select_from(Task)
                .where(Task.org_id == self.org_id, Task.created_at >= cutoff)
            ),
            "tasks_completed": await self._count(
                select(func.count())
                .select_from(Task)
                .where(
                    Task.org_id == self.org_id,
                    Task.status == TaskStatus.DONE.value,
                    Task.completed_at >= cutoff,
                )
            ),
            "tasks_blocked": await self._count(
                select(func.count())
                .select_from(Task)
                .where(
                    Task.org_id == self.org_id,
                    Task.status == TaskStatus.BLOCKED.value,
                    Task.updated_at >= cutoff,
                )
            ),
            "agent_runs_succeeded": await self._count(
                select(func.count())
                .select_from(AgentRun)
                .where(
                    AgentRun.org_id == self.org_id,
                    AgentRun.status == AgentRunStatus.SUCCEEDED.value,
                    AgentRun.finished_at >= cutoff,
                )
            ),
            "agent_runs_failed": await self._count(
                select(func.count())
                .select_from(AgentRun)
                .where(
                    AgentRun.org_id == self.org_id,
                    AgentRun.status == AgentRunStatus.FAILED.value,
                    AgentRun.finished_at >= cutoff,
                )
            ),
            "approvals_pending": await self._count(
                select(func.count())
                .select_from(Approval)
                .where(
                    Approval.org_id == self.org_id,
                    Approval.status == ApprovalStatus.PENDING.value,
                    func.coalesce(Approval.requested_at, Approval.created_at) >= cutoff,
                )
            ),
            "webhook_dead_letters": await self._count(
                select(func.count())
                .select_from(WebhookDelivery)
                .where(
                    WebhookDelivery.org_id == self.org_id,
                    WebhookDelivery.status == WebhookDeliveryStatus.DEAD_LETTER.value,
                    WebhookDelivery.updated_at >= cutoff,
                )
            ),
        }

        digest_settings = self._digest_settings(org)
        summary = _deterministic_summary(
            org_name=org.name,
            window_hours=hours,
            metrics=metrics,
        )
        summary, llm = await self._enrich_summary(
            digest_settings=digest_settings,
            metrics=metrics,
            fallback_summary=summary,
        )

        return {
            "org_id": str(self.org_id),
            "org_name": org.name,
            "window_hours": hours,
            "window_start": cutoff.isoformat(),
            "generated_at": now.isoformat(),
            "metrics": metrics,
            "summary": summary,
            "llm": llm,
        }

    async def send_org_digest(
        self,
        channels: list[str] | None = None,
        window_hours: int = 24,
        actor_user_id: str | uuid.UUID | None = None,
    ) -> dict[str, Any]:
        """Send this digest to every OWNER/ADMIN and record an audit event."""
        org = await self.session.get(Organization, self.org_id)
        if org is None:
            raise LookupError(f"Organization {self.org_id} not found")

        digest = await self.build_org_digest(window_hours=window_hours)
        digest_settings = self._digest_settings(org)
        selected_channels = self._resolve_channels(channels, digest_settings)
        recipients = (
            await self.session.execute(
                select(Membership.user_id).where(
                    Membership.org_id == self.org_id,
                    Membership.role.in_(["OWNER", "ADMIN"]),
                )
            )
        ).scalars().all()

        router = NotificationRouter(self.session, self.org_id)
        dispatched: list[dict[str, Any]] = []
        for user_id in recipients:
            results = await router.dispatch(
                user_id=user_id,
                title=f"Digest operativo — {org.name}",
                body=digest["summary"],
                category="digest",
                data={
                    "org_id": str(self.org_id),
                    "metrics": digest["metrics"],
                    "window_hours": digest["window_hours"],
                },
                channels=selected_channels,
            )
            dispatched.append(
                {
                    "user_id": str(user_id),
                    "channels": [
                        {"channel": result.channel, "ok": result.ok}
                        for result in results
                    ],
                }
            )

        await record_audit(
            self.session,
            org_id=self.org_id,
            actor_user_id=actor_user_id,
            actor_type=ActorType.USER.value if actor_user_id else ActorType.SYSTEM.value,
            action="digest.sent",
            resource_type="organization",
            resource_id=org.id,
            data={
                "window_hours": digest["window_hours"],
                "channels": selected_channels,
                "recipients": len(recipients),
                "metrics": digest["metrics"],
            },
        )

        now = datetime.now(UTC)
        updated_digest = dict(digest_settings)
        updated_digest["last_sent_at"] = now.isoformat()
        base_settings = org.settings if isinstance(org.settings, dict) else {}
        org.settings = {**base_settings, "digest": updated_digest}
        await self.session.flush()

        return {
            "digest": digest,
            "recipients": len(recipients),
            "dispatched": dispatched,
        }

    @staticmethod
    async def run_scheduled_sweep(now: datetime | None = None) -> dict[str, int]:
        """Send due digests for every active organization with digests enabled."""
        current = _as_utc(now or datetime.now(UTC))
        async with SessionLocal() as session:
            result = await session.execute(
                select(Organization.id).where(Organization.is_active.is_(True))
            )
            org_ids = [str(value) for value in result.scalars()]

        totals = {
            "organizations": len(org_ids),
            "sent": 0,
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
                    digest_settings = DigestService._digest_settings(org)
                    if digest_settings.get("enabled") is not True:
                        totals["skipped"] += 1
                        continue

                    frequency = str(digest_settings.get("frequency") or "").lower()
                    interval = DIGEST_INTERVALS.get(frequency)
                    if interval is None:
                        totals["skipped"] += 1
                        continue

                    last_sent_at = _parse_timestamp(digest_settings.get("last_sent_at"))
                    if last_sent_at is not None and current - last_sent_at < interval:
                        totals["skipped"] += 1
                        continue

                    service = DigestService(tenant_db, org.id)
                    await service.send_org_digest(
                        window_hours=DIGEST_WINDOW_HOURS[frequency],
                        actor_user_id=None,
                    )
                    totals["sent"] += 1
            except Exception:
                logger.exception("Digest sweep failed for org %s", org_id)
                totals["failed"] += 1
        return totals

    async def _count(self, statement: Any) -> int:
        value = (await self.session.execute(statement)).scalar_one()
        return int(value or 0)

    @staticmethod
    def _digest_settings(org: Organization) -> dict[str, Any]:
        org_settings = org.settings if isinstance(org.settings, dict) else {}
        settings_value = org_settings.get("digest") or {}
        return dict(settings_value) if isinstance(settings_value, dict) else {}

    @staticmethod
    def _resolve_channels(
        channels: list[str] | None,
        digest_settings: dict[str, Any],
    ) -> list[str]:
        configured = digest_settings.get("channels")
        if channels is None:
            configured_list = configured if isinstance(configured, list) else []
            normalized = [str(channel).strip().lower() for channel in configured_list]
            if normalized and all(channel in CHANNELS for channel in normalized):
                selected = normalized
            else:
                selected = list(DEFAULT_DIGEST_CHANNELS)
        else:
            normalized = [str(channel).strip().lower() for channel in channels]
            if not normalized:
                raise ValueError("At least one digest channel is required")
            unsupported = sorted(set(normalized) - set(CHANNELS))
            if unsupported:
                raise ValueError(f"Unsupported digest channels: {', '.join(unsupported)}")
            selected = normalized
        # Preserve order and remove duplicates.
        return list(dict.fromkeys(selected))

    async def _enrich_summary(
        self,
        *,
        digest_settings: dict[str, Any],
        metrics: dict[str, int],
        fallback_summary: str,
    ) -> tuple[str, dict[str, str] | None]:
        profile = _configured_profile(digest_settings)
        if profile is None:
            return fallback_summary, None
        try:
            response = await LLMRouter().complete(
                profile,
                system=(
                    "Resume métricas operativas de una organización SaaS. "
                    "Responde en español, en máximo 5 frases y sin prometer acciones."
                ),
                messages=[
                    {
                        "role": "user",
                        "content": f"Métricas: {metrics}. Resume el estado operativo.",
                    }
                ],
            )
        except Exception:  # noqa: BLE001 - provider failures must use the fallback
            logger.warning("Digest LLM enrichment failed; using deterministic summary")
            return fallback_summary, None
        summary = response.text.strip()
        if not summary:
            return fallback_summary, None
        return summary, {"provider": response.provider, "model": response.model}


__all__ = [
    "DEFAULT_DIGEST_CHANNELS",
    "DIGEST_INTERVALS",
    "DIGEST_WINDOW_HOURS",
    "DigestService",
]
