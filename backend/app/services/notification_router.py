"""Notification router — multichannel fan-out (in-app, email, Slack, push).

Dispatch happens inside the caller's session/transaction. Every channel
fails independently: one broken integration never blocks the others.
"""

import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors import ConnectorContext, ConnectorError, MobilePushConnector
from app.connectors.webpush import WebPushConnector
from app.core.crypto import decrypt_secret, extract_access_token
from app.db.models import (
    DEFAULT_CHANNELS_ENABLED,
    Channel,
    DeliveryStatus,
    Integration,
    MobilePushDevice,
    Notification,
    NotificationPreference,
    PushSubscription,
    User,
)

logger = logging.getLogger(__name__)

_HHMM_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")


@dataclass(slots=True)
class DispatchResult:
    channel: str
    ok: bool
    detail: str | None = None


def parse_hhmm(value: str) -> tuple[int, int]:
    """Validate and parse an ``HH:MM`` 24-hour string into ``(hour, minute)``."""
    cleaned = (value or "").strip()
    if not _HHMM_RE.match(cleaned):
        raise ValueError(f"Invalid quiet-hours time {value!r}; expected HH:MM (00:00..23:59)")
    hour_s, minute_s = cleaned.split(":", 1)
    return int(hour_s), int(minute_s)


def normalize_channels_enabled(raw: dict[str, Any] | None) -> dict[str, bool]:
    """Merge persisted channel toggles with safe defaults."""
    merged = dict(DEFAULT_CHANNELS_ENABLED)
    if isinstance(raw, dict):
        for key in DEFAULT_CHANNELS_ENABLED:
            if key in raw:
                merged[key] = bool(raw[key])
    return merged


def is_quiet_hours_active(
    pref: NotificationPreference | None,
    *,
    now: datetime | None = None,
) -> bool:
    """Evaluate whether ``now`` falls inside the preference quiet window.

    Supports both same-day windows (e.g. ``13:00 -> 15:00``) and overnight
    windows crossing midnight (e.g. ``22:00 -> 08:00``) in ``pref.timezone``.
    """
    if pref is None or not pref.quiet_hours_enabled:
        return False

    try:
        tz = ZoneInfo(pref.timezone or "UTC")
    except ZoneInfoNotFoundError:
        tz = UTC

    utc_now = now or datetime.now(UTC)
    if utc_now.tzinfo is None:
        utc_now = utc_now.replace(tzinfo=UTC)
    local_now = utc_now.astimezone(tz)

    start_h, start_m = parse_hhmm(pref.quiet_start)
    end_h, end_m = parse_hhmm(pref.quiet_end)
    start_minutes = start_h * 60 + start_m
    end_minutes = end_h * 60 + end_m
    current_minutes = local_now.hour * 60 + local_now.minute

    if start_minutes == end_minutes:
        return False
    if start_minutes < end_minutes:
        return start_minutes <= current_minutes < end_minutes
    return current_minutes >= start_minutes or current_minutes < end_minutes


