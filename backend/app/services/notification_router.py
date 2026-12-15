"""Notification router — multichannel fan-out (in-app, email, Slack, push).

Dispatch happens inside the caller's session/transaction. Every channel
fails independently: one broken integration never blocks the others.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors import ConnectorContext, ConnectorError
from app.connectors.webpush import WebPushConnector
from app.core.crypto import decrypt_secret, extract_access_token
from app.db.models import (
    Channel,
    DeliveryStatus,
    Integration,
    Notification,
    PushSubscription,
    User,
)

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class DispatchResult:
    channel: str
    ok: bool
    detail: str | None = None


class NotificationRouter:
    def __init__(self, session: AsyncSession, org_id: str | uuid.UUID):
        self.session = session
        self.org_id = str(org_id)

    # ------------------------------------------------------------------ api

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
    ) -> list[DispatchResult]:
        """Fan a notification out to the requested channels."""
        requested = [c for c in (channels or [Channel.IN_APP.value]) if c]
        user = await self.session.get(User, uuid.UUID(str(user_id)))
        if user is None:
            return [DispatchResult(channel=c, ok=False, detail="user_not_found") for c in requested]

        results: list[DispatchResult] = []
        for channel in requested:
            try:
                if channel == Channel.IN_APP.value:
                    await self._in_app(user, title, body, category, data or {}, task_id)
                    results.append(DispatchResult(channel=channel, ok=True))
                elif channel == Channel.EMAIL.value:
                    detail = await self._email(user, title, body or "")
                    results.append(DispatchResult(channel=channel, ok=detail is None, detail=detail))
                elif channel == Channel.SLACK.value:
                    detail = await self._slack(user, title, body or "", data or {})
                    results.append(DispatchResult(channel=channel, ok=detail is None, detail=detail))
                elif channel == Channel.PUSH.value:
                    detail = await self._push(user, title, body or "", data or {})
                    results.append(DispatchResult(channel=channel, ok=detail is None, detail=detail))
                else:
                    results.append(DispatchResult(channel=channel, ok=False, detail="unknown_channel"))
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
        result = await self.session.execute(
            select(PushSubscription).where(
                PushSubscription.org_id == uuid.UUID(self.org_id),
                PushSubscription.user_id == user.id,
            )
        )
        subscriptions = list(result.scalars())
        if not subscriptions:
            return "no push subscriptions"

        connector = WebPushConnector()
        if not (await connector.health_check()).ok:
            return "vapid keys not configured"

        errors: list[str] = []
        expired: list[uuid.UUID] = []
        for subscription in subscriptions:
            payload = {
                "title": title,
                "body": body,
                **data,
            }
            send = await connector.send(
                {
                    "endpoint": subscription.endpoint,
                    "keys": {"p256dh": subscription.p256dh, "auth": subscription.auth},
                },
                payload,
            )
            if send.ok:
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
        return None if not errors else "; ".join(errors[:3])


def decrypt_integration_secret(org_id: str, envelope: str | None) -> str | None:
    if not envelope:
        return None
    try:
        return extract_access_token(decrypt_secret(org_id, envelope))
    except Exception:  # noqa: BLE001 - never leak vault errors to callers
        return None


__all__ = ["DispatchResult", "NotificationRouter", "decrypt_integration_secret"]
