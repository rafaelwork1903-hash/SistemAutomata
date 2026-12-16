"""Per-organization monthly usage tracking and soft/hard quota enforcement.

Quotas are stored under ``Organization.settings["quotas"]`` (JSONB) without
requiring an Alembic schema migration. Convention: ``0`` means unlimited.
Every query explicitly filters by ``org_id`` in addition to PostgreSQL RLS.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AgentRun, Organization, SandboxRun, Workflow
from app.services.audit_service import record_audit

DEFAULT_QUOTAS: dict[str, int] = {
    "max_agent_runs_per_month": 500,
    "max_llm_tokens_per_month": 2_000_000,
    "max_sandbox_runs_per_month": 100,
    "max_active_workflows": 50,
}

QUOTA_RESOURCE_MAP: dict[str, str] = {
    "agent_runs": "max_agent_runs_per_month",
    "llm_tokens": "max_llm_tokens_per_month",
    "sandbox_runs": "max_sandbox_runs_per_month",
    "workflows": "max_active_workflows",
}

QuotaResource = Literal["agent_runs", "llm_tokens", "sandbox_runs", "workflows", "active_workflows"]

_QUOTA_RESOURCE_ALIASES: dict[str, str] = {
    "active_workflows": "workflows",
}


def _normalize_quota_resource(resource: str) -> str:
    return _QUOTA_RESOURCE_ALIASES.get(resource, resource)


class QuotaValidationError(ValueError):
    """Raised when quota configuration input is invalid."""


class QuotaExceededError(Exception):
    """Raised when an organization reaches or exceeds a configured quota."""

    def __init__(
        self,
        *,
        resource: str,
        used: int,
        limit: int,
        org_id: uuid.UUID,
    ) -> None:
        self.resource = resource
        self.used = used
        self.limit = limit
        self.org_id = org_id
        super().__init__(
            f"Monthly quota exceeded for {resource}: {used}/{limit} (update org quotas to increase)"
        )


def _coerce_non_negative_int(value: Any) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    if value < 0:
        return None
    return value


def extract_run_tokens(token_usage: dict[str, Any] | None) -> int:
    """Sum input + output tokens from an ``AgentRun.token_usage`` payload safely."""
    if not isinstance(token_usage, dict):
        return 0
    input_tokens = _coerce_non_negative_int(token_usage.get("input_tokens"))
    output_tokens = _coerce_non_negative_int(token_usage.get("output_tokens"))
    if input_tokens is not None or output_tokens is not None:
        return (input_tokens or 0) + (output_tokens or 0)

    prompt_tokens = _coerce_non_negative_int(token_usage.get("prompt_tokens"))
    completion_tokens = _coerce_non_negative_int(token_usage.get("completion_tokens"))
    if prompt_tokens is not None or completion_tokens is not None:
        return (prompt_tokens or 0) + (completion_tokens or 0)

    total_tokens = _coerce_non_negative_int(token_usage.get("total_tokens"))
    return total_tokens or 0


def resolve_quotas(org_settings: dict[str, Any] | None) -> dict[str, int]:
    """Merge ``Organization.settings['quotas']`` over ``DEFAULT_QUOTAS``."""
    resolved = dict(DEFAULT_QUOTAS)
    if not isinstance(org_settings, dict):
        return resolved
    raw_quotas = org_settings.get("quotas")
    if not isinstance(raw_quotas, dict):
        return resolved
    for key in DEFAULT_QUOTAS:
        coerced = _coerce_non_negative_int(raw_quotas.get(key))
        if coerced is not None:
            resolved[key] = coerced
    return resolved


def month_window(now: datetime | None = None) -> tuple[datetime, datetime, str]:
    """Return ``(start_utc, end_utc, 'YYYY-MM')`` for the current UTC calendar month."""
    if now is None:
        current = datetime.now(UTC)
    elif now.tzinfo is None:
        current = now.replace(tzinfo=UTC)
    else:
        current = now.astimezone(UTC)
    start = current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    return start, end, start.strftime("%Y-%m")


def _compute_utilization(used: int, limit: int) -> float:
    if limit <= 0:
        return 0.0
    return round((used / limit) * 100.0, 1)


class QuotaService:
    """Tenant-scoped quota calculator, enforcer, and updater."""

    def __init__(self, session: AsyncSession, org_id: uuid.UUID | None = None) -> None:
        self.session = session
        self.org_id = org_id

    def _resolve_org_id(self, org_id: uuid.UUID | None) -> uuid.UUID:
        if org_id is not None and self.org_id is not None and org_id != self.org_id:
            raise QuotaValidationError("Organization ID mismatch in QuotaService")
        target = org_id or self.org_id
        if target is None:
            raise QuotaValidationError("org_id is required")
        return target

    async def get_org_usage_and_quotas(
        self,
        org_id: uuid.UUID | None = None,
        *,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Compute current UTC-month usage, effective limits, and utilization for an org."""
        target_org_id = self._resolve_org_id(org_id)
        period_start, period_end, period_label = month_window(now)

        org = (
            await self.session.execute(
                select(Organization).where(Organization.id == target_org_id)
            )
        ).scalar_one_or_none()
        quotas = resolve_quotas(org.settings if org is not None else None)

        agent_runs_count = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(AgentRun)
                    .where(
                        AgentRun.org_id == target_org_id,
                        AgentRun.created_at >= period_start,
                        AgentRun.created_at < period_end,
                    )
                )
            ).scalar_one()
        )

        token_rows = (
            await self.session.execute(
                select(AgentRun.token_usage).where(
                    AgentRun.org_id == target_org_id,
                    AgentRun.created_at >= period_start,
                    AgentRun.created_at < period_end,
                )
            )
        ).scalars()
        llm_tokens_total = sum(extract_run_tokens(usage) for usage in token_rows)

        sandbox_runs_count = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(SandboxRun)
                    .where(
                        SandboxRun.org_id == target_org_id,
                        SandboxRun.created_at >= period_start,
                        SandboxRun.created_at < period_end,
                    )
                )
            ).scalar_one()
        )

        active_workflows_count = int(
            (
                await self.session.execute(
                    select(func.count())
                    .select_from(Workflow)
                    .where(
                        Workflow.org_id == target_org_id,
                        Workflow.is_active.is_(True),
                    )
                )
            ).scalar_one()
        )

        usage = {
            "agent_runs": agent_runs_count,
            "llm_tokens": llm_tokens_total,
            "sandbox_runs": sandbox_runs_count,
            "workflows": active_workflows_count,
        }
        utilization = {
            resource: _compute_utilization(usage[resource], quotas[quota_key])
            for resource, quota_key in QUOTA_RESOURCE_MAP.items()
        }

        return {
            "org_id": str(target_org_id),
            "period": period_label,
            "period_start": period_start.isoformat(),
            "period_end": period_end.isoformat(),
            "quotas": quotas,
            "usage": usage,
            "utilization": utilization,
            "unlimited_convention": "0 = unlimited",
        }

    async def check_quota(
        self,
        org_id_or_resource: uuid.UUID | str,
        resource: QuotaResource | None = None,
        *,
        now: datetime | None = None,
    ) -> None:
        """Raise ``QuotaExceededError`` if ``used >= limit`` (``0`` means unlimited)."""
        if resource is None:
            if not isinstance(org_id_or_resource, str):
                raise QuotaValidationError("resource must be specified")
            target_org_id = self._resolve_org_id(None)
            target_resource = org_id_or_resource
        else:
            if not isinstance(org_id_or_resource, uuid.UUID):
                raise QuotaValidationError("org_id must be a UUID")
            target_org_id = self._resolve_org_id(org_id_or_resource)
            target_resource = resource

        target_resource = _normalize_quota_resource(target_resource)
        quota_key = QUOTA_RESOURCE_MAP.get(target_resource)
        if quota_key is None:
            raise QuotaValidationError(f"Unknown quota resource: {target_resource}")

        summary = await self.get_org_usage_and_quotas(target_org_id, now=now)
        limit = int(summary["quotas"][quota_key])
        used = int(summary["usage"][target_resource])

        # 0 = unlimited
        if limit > 0 and used >= limit:
            raise QuotaExceededError(
                resource=target_resource,
                used=used,
                limit=limit,
                org_id=target_org_id,
            )

    async def check_quotas(
        self,
        org_id: uuid.UUID,
        resources: tuple[QuotaResource, ...] | list[QuotaResource],
        *,
        now: datetime | None = None,
    ) -> None:
        """Validate multiple quota resources in a single usage query pass."""
        target_org_id = self._resolve_org_id(org_id)
        normalized = [_normalize_quota_resource(res) for res in resources]
        for res in normalized:
            if res not in QUOTA_RESOURCE_MAP:
                raise QuotaValidationError(f"Unknown quota resource: {res}")

        summary = await self.get_org_usage_and_quotas(target_org_id, now=now)
        for res in normalized:
            quota_key = QUOTA_RESOURCE_MAP[res]
            limit = int(summary["quotas"][quota_key])
            used = int(summary["usage"][res])
            if limit > 0 and used >= limit:
                raise QuotaExceededError(
                    resource=res,
                    used=used,
                    limit=limit,
                    org_id=target_org_id,
                )

    async def update_org_quotas(
        self,
        org_id: uuid.UUID,
        quotas: dict[str, Any],
        *,
        actor_user_id: uuid.UUID | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        """Validate and persist updated quotas under ``Organization.settings['quotas']``."""
        target_org_id = self._resolve_org_id(org_id)
        if not isinstance(quotas, dict) or not quotas:
            raise QuotaValidationError("At least one quota field must be provided")

        validated: dict[str, int] = {}
        for key, value in quotas.items():
            if key not in DEFAULT_QUOTAS:
                raise QuotaValidationError(f"Unsupported quota key: {key}")
            coerced = _coerce_non_negative_int(value)
            if coerced is None:
                raise QuotaValidationError(
                    f"Quota '{key}' must be an integer >= 0 (0 = unlimited)"
                )
            validated[key] = coerced

        org = (
            await self.session.execute(
                select(Organization).where(Organization.id == target_org_id)
            )
        ).scalar_one_or_none()
        if org is None:
            raise QuotaValidationError("Organization not found")

        # INC-011: Organization.settings is plain JSONB without MutableDict —
        # always assign a fresh top-level dictionary so SQLAlchemy marks it dirty.
        current_settings = dict(org.settings or {})
        previous_quotas = resolve_quotas(current_settings)
        updated_quotas = {**previous_quotas, **validated}
        org.settings = {**current_settings, "quotas": updated_quotas}
        await self.session.flush()

        await record_audit(
            self.session,
            org_id=target_org_id,
            actor_user_id=actor_user_id,
            action="org.quotas_updated",
            resource_type="organization",
            resource_id=target_org_id,
            data={"previous": previous_quotas, "updated": updated_quotas},
        )

        return await self.get_org_usage_and_quotas(target_org_id, now=now)


__all__ = [
    "DEFAULT_QUOTAS",
    "QUOTA_RESOURCE_MAP",
    "QuotaExceededError",
    "QuotaResource",
    "QuotaService",
    "QuotaValidationError",
    "extract_run_tokens",
    "month_window",
    "resolve_quotas",
]