class NotificationRouter:
    def __init__(self, session: AsyncSession, org_id: str | uuid.UUID):
        self.session = session
        self.org_id = str(org_id)

    # ------------------------------------------------------------------ api

    async def _load_preference(self, user_id: uuid.UUID) -> NotificationPreference | None:
        result = await self.session.execute(
            select(NotificationPreference).where(
                NotificationPreference.org_id == uuid.UUID(self.org_id),
                NotificationPreference.user_id == user_id,
            )
        )
        return result.scalar_one_or_none()

    async def dispatch(
        self,
        *,
        user_id: str | uuid.UUID,
        title: str,
        body: str | None = None,
        category: str = "general",
        data: dict[str, Any] | None = None,
        task_id: str | uuid.UUID | None = None,
        channels: list[str] | None = None,
        now: datetime | None = None,
    ) -> list[DispatchResult]:
        """Fan a notification out to the requested channels, honoring preferences."""
        requested = [c for c in (channels or [Channel.IN_APP.value]) if c]
        user = await self.session.get(User, uuid.UUID(str(user_id)))
        if user is None:
            return [DispatchResult(channel=c, ok=False, detail="user_not_found") for c in requested]

        pref = await self._load_preference(user.id)
        channels_enabled = normalize_channels_enabled(pref.channels_enabled if pref else None)
        quiet_active = is_quiet_hours_active(pref, now=now)
        bypass_quiet = bool(pref.bypass_critical_hitl) if pref is not None else True
        suppress_external = quiet_active and not (category == "approval" and bypass_quiet)

        results: list[DispatchResult] = []
        for channel in requested:
            try:
                if channel == Channel.IN_APP.value:
                    if not channels_enabled.get(Channel.IN_APP.value, True):
                        results.append(
                            DispatchResult(channel=channel, ok=False, detail="channel_disabled")
                        )
                        continue
                    await self._in_app(user, title, body, category, data or {}, task_id)
                    results.append(
                        DispatchResult(
                            channel=channel,
                            ok=True,
                            detail="quiet_hours_active" if suppress_external else None,
                        )
                    )
                elif channel in (Channel.EMAIL.value, Channel.SLACK.value, Channel.PUSH.value):
                    if not channels_enabled.get(channel, True):
                        results.append(
                            DispatchResult(channel=channel, ok=False, detail="channel_disabled")
                        )
                        continue
                    if suppress_external:
                        results.append(
                            DispatchResult(channel=channel, ok=False, detail="quiet_hours_active")
                        )
                        continue
                    if channel == Channel.EMAIL.value:
                        detail = await self._email(user, title, body or "")
                    elif channel == Channel.SLACK.value:
                        detail = await self._slack(user, title, body or "", data or {})
                    else:
                        detail = await self._push(user, title, body or "", data or {})
                    results.append(
                        DispatchResult(channel=channel, ok=detail is None, detail=detail)
                    )
                else:
                    results.append(
                        DispatchResult(channel=channel, ok=False, detail="unknown_channel")
                    )
            except ConnectorError as exc:
                logger.warning("Notification channel %s failed: %s", channel, exc)
                results.append(DispatchResult(channel=channel, ok=False, detail=str(exc)))
            except Exception as exc:
                logger.exception("Unexpected notification failure on %s", channel)
                results.append(DispatchResult(channel=channel, ok=False, detail=str(exc)))
        return results

    # ------------------------------------------------------------ channels

    async def _in_app(
        self,
        user: User,
        title: str,
        body: str | None,
        category: str,
        data: dict[str, Any],
        task_id: str | uuid.UUID | None,
    ) -> Notification:
        notification = Notification(
            org_id=self.org_id,
            user_id=user.id,
            channel=Channel.IN_APP.value,
            category=category,
            title=title,
            body=body,
            data=data,
            source_task_id=task_id,
            delivery_status=DeliveryStatus.SENT.value,
            sent_at=datetime.now(UTC),
        )
        self.session.add(notification)
        await self.session.flush()
        return notification

    async def _integration(self, provider: str) -> Integration | None:
        result = await self.session.execute(
            select(Integration).where(
                Integration.org_id == uuid.UUID(self.org_id),
                Integration.provider == provider,
                Integration.status == "connected",
            )
        )
        return result.scalar_one_or_none()

    async def _email(self, user: User, title: str, body: str) -> str | None:
        integration = await self._integration("gmail")
        if integration is None:
            return "no gmail integration"
        from app.connectors import get_connector

        context = ConnectorContext(
            org_id=self.org_id,
            provider="gmail",
            config=integration.config or {},
            secret_envelope=integration.secret_envelope,
        )
        connector = get_connector("gmail", context)
        try:
            result = await connector.send_message(
                to=user.email,
                subject=title,
                body=body,
            )
            return None if result.ok else f"gmail: {result.error}"
        finally:
            await connector.close()

    async def _slack(self, user: User, title: str, body: str, data: dict[str, Any]) -> str | None:
        integration = await self._integration("slack")
        if integration is None:
            return "no slack integration"
        from app.connectors import get_connector

        channel = data.get("slack_channel") or (integration.config or {}).get("default_channel")
        if not channel:
            return "no slack channel configured"
        context = ConnectorContext(
            org_id=self.org_id,
            provider="slack",
            config=integration.config or {},
            secret_envelope=integration.secret_envelope,
        )
        connector = get_connector("slack", context)
        try:
            result = await connector.post_message(
                channel=str(channel),
                text=f"*{title}*\n{body}".strip(),
            )
            return None if result.ok else f"slack: {result.error}"
        finally:
            await connector.close()

    async def _push(self, user: User, title: str, body: str, data: dict[str, Any]) -> str | None:
        org_uuid = uuid.UUID(self.org_id)
        web_subs_result = await self.session.execute(
            select(PushSubscription).where(
                PushSubscription.org_id == org_uuid,
                PushSubscription.user_id == user.id,
            )
        )
        subscriptions = list(web_subs_result.scalars())

        mobile_result = await self.session.execute(
            select(MobilePushDevice).where(
                MobilePushDevice.org_id == org_uuid,
                MobilePushDevice.user_id == user.id,
                MobilePushDevice.is_active.is_(True),
            )
        )
        mobile_devices = list(mobile_result.scalars())

        if not subscriptions and not mobile_devices:
            return "no push subscriptions"

        errors: list[str] = []
        sent_any = False

        if subscriptions:
            web_connector = WebPushConnector()
            if not (await web_connector.health_check()).ok:
                errors.append("vapid keys not configured")
            else:
                expired: list[uuid.UUID] = []
                for subscription in subscriptions:
                    payload = {
                        "title": title,
                        "body": body,
                        **data,
                    }
                    send = await web_connector.send(
                        {
                            "endpoint": subscription.endpoint,
                            "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
                        },
                        payload,
                    )
                    if send.ok:
                        sent_any = True
                        continue
                    if send.status_code == 410 or send.error == "subscription_expired":
                        expired.append(subscription.id)
                    else:
                        errors.append(send.error or "push_failed")

                if expired:
                    # 410 Gone: the browser uninstalled/unsubscribed — prune the row.
                    await self.session.execute(
                        delete(PushSubscription).where(PushSubscription.id.in_(expired))
                    )

        if mobile_devices:
            mobile_connector = MobilePushConnector()
            summary = await mobile_connector.send_devices(
                mobile_devices,
                title=title,
                body=body,
                data=data,
            )
            if summary.sent > 0:
                sent_any = True
                await self.session.execute(
                    update(MobilePushDevice)
                    .where(
                        MobilePushDevice.org_id == org_uuid,
                        MobilePushDevice.user_id == user.id,
                        MobilePushDevice.token.in_(summary.sent_tokens),
                    )
                    .values(last_seen_at=datetime.now(UTC))
                )
            if summary.invalid_tokens:
                await self.session.execute(
                    update(MobilePushDevice)
                    .where(
                        MobilePushDevice.org_id == org_uuid,
                        MobilePushDevice.user_id == user.id,
                        MobilePushDevice.token.in_(summary.invalid_tokens),
                    )
                    .values(is_active=False)
                )
            if summary.errors:
                errors.extend(summary.errors)

        if sent_any:
            return None
        return "; ".join(errors[:3]) if errors else "push_failed"


def decrypt_integration_secret(org_id: str, envelope: str | None) -> str | None:
    if not envelope:
        return None
    try:
        return extract_access_token(decrypt_secret(org_id, envelope))
    except Exception:  # noqa: BLE001 - never leak vault errors to callers
        return None


__all__ = [
    "DispatchResult",
    "NotificationRouter",
    "decrypt_integration_secret",
    "is_quiet_hours_active",
    "normalize_channels_enabled",
    "parse_hhmm",
]
