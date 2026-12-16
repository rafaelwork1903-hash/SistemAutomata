"""Fase 3E unit tests: quiet hours, mobile push deactivation, audit retention & ARQ cron."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from arq.cron import calculate_next
from arq.worker import create_worker
from pydantic import ValidationError

from app.api.deps import TenantContext
from app.api.v1.audit import update_audit_retention
from app.connectors.mobile_push import MobilePushConnector, mask_push_token
from app.db.models import MobilePushDevice, NotificationPreference, Organization, User
from app.schemas.audit import AuditRetentionUpdate
from app.schemas.notification import MobilePushDeviceCreate, NotificationPreferenceUpdate
from app.services.audit_query_service import AuditQueryService, validate_retention_days
from app.services.notification_router import NotificationRouter, is_quiet_hours_active
from app.workers.arq_worker import WorkerSettings


def _pref(
    *,
    enabled: bool = True,
    start: str = "22:00",
    end: str = "08:00",
    timezone: str = "UTC",
    bypass_critical_hitl: bool = True,
    channels_enabled: dict[str, bool] | None = None,
) -> NotificationPreference:
    return NotificationPreference(
        org_id=uuid.uuid4(),
        user_id=uuid.uuid4(),
        channels_enabled=channels_enabled
        or {"in_app": True, "email": True, "slack": True, "push": True},
        quiet_hours_enabled=enabled,
        quiet_start=start,
        quiet_end=end,
        timezone=timezone,
        bypass_critical_hitl=bypass_critical_hitl,
    )


def test_quiet_hours_midnight_wrap_and_timezone_conversion() -> None:
    # America/Mexico_City is UTC-6 permanently (no DST).
    pref = _pref(enabled=True, start="22:00", end="08:00", timezone="America/Mexico_City")

    # 04:30 UTC == 22:30 Mexico_City -> inside 22:00 -> 08:00
    assert is_quiet_hours_active(pref, now=datetime(2026, 12, 16, 4, 30, tzinfo=UTC)) is True
    # 13:45 UTC == 07:45 Mexico_City -> inside 22:00 -> 08:00
    assert is_quiet_hours_active(pref, now=datetime(2026, 12, 16, 13, 45, tzinfo=UTC)) is True
    # 14:00 UTC == 08:00 Mexico_City -> end boundary is exclusive -> outside
    assert is_quiet_hours_active(pref, now=datetime(2026, 12, 16, 14, 0, tzinfo=UTC)) is False
    # 20:00 UTC == 14:00 Mexico_City -> outside
    assert is_quiet_hours_active(pref, now=datetime(2026, 12, 16, 20, 0, tzinfo=UTC)) is False

    # Same-day window (09:00 -> 17:00 UTC)
    daytime_pref = _pref(enabled=True, start="09:00", end="17:00", timezone="UTC")
    assert (
        is_quiet_hours_active(daytime_pref, now=datetime(2026, 12, 16, 12, 0, tzinfo=UTC)) is True
    )
    assert (
        is_quiet_hours_active(daytime_pref, now=datetime(2026, 12, 16, 20, 0, tzinfo=UTC)) is False
    )

    # Disabled toggle -> always False
    disabled = _pref(enabled=False, start="00:00", end="23:59", timezone="UTC")
    assert is_quiet_hours_active(disabled, now=datetime(2026, 12, 16, 12, 0, tzinfo=UTC)) is False


def test_notification_preference_schema_rejects_invalid_inputs() -> None:
    valid = NotificationPreferenceUpdate(
        channels_enabled={"in_app": True, "email": False, "slack": True, "push": True},
        quiet_hours_enabled=True,
        quiet_start="22:30",
        quiet_end="07:15",
        timezone="America/Mexico_City",
        bypass_critical_hitl=True,
    )
    assert valid.channels_enabled["email"] is False
    assert valid.timezone == "America/Mexico_City"

    for bad_kwargs in (
        {"quiet_start": "25:00"},
        {"quiet_end": "8:00"},
        {"timezone": "Mars/Olympus"},
        {"quiet_hours_enabled": "true"},
        {"channels_enabled": {"in_app": 1}},
        {"channels_enabled": {"sms": True}},
    ):
        with pytest.raises(ValidationError):
            NotificationPreferenceUpdate(**bad_kwargs)  # type: ignore[arg-type]

    with pytest.raises(ValidationError):
        MobilePushDeviceCreate(platform="expo", token="has space inside")


async def test_mobile_push_connector_masks_tokens_and_flags_invalid_expo_and_fcm(caplog) -> None:
    expo_secret = "ExponentPushToken[secret-unit-token-9988]"
    expo_valid = "ExponentPushToken[valid-unit-token-1122]"

    def handler(request: httpx.Request) -> httpx.Response:
        if "exp.host" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "data": [
                        {"status": "ok", "id": "receipt-1"},
                        {
                            "status": "error",
                            "message": "Device not registered",
                            "details": {"error": "DeviceNotRegistered"},
                        },
                    ]
                },
            )
        return httpx.Response(
            200,
            json={
                "results": [
                    {"message_id": "fcm-msg-1"},
                    {"error": "NotRegistered"},
                ]
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        connector = MobilePushConnector(fcm_server_key="fcm-test-key", client=client)
        with caplog.at_level(logging.INFO):
            expo_summary = await connector.send_expo(
                [expo_valid, expo_secret],
                title="Test",
                body="Hola",
            )
            fcm_summary = await connector.send_fcm(
                ["fcm-ok-12345678", "fcm-dead-token-9999"],
                title="Test",
                body="Hola",
            )

    assert expo_summary.sent == 1
    assert expo_summary.failed == 1
    assert expo_summary.invalid_tokens == [expo_secret]
    assert fcm_summary.sent == 1
    assert fcm_summary.invalid_tokens == ["fcm-dead-token-9999"]
    assert expo_secret not in caplog.text
    assert "fcm-dead-token-9999" not in caplog.text
    assert mask_push_token(expo_secret) not in (expo_secret,)
    assert "secret-unit" not in mask_push_token(expo_secret)


async def test_notification_router_quiet_hours_and_hitl_bypass_and_token_deactivation() -> None:
    org_id = uuid.uuid4()
    user_id = uuid.uuid4()
    user = User(
        id=user_id,
        email="ops@acme.example",
        password_hash="x",
        full_name="Ops User",
        is_active=True,
    )
    pref = _pref(
        enabled=True,
        start="22:00",
        end="08:00",
        timezone="UTC",
        bypass_critical_hitl=True,
        channels_enabled={"in_app": True, "email": False, "slack": True, "push": True},
    )
    pref.org_id = org_id
    pref.user_id = user_id

    session = AsyncMock()
    session.get = AsyncMock(return_value=user)
    session.add = MagicMock()
    session.flush = AsyncMock()

    router = NotificationRouter(session, org_id)
    with (
        patch.object(router, "_load_preference", AsyncMock(return_value=pref)),
        patch.object(router, "_slack", AsyncMock(return_value=None)) as mock_slack,
        patch.object(router, "_push", AsyncMock(return_value=None)) as mock_push,
    ):
        # 1) Normal notification at 23:00 UTC -> external suppressed, email disabled, in_app kept
        res_quiet = await router.dispatch(
            user_id=user_id,
            title="Digest",
            body="Contenido",
            category="general",
            channels=["in_app", "email", "slack", "push"],
            now=datetime(2026, 12, 16, 23, 0, tzinfo=UTC),
        )
        by_ch = {r.channel: r for r in res_quiet}
        assert by_ch["in_app"].ok is True
        assert by_ch["in_app"].detail == "quiet_hours_active"
        assert by_ch["email"].ok is False and by_ch["email"].detail == "channel_disabled"
        assert by_ch["slack"].ok is False and by_ch["slack"].detail == "quiet_hours_active"
        assert by_ch["push"].ok is False and by_ch["push"].detail == "quiet_hours_active"
        assert mock_slack.await_count == 0
        assert mock_push.await_count == 0

        # 2) Critical HITL approval bypasses quiet hours for enabled channels
        res_hitl = await router.dispatch(
            user_id=user_id,
            title="Aprobación requerida",
            body="Odoo write",
            category="approval",
            channels=["in_app", "email", "slack", "push"],
            now=datetime(2026, 12, 16, 23, 0, tzinfo=UTC),
        )
        hitl_by_ch = {r.channel: r for r in res_hitl}
        assert hitl_by_ch["in_app"].ok is True
        assert hitl_by_ch["in_app"].detail is None
        assert hitl_by_ch["email"].detail == "channel_disabled"
        assert hitl_by_ch["slack"].ok is True
        assert hitl_by_ch["push"].ok is True
        assert mock_slack.await_count == 1
        assert mock_push.await_count == 1


async def test_notification_router_deactivates_invalid_mobile_push_token() -> None:
    org_id = uuid.uuid4()
    user_id = uuid.uuid4()
    user = User(
        id=user_id,
        email="ops@acme.example",
        password_hash="x",
        full_name="Ops User",
        is_active=True,
    )
    dead_token = "ExponentPushToken[dead-device-123456]"
    device = MobilePushDevice(
        id=uuid.uuid4(),
        org_id=org_id,
        user_id=user_id,
        platform="expo",
        token=dead_token,
        is_active=True,
    )

    web_result = MagicMock()
    web_result.scalars.return_value = []
    mobile_result = MagicMock()
    mobile_result.scalars.return_value = [device]

    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[web_result, mobile_result, MagicMock()])

    def expo_410_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": [
                    {
                        "status": "error",
                        "message": "Device not registered",
                        "details": {"error": "DeviceNotRegistered"},
                    }
                ]
            },
        )

    router = NotificationRouter(session, org_id)
    with patch("app.services.notification_router.MobilePushConnector") as cls_mock:
        transport = httpx.MockTransport(expo_410_handler)
        client = httpx.AsyncClient(transport=transport)
        cls_mock.return_value = MobilePushConnector(client=client)
        detail = await router._push(user, "Test", "Body", {})
        await client.aclose()

    assert detail is not None
    # Verify UPDATE mobile_push_devices SET is_active=false was executed
    assert session.execute.await_count == 3
    stmt_sql = str(session.execute.await_args_list[2].args[0])
    assert "UPDATE mobile_push_devices" in stmt_sql
    assert "is_active" in stmt_sql


def test_audit_retention_validation_rejects_short_windows_and_booleans() -> None:
    assert AuditRetentionUpdate(retention_days=0).retention_days == 0
    assert AuditRetentionUpdate(retention_days=30).retention_days == 30
    assert AuditRetentionUpdate(retention_days=3650).retention_days == 3650

    for bad in (-1, 1, 15, 29, 3651, True, False, "90", 90.5):
        with pytest.raises((ValidationError, ValueError)):
            AuditRetentionUpdate(retention_days=bad)  # type: ignore[arg-type]

    with pytest.raises(ValueError):
        validate_retention_days(True)  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        validate_retention_days(29)


async def test_update_audit_retention_replaces_top_level_settings_and_logs_audit() -> None:
    org_id = uuid.uuid4()
    user_id = uuid.uuid4()
    initial_settings = {"quotas": {"max_active_workflows": 50}}
    org = Organization(id=org_id, name="Acme", slug="acme", settings=initial_settings)

    session = AsyncMock()
    session.get = AsyncMock(return_value=org)
    session.flush = AsyncMock()
    ctx = TenantContext(
        session=session,
        org_id=org_id,
        user_id=user_id,
        role="ADMIN",
        email="admin@acme.example",
    )

    with patch("app.api.v1.audit.record_audit", new_callable=AsyncMock) as audit_mock:
        result = await update_audit_retention(AuditRetentionUpdate(retention_days=180), ctx)

    assert result.retention_days == 180
    assert result.auto_purge_enabled is True
    # INC-011: top-level dict replaced instead of mutating in place
    assert org.settings is not initial_settings
    assert org.settings["quotas"] == {"max_active_workflows": 50}
    assert org.settings["audit_retention"] == {"retention_days": 180}
    audit_mock.assert_awaited_once()
    assert audit_mock.await_args.kwargs["action"] == "audit.retention_updated"


async def test_purge_expired_logs_deletes_and_records_audit_when_rows_removed() -> None:
    org_id = uuid.uuid4()
    session = AsyncMock()
    session.flush = AsyncMock()
    del_res = SimpleNamespace(rowcount=4)
    session.execute = AsyncMock(return_value=del_res)

    svc = AuditQueryService(session, org_id)
    assert await svc.purge_expired_logs(0) == 0
    assert session.execute.await_count == 0

    with patch(
        "app.services.audit_query_service.record_audit", new_callable=AsyncMock
    ) as audit_mock:
        deleted = await svc.purge_expired_logs(
            90, now=datetime(2026, 12, 16, 12, 0, tzinfo=UTC)
        )

    assert deleted == 4
    audit_mock.assert_awaited_once()
    assert audit_mock.await_args.kwargs["action"] == "audit.purged"
    assert audit_mock.await_args.kwargs["data"]["deleted_count"] == 4
    assert audit_mock.await_args.kwargs["data"]["retention_days"] == 90


def test_worker_settings_registers_audit_retention_sweep_and_calculates_next() -> None:
    # INC-012: validate both ARQ worker instantiation and cron schedule calculation
    with patch("arq.worker.create_pool", new_callable=AsyncMock):
        worker = create_worker(WorkerSettings, redis_pool=MagicMock())

    assert "audit_retention_sweep" in worker.functions
    cron_jobs = [
        job for job in WorkerSettings.cron_jobs if job.name == "cron:audit_retention_sweep"
    ]
    assert len(cron_jobs) == 1
    job = cron_jobs[0]
    next_run = calculate_next(
        minute=job.minute,
        hour=job.hour,
        day=job.day,
        weekday=job.weekday,
        month=job.month,
        second=job.second,
        dt=datetime(2026, 12, 16, 1, 0, tzinfo=UTC),
    )
    assert next_run is not None
    assert next_run.hour == 3
    assert next_run.minute == 15


async def test_approvals_notifier_preserves_approval_category_and_channels_on_hitl() -> None:
    from app.api.v1.approvals import _notifier

    org_id = uuid.uuid4()
    user_id = uuid.uuid4()
    ctx = TenantContext(
        session=AsyncMock(),
        org_id=org_id,
        user_id=user_id,
        role="ADMIN",
        email="admin@acme.example",
    )
    notify = _notifier(ctx)

    with patch("app.api.v1.approvals.NotificationRouter") as router_cls:
        instance = router_cls.return_value
        instance.dispatch = AsyncMock(return_value=[])
        await notify(
            "approval_requested",
            {
                "org_id": str(org_id),
                "user_id": str(user_id),
                "approval_title": "Odoo write",
            },
        )
        await notify(
            "run_finished",
            {"org_id": str(org_id), "user_id": str(user_id), "summary": "Done"},
        )

    assert instance.dispatch.await_count == 2
    first_call = instance.dispatch.await_args_list[0].kwargs
    assert first_call["category"] == "approval"
    assert first_call["channels"] == ["in_app", "push", "slack", "email"]
    second_call = instance.dispatch.await_args_list[1].kwargs
    assert second_call["category"] == "agent"
    assert second_call["channels"] == ["in_app"]
