"""Tenant-scoped audit log querying, summary aggregation, and safe export."""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from sqlalchemy import String, cast, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ActorType, AuditLog
from app.services.audit_service import record_audit

CSV_FORMULA_PREFIXES: tuple[str, ...] = ("=", "+", "-", "@", "\t", "\r", "\n")
DEFAULT_EXPORT_MAX_ROWS = 5000
MAX_PAGE_LIMIT = 200
MIN_SUMMARY_HOURS = 1
MAX_SUMMARY_HOURS = 720
DEFAULT_RETENTION_DAYS = 0
MIN_RETENTION_DAYS = 30
MAX_RETENTION_DAYS = 3650


def validate_retention_days(value: int) -> int:
    """Validate audit log retention policy: ``0`` (unlimited) or ``30..3650`` days."""
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("retention_days must be an integer")
    if value == 0:
        return 0
    if MIN_RETENTION_DAYS <= value <= MAX_RETENTION_DAYS:
        return value
    raise ValueError(
        f"retention_days must be 0 (unlimited) or between {MIN_RETENTION_DAYS} and "
        f"{MAX_RETENTION_DAYS} days"
    )


def resolve_org_retention_days(
    org_settings: dict[str, Any] | None, *, default_days: int = DEFAULT_RETENTION_DAYS
) -> int:
    """Resolve effective retention days from ``Organization.settings['audit_retention']``."""
    try:
        fallback = validate_retention_days(int(default_days))
    except (TypeError, ValueError):
        fallback = DEFAULT_RETENTION_DAYS
    if not isinstance(org_settings, dict):
        return fallback
    section = org_settings.get("audit_retention")
    if not isinstance(section, dict) or "retention_days" not in section:
        return fallback
    raw = section.get("retention_days")
    if isinstance(raw, bool) or not isinstance(raw, int):
        return fallback
    try:
        return validate_retention_days(raw)
    except ValueError:
        return fallback


CSV_COLUMNS: tuple[str, ...] = (
    "id",
    "created_at",
    "actor_type",
    "actor_user_id",
    "action",
    "resource_type",
    "resource_id",
    "ip_address",
    "detail",
    "data",
)


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _escape_like(term: str) -> str:
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def sanitize_csv_cell(value: Any) -> str:
    """Neutralize spreadsheet formula injection in CSV cell values.

    Any cell whose value starts with ``=``, ``+``, ``-``, ``@``, ``\\t``,
    ``\\r``, or ``\\n`` (including after leading whitespace) is prefixed with
    ``'``.
    """
    if value is None:
        return ""
    if isinstance(value, (dict, list)):
        text = json.dumps(value, ensure_ascii=False, sort_keys=True)
    elif isinstance(value, datetime):
        text = _as_utc(value).isoformat()
    else:
        text = str(value)

    if not text:
        return ""
    stripped = text.lstrip()
    if text[0] in CSV_FORMULA_PREFIXES or (stripped and stripped[0] in CSV_FORMULA_PREFIXES):
        return f"'{text}"
    return text


def serialize_audit_entry(entry: AuditLog) -> dict[str, Any]:
    """Convert an ``AuditLog`` ORM row into an export-safe JSON dict."""
    created_at = entry.created_at
    created_iso = _as_utc(created_at).isoformat() if created_at else None
    return {
        "id": str(entry.id),
        "org_id": str(entry.org_id),
        "actor_user_id": str(entry.actor_user_id) if entry.actor_user_id else None,
        "actor_type": entry.actor_type,
        "action": entry.action,
        "resource_type": entry.resource_type,
        "resource_id": entry.resource_id,
        "ip_address": entry.ip_address,
        "data": dict(entry.data or {}),
        "detail": entry.detail,
        "created_at": created_iso,
    }


