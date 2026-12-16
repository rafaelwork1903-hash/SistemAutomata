"""Fase 3D unit tests: AuditQueryService filters, CSV formula sanitization & DigestConfig."""

from __future__ import annotations

import csv
import io
import json
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from pydantic import ValidationError

from app.api.deps import TenantContext
from app.api.v1.orgs import get_digest_config, update_digest_config
from app.db.models import AuditLog
from app.schemas.organization import DigestConfigUpdate
from app.services.audit_query_service import (
    AuditQueryService,
    render_audit_csv,
    render_audit_json,
    sanitize_csv_cell,
)


def _sample_log(
    *,
    org_id: uuid.UUID,
    action: str = "task.created",
    resource_type: str = "task",
    resource_id: str | None = "res-1",
    actor_type: str = "user",
    detail: str | None = "detail",
    data: dict | None = None,
) -> AuditLog:
    row = AuditLog(
        id=uuid.uuid4(),
        org_id=org_id,
        actor_user_id=uuid.uuid4(),
        actor_type=actor_type,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        ip_address="203.0.113.10",
        data=data or {"k": "v"},
        detail=detail,
    )
    row.created_at = datetime.now(UTC)
    return row


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("=CMD|' /C calc'!A0", "'=CMD|' /C calc'!A0"),
        ("+1+1", "'+1+1"),
        ("-1+1", "'-1+1"),
        ("@SUM(1+1)", "'@SUM(1+1)"),
        ("\t=1", "'\t=1"),
        ("\r+2", "'\r+2"),
        ("\n=CMD", "'\n=CMD"),
        (" \n+1", "' \n+1"),
        ("  =CMD", "'  =CMD"),
        ("normal text", "normal text"),
        (None, ""),
        ({"a": "=1"}, '{"a": "=1"}'),
    ],
)
def test_sanitize_csv_cell_neutralizes_formula_injection(raw, expected: str) -> None:
    assert sanitize_csv_cell(raw) == expected


def test_render_audit_csv_and_json_preserve_utc_and_sanitize() -> None:
    org_id = uuid.uuid4()
    dangerous = _sample_log(
        org_id=org_id,
        action="=CMD",
        resource_type="+1",
        resource_id="-1",
        detail="@SUM(1,2)",
        data={"formula": "=1+1"},
    )
    csv_bytes = render_audit_csv([dangerous])
    rows = list(csv.reader(io.StringIO(csv_bytes.decode("utf-8"))))
    assert rows[0][:5] == ["id", "created_at", "actor_type", "actor_user_id", "action"]
    assert rows[1][4] == "'=CMD"
    assert rows[1][5] == "'+1"
    assert rows[1][6] == "'-1"
    assert rows[1][8] == "'@SUM(1,2)"

    json_bytes = render_audit_json([dangerous])
    parsed = json.loads(json_bytes.decode("utf-8"))
    assert len(parsed) == 1
    assert parsed[0]["action"] == "=CMD"
    assert parsed[0]["created_at"].endswith("+00:00")


def test_audit_query_service_build_conditions_combines_filters() -> None:
    org_id = uuid.uuid4()
    actor_id = uuid.uuid4()
    service = AuditQueryService(MagicMock(), org_id)
    now = datetime.now(UTC)

    conds = service._build_conditions(
        action="audit.exported",
        resource_type="audit_log",
        actor_type="user",
        actor_user_id=actor_id,
        search="100%_test",
        date_from=now - timedelta(hours=2),
        date_to=now,
    )
    compiled = "\n".join(str(c) for c in conds)
    assert "audit_logs.org_id =" in compiled
    assert "audit_logs.action =" in compiled
    assert "audit_logs.resource_type =" in compiled
    assert "audit_logs.actor_type =" in compiled
    assert "audit_logs.actor_user_id =" in compiled
    assert "audit_logs.created_at >=" in compiled
    assert "audit_logs.created_at <=" in compiled
    assert "ILIKE" in compiled.upper() or "LIKE" in compiled.upper()


@pytest.mark.asyncio
async def test_audit_query_service_get_summary_and_export_records_audit() -> None:
    org_id = uuid.uuid4()
    exporter_id = uuid.uuid4()
    sample = _sample_log(org_id=org_id, action="task.created", resource_type="task")

    session = MagicMock()
    rows_result = MagicMock()
    rows_result.scalars.return_value = [sample]
    session.execute = AsyncMock(return_value=rows_result)

    service = AuditQueryService(session, org_id)
    with pytest.raises(ValueError, match="between 1 and 720"):
        await service.get_summary(hours=0)

    with patch(
        "app.services.audit_query_service.record_audit",
        new_callable=AsyncMock,
    ) as audit_mock:
        content, media_type, filename, row_count = await service.export_logs(
            fmt="csv",
            exported_by_user_id=exporter_id,
            ip_address="198.51.100.4",
        )

    assert row_count == 1
    assert media_type == "text/csv; charset=utf-8"
    assert filename == f"audit-logs-{org_id}.csv"
    assert b"task.created" in content
    audit_mock.assert_awaited_once()
    kwargs = audit_mock.await_args.kwargs
    assert kwargs["action"] == "audit.exported"
    assert kwargs["resource_type"] == "audit_log"
    assert kwargs["data"]["format"] == "csv"
    assert kwargs["data"]["row_count"] == 1