def render_audit_csv(rows: list[AuditLog]) -> bytes:
    """Render audit rows as UTF-8 CSV with spreadsheet formula sanitization."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for row in rows:
        created_iso = _as_utc(row.created_at).isoformat() if row.created_at else ""
        writer.writerow(
            [
                sanitize_csv_cell(row.id),
                sanitize_csv_cell(created_iso),
                sanitize_csv_cell(row.actor_type),
                sanitize_csv_cell(row.actor_user_id),
                sanitize_csv_cell(row.action),
                sanitize_csv_cell(row.resource_type),
                sanitize_csv_cell(row.resource_id),
                sanitize_csv_cell(row.ip_address),
                sanitize_csv_cell(row.detail),
                sanitize_csv_cell(row.data or {}),
            ]
        )
    return buffer.getvalue().encode("utf-8")


def render_audit_json(rows: list[AuditLog]) -> bytes:
    """Render audit rows as UTF-8 JSON array with ISO-8601 UTC timestamps."""
    payload = [serialize_audit_entry(row) for row in rows]
    return json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")


class AuditQueryService:
    """Tenant-scoped query, aggregation, and compliance export for ``audit_logs``.

    Defense-in-depth (INC-004): every query explicitly filters by
    ``AuditLog.org_id == self.org_id`` in addition to PostgreSQL RLS.
    """

    def __init__(self, session: AsyncSession, org_id: str | uuid.UUID):
        self.session = session
        self.org_id = uuid.UUID(str(org_id))

    def _build_conditions(
        self,
        *,
        action: str | None = None,
        resource_type: str | None = None,
        actor_type: str | None = None,
        actor_user_id: str | uuid.UUID | None = None,
        search: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> list[Any]:
        conditions: list[Any] = [AuditLog.org_id == self.org_id]
        if action and action.strip():
            conditions.append(AuditLog.action == action.strip())
        if resource_type and resource_type.strip():
            conditions.append(AuditLog.resource_type == resource_type.strip())
        if actor_type and actor_type.strip():
            conditions.append(AuditLog.actor_type == actor_type.strip())
        if actor_user_id is not None:
            conditions.append(AuditLog.actor_user_id == uuid.UUID(str(actor_user_id)))
        if date_from is not None:
            conditions.append(AuditLog.created_at >= _as_utc(date_from))
        if date_to is not None:
            conditions.append(AuditLog.created_at <= _as_utc(date_to))
        if search and search.strip():
            pattern = f"%{_escape_like(search.strip())}%"
            conditions.append(
                or_(
                    AuditLog.action.ilike(pattern, escape="\\"),
                    AuditLog.resource_type.ilike(pattern, escape="\\"),
                    func.coalesce(AuditLog.resource_id, "").ilike(pattern, escape="\\"),
                    func.coalesce(AuditLog.detail, "").ilike(pattern, escape="\\"),
                    cast(AuditLog.data, String).ilike(pattern, escape="\\"),
                )
            )
        return conditions

    async def list_logs(
        self,
        *,
        action: str | None = None,
        resource_type: str | None = None,
        actor_type: str | None = None,
        actor_user_id: str | uuid.UUID | None = None,
        search: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[AuditLog], int]:
        """Return matching audit entries (newest first) and total count."""
        bounded_limit = max(1, min(int(limit), MAX_PAGE_LIMIT))
        bounded_offset = max(0, int(offset))
        conditions = self._build_conditions(
            action=action,
            resource_type=resource_type,
            actor_type=actor_type,
            actor_user_id=actor_user_id,
            search=search,
            date_from=date_from,
            date_to=date_to,
        )
        total = int(
            (
                await self.session.execute(
                    select(func.count()).select_from(AuditLog).where(*conditions)
                )
            ).scalar_one()
            or 0
        )
        result = await self.session.execute(
            select(AuditLog)
            .where(*conditions)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .offset(bounded_offset)
            .limit(bounded_limit)
        )
        return list(result.scalars()), total

    async def get_summary(self, *, hours: int = 24) -> dict[str, Any]:
        """Return counts grouped by action, resource_type, and actor_type."""
        window = int(hours)
        if not MIN_SUMMARY_HOURS <= window <= MAX_SUMMARY_HOURS:
            raise ValueError(
                f"hours must be between {MIN_SUMMARY_HOURS} and {MAX_SUMMARY_HOURS}"
            )
        since = datetime.now(UTC) - timedelta(hours=window)
        base_filter = (AuditLog.org_id == self.org_id, AuditLog.created_at >= since)

        total_events = int(
            (
                await self.session.execute(
                    select(func.count()).select_from(AuditLog).where(*base_filter)
                )
            ).scalar_one()
            or 0
        )

        async def _grouped_counts(column: Any) -> dict[str, int]:
            rows = (
                await self.session.execute(
                    select(column, func.count())
                    .where(*base_filter)
                    .group_by(column)
                    .order_by(func.count().desc(), column.asc())
                )
            ).all()
            return {str(row[0]): int(row[1]) for row in rows}

        return {
            "window_hours": window,
            "since": since,
            "total_events": total_events,
            "by_action": await _grouped_counts(AuditLog.action),
            "by_resource_type": await _grouped_counts(AuditLog.resource_type),
            "by_actor_type": await _grouped_counts(AuditLog.actor_type),
        }

    async def export_logs(
        self,
        *,
        fmt: Literal["csv", "json"] = "csv",
        max_rows: int = DEFAULT_EXPORT_MAX_ROWS,
        action: str | None = None,
        resource_type: str | None = None,
        actor_type: str | None = None,
        actor_user_id: str | uuid.UUID | None = None,
        search: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        exported_by_user_id: str | uuid.UUID | None = None,
        ip_address: str | None = None,
    ) -> tuple[bytes, str, str, int]:
        """Export matching audit rows in CSV or JSON and append ``audit.exported``."""
        if fmt not in ("csv", "json"):
            raise ValueError(f"Unsupported export format: {fmt}")
        bounded_rows = max(1, min(int(max_rows), DEFAULT_EXPORT_MAX_ROWS))
        conditions = self._build_conditions(
            action=action,
            resource_type=resource_type,
            actor_type=actor_type,
            actor_user_id=actor_user_id,
            search=search,
            date_from=date_from,
            date_to=date_to,
        )
        result = await self.session.execute(
            select(AuditLog)
            .where(*conditions)
            .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
            .limit(bounded_rows)
        )
        rows = list(result.scalars())

        if fmt == "csv":
            payload_bytes = render_audit_csv(rows)
            media_type = "text/csv; charset=utf-8"
            filename = f"audit-logs-{self.org_id}.csv"
        else:
            payload_bytes = render_audit_json(rows)
            media_type = "application/json; charset=utf-8"
            filename = f"audit-logs-{self.org_id}.json"

        await record_audit(
            self.session,
            org_id=self.org_id,
            actor_user_id=exported_by_user_id,
            actor_type=(
                ActorType.USER.value if exported_by_user_id else ActorType.SYSTEM.value
            ),
            action="audit.exported",
            resource_type="audit_log",
            ip_address=ip_address,
            data={
                "format": fmt,
                "row_count": len(rows),
                "filters": {
                    key: val
                    for key, val in {
                        "action": action,
                        "resource_type": resource_type,
                        "actor_type": actor_type,
                        "actor_user_id": str(actor_user_id) if actor_user_id else None,
                        "search": search,
                        "date_from": _as_utc(date_from).isoformat() if date_from else None,
                        "date_to": _as_utc(date_to).isoformat() if date_to else None,
                    }.items()
                    if val is not None
                },
            },
        )
        return payload_bytes, media_type, filename, len(rows)

    async def purge_expired_logs(
        self,
        retention_days: int,
        *,
        actor_user_id: str | uuid.UUID | None = None,
        now: datetime | None = None,
    ) -> int:
        """Delete tenant audit rows older than ``retention_days`` and log ``audit.purged``."""
        days = validate_retention_days(retention_days)
        if days == 0:
            return 0

        cutoff = _as_utc(now or datetime.now(UTC)) - timedelta(days=days)
        result = await self.session.execute(
            delete(AuditLog).where(
                AuditLog.org_id == self.org_id,
                AuditLog.created_at < cutoff,
            )
        )
        deleted_count = int(getattr(result, "rowcount", 0) or 0)
        await self.session.flush()

        if deleted_count > 0:
            await record_audit(
                self.session,
                org_id=self.org_id,
                actor_user_id=actor_user_id,
                actor_type=(
                    ActorType.USER.value if actor_user_id else ActorType.SYSTEM.value
                ),
                action="audit.purged",
                resource_type="audit_log",
                data={
                    "deleted_count": deleted_count,
                    "retention_days": days,
                    "cutoff": cutoff.isoformat(),
                },
            )
            await self.session.flush()

        return deleted_count


__all__ = [
    "CSV_COLUMNS",
    "CSV_FORMULA_PREFIXES",
    "DEFAULT_EXPORT_MAX_ROWS",
    "DEFAULT_RETENTION_DAYS",
    "MAX_RETENTION_DAYS",
    "MIN_RETENTION_DAYS",
    "AuditQueryService",
    "render_audit_csv",
    "render_audit_json",
    "resolve_org_retention_days",
    "sanitize_csv_cell",
    "serialize_audit_entry",
    "validate_retention_days",
]