@pytest.mark.asyncio
async def test_audit_query_service_summary_aggregation_and_list_bounds() -> None:
    org_id = uuid.uuid4()
    total_res = MagicMock()
    total_res.scalar_one.return_value = 3
    by_action_res = MagicMock()
    by_action_res.all.return_value = [("task.created", 2), ("audit.exported", 1)]
    by_res_res = MagicMock()
    by_res_res.all.return_value = [("task", 2), ("audit_log", 1)]
    by_actor_res = MagicMock()
    by_actor_res.all.return_value = [("user", 3)]

    session = MagicMock()
    session.execute = AsyncMock(
        side_effect=[total_res, by_action_res, by_res_res, by_actor_res]
    )
    service = AuditQueryService(session, org_id)

    with pytest.raises(ValueError, match="between 1 and 720"):
        await service.get_summary(hours=721)

    summary = await service.get_summary(hours=24)
    assert summary["window_hours"] == 24
    assert summary["total_events"] == 3
    assert summary["by_action"] == {"task.created": 2, "audit.exported": 1}
    assert summary["by_resource_type"] == {"task": 2, "audit_log": 1}
    assert summary["by_actor_type"] == {"user": 3}

    sample = _sample_log(org_id=org_id)
    count_res = MagicMock()
    count_res.scalar_one.return_value = 1
    rows_res = MagicMock()
    rows_res.scalars.return_value = [sample]
    session.execute = AsyncMock(side_effect=[count_res, rows_res])

    items, total = await service.list_logs(limit=999, offset=-5)
    assert total == 1
    assert items == [sample]
    # Second execute is the SELECT ... OFFSET 0 LIMIT 200 statement
    compiled_sql = str(session.execute.await_args_list[1].args[0])
    assert "LIMIT" in compiled_sql.upper()


def test_digest_config_update_validation_enforces_strict_bool_and_channels() -> None:
    # Empty channels when enabled=True -> ValidationError (HTTP 422)
    with pytest.raises(ValidationError, match="channel"):
        DigestConfigUpdate(enabled=True, frequency="daily", channels=[])

    # Non-bool enabled rejected via StrictBool
    with pytest.raises(ValidationError):
        DigestConfigUpdate(
            enabled="true",  # type: ignore[arg-type]
            frequency="daily",
            channels=["in_app"],
        )

    # Disabled with empty channels is valid
    disabled = DigestConfigUpdate(enabled=False, frequency="weekly", channels=[])
    assert disabled.enabled is False
    assert disabled.channels == []

    # Channels deduplicated preserving order
    deduped = DigestConfigUpdate(
        enabled=True,
        frequency="daily",
        channels=["slack", "in_app", "slack"],
    )
    assert deduped.channels == ["slack", "in_app"]


@pytest.mark.asyncio
async def test_update_digest_config_reassigns_top_level_dict_and_audits() -> None:
    org_id = uuid.uuid4()
    user_id = uuid.uuid4()
    initial_settings = {
        "quotas": {"max_active_workflows": 25},
        "digest": {
            "enabled": False,
            "frequency": "daily",
            "channels": ["in_app"],
            "last_sent_at": "2026-12-10T10:00:00+00:00",
        },
    }
    org = SimpleNamespace(id=org_id, settings=initial_settings)

    session = MagicMock()
    session.get = AsyncMock(return_value=org)
    session.flush = AsyncMock()
    context = TenantContext(
        user_id=user_id,
        org_id=org_id,
        role="ADMIN",
        session=session,
    )

    payload = DigestConfigUpdate(
        enabled=True,
        frequency="weekly",
        channels=["email", "slack"],
    )

    with patch("app.api.v1.orgs.record_audit", new_callable=AsyncMock) as audit_mock:
        updated = await update_digest_config(payload=payload, context=context)

    # Top-level dict must be replaced (INC-011) and preserve unrelated settings + last_sent_at
    assert org.settings is not initial_settings
    assert org.settings["quotas"] == {"max_active_workflows": 25}
    assert org.settings["digest"]["last_sent_at"] == "2026-12-10T10:00:00+00:00"
    assert updated.enabled is True
    assert updated.frequency == "weekly"
    assert updated.channels == ["email", "slack"]
    assert updated.last_sent_at == "2026-12-10T10:00:00+00:00"

    audit_mock.assert_awaited_once()
    assert audit_mock.await_args.kwargs["action"] == "digest.config_updated"
    assert audit_mock.await_args.kwargs["resource_type"] == "organization"
    assert audit_mock.await_args.kwargs["resource_id"] == org_id

    read_back = await get_digest_config(context=context)
    assert read_back == updated
