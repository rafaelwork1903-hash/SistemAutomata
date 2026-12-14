"""Webhook DLQ — durable retries for failed inbound webhook processing.

Failed webhook events are persisted in ``webhook_deliveries`` (RLS-scoped)
and replayed with exponential backoff (60s base, doubling per attempt,
capped at 1h). After ``max_attempts`` failed attempts a delivery lands in
``dead_letter`` and OWNER/ADMIN users get notified.

RLS contract (INC-004): every query here runs inside a tenant-bound session
(``set_rls_org`` applied by the caller or ``tenant_session``) AND filters
explicitly by ``org_id`` (defense in depth).
"""

from __future__ import annotations

import inspect
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    ActorType,
    Membership,
    Organization,
    WebhookDelivery,
    WebhookDeliveryStatus,
)
from app.db.session import SessionLocal, tenant_session
from app.services.audit_service import record_audit
from app.services.notification_router import NotificationRouter

logger = logging.getLogger(__name__)

BASE_RETRY_DELAY_SECONDS = 60
MAX_RETRY_DELAY_SECONDS = 3600

RetryProcessor = Callable[[WebhookDelivery], Awaitable[None]]
ProcessorFactory = Callable[[AsyncSession, str], RetryProcessor]


def next_retry_delay(attempts: int) -> int:
    """Exponential backoff in seconds: 60 * 2**(attempts-1), capped at 3600."""
    positive = max(int(attempts), 1)
    return min(BASE_RETRY_DELAY_SECONDS * 2 ** (positive - 1), MAX_RETRY_DELAY_SECONDS)


class WebhookDeliveryNotFound(LookupError):
    """Raised when a delivery does not exist in the caller's organization."""


class WebhookDLQService:
    """Tenant-scoped dead-letter queue operations."""

    def __init__(self, session: AsyncSession, org_id: str | uuid.UUID):
        self.session = session
        self.org_id = uuid.UUID(str(org_id))

    # ------------------------------------------------------------------ api

    async def enqueue_failed(
        self,
        provider: str,
        event_type: str,
        endpoint_path: str,
        payload: dict[str, Any] | None,
        error: str | Exception | None,
        headers: dict[str, str] | None = None,
        max_attempts: int = 5,
    ) -> WebhookDelivery:
        """Persist a failed webhook event for later retry (first attempt)."""
        now = datetime.now(UTC)
        delivery = WebhookDelivery(
            org_id=self.org_id,
            provider=str(provider),
            event_type=str(event_type or ""),
            endpoint_path=str(endpoint_path or ""),
            headers=dict(headers or {}),
            payload=dict(payload or {}),
            status=WebhookDeliveryStatus.PENDING.value,
            attempts=1,
            max_attempts=max(int(max_attempts), 1),
            next_retry_at=now + timedelta(seconds=next_retry_delay(1)),
            last_error=str(error)[:500] if error else None,
        )
        self.session.add(delivery)
        await self.session.flush()
        return delivery

    async def list_deliveries(
        self,
        status: str | None = None,
        provider: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[WebhookDelivery], int]:
        """List deliveries of this org, newest first (explicit org filter)."""
        conditions = [WebhookDelivery.org_id == self.org_id]
        if status:
            conditions.append(WebhookDelivery.status == status)
        if provider:
            conditions.append(WebhookDelivery.provider == provider)
        total = (
            await self.session.execute(
                select(func.count()).select_from(WebhookDelivery).where(*conditions)
            )
        ).scalar_one()
        result = await self.session.execute(
            select(WebhookDelivery)
            .where(*conditions)
            .order_by(WebhookDelivery.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        return list(result.scalars()), int(total)

    async def retry_delivery(
        self,
        delivery_id: str | uuid.UUID,
        processor: RetryProcessor,
        *,
        actor_user_id: str | uuid.UUID | None = None,
    ) -> WebhookDelivery:
        """Re-execute a delivery once via ``processor`` and record the outcome.

        Success marks ``succeeded`` (+ ``processed_at``). Failure increments
        ``attempts``; reaching ``max_attempts`` transitions to ``dead_letter``
        and notifies OWNER/ADMIN users.
        """
        delivery = await self.session.get(WebhookDelivery, uuid.UUID(str(delivery_id)))
        if delivery is None or delivery.org_id != self.org_id:
            raise WebhookDeliveryNotFound(f"Delivery {delivery_id} not found")

        now = datetime.now(UTC)
        try:
            await processor(delivery)
        except Exception as exc:  # noqa: BLE001 - failures are the point here
            delivery.attempts += 1
            delivery.last_error = str(exc)[:500]
            delivery.next_retry_at = now + timedelta(
                seconds=next_retry_delay(delivery.attempts)
            )
            if delivery.attempts >= delivery.max_attempts:
                delivery.status = WebhookDeliveryStatus.DEAD_LETTER.value
                action = "webhook.dlq.dead_letter"
                await self._notify_dead_letter(delivery)
            else:
                delivery.status = WebhookDeliveryStatus.RETRYING.value
                action = "webhook.dlq.retry_failed"
        else:
            delivery.status = WebhookDeliveryStatus.SUCCEEDED.value
            delivery.processed_at = now
            delivery.last_error = None
            delivery.next_retry_at = None
            action = "webhook.dlq.retried"

        await record_audit(
            self.session,
            org_id=self.org_id,
            actor_user_id=actor_user_id,
            actor_type=ActorType.USER.value if actor_user_id else ActorType.SYSTEM.value,
            action=action,
            resource_type="webhook_delivery",
            resource_id=delivery.id,
            data={
                "provider": delivery.provider,
                "event_type": delivery.event_type,
                "attempts": delivery.attempts,
                "status": delivery.status,
            },
        )
        await self.session.flush()
        return delivery

    async def discard_delivery(
        self,
        delivery_id: str | uuid.UUID,
        *,
        actor_user_id: str | uuid.UUID | None = None,
    ) -> None:
        """Drop a delivery from the queue (manual discard of dead events)."""
        delivery = await self.session.get(WebhookDelivery, uuid.UUID(str(delivery_id)))
        if delivery is None or delivery.org_id != self.org_id:
            raise WebhookDeliveryNotFound(f"Delivery {delivery_id} not found")
        await record_audit(
            self.session,
            org_id=self.org_id,
            actor_user_id=actor_user_id,
            actor_type=ActorType.USER.value if actor_user_id else ActorType.SYSTEM.value,
            action="webhook.dlq.discarded",
            resource_type="webhook_delivery",
            resource_id=delivery.id,
            data={
                "provider": delivery.provider,
                "event_type": delivery.event_type,
                "status": delivery.status,
            },
        )
        await self.session.delete(delivery)
        await self.session.flush()

    # -------------------------------------------------------------- sweeps

    @staticmethod
    async def process_due_retries(
        processor_factory: ProcessorFactory,
        *,
        limit_per_org: int = 25,
    ) -> dict[str, int]:
        """Retry every due delivery across all active organizations.

        ``processor_factory(session, org_id)`` builds the replay callable for
        one tenant session (sync or async factory both accepted).
        """
        async with SessionLocal() as session:
            result = await session.execute(
                select(Organization.id).where(Organization.is_active.is_(True))
            )
            org_ids = [str(row) for row in result.scalars()]

        totals = {
            "organizations": len(org_ids),
            "retried": 0,
            "succeeded": 0,
            "failed": 0,
            "dead_lettered": 0,
        }
        for org_id in org_ids:
            try:
                counts = await WebhookDLQService.process_due_retries_org(
                    org_id, processor_factory, limit_per_org=limit_per_org
                )
            except Exception:
                logger.exception("DLQ sweep failed for org %s", org_id)
                continue
            for key in ("retried", "succeeded", "failed", "dead_lettered"):
                totals[key] += counts[key]
        return totals

    @staticmethod
    async def process_due_retries_org(
        org_id: str | uuid.UUID,
        processor_factory: ProcessorFactory,
        *,
        limit_per_org: int = 25,
    ) -> dict[str, int]:
        """Retry due deliveries of a single organization (tenant session)."""
        org_key = str(org_id)
        now = datetime.now(UTC)
        counters = {"retried": 0, "succeeded": 0, "failed": 0, "dead_lettered": 0}
        async with tenant_session(org_key) as session:
            factory_result = processor_factory(session, org_key)
            processor = (
                await factory_result if inspect.isawaitable(factory_result) else factory_result
            )
            service = WebhookDLQService(session, org_key)
            result = await session.execute(
                select(WebhookDelivery)
                .where(
                    WebhookDelivery.org_id == uuid.UUID(org_key),
                    WebhookDelivery.status.in_(
                        [
                            WebhookDeliveryStatus.PENDING.value,
                            WebhookDeliveryStatus.RETRYING.value,
                        ]
                    ),
                    WebhookDelivery.next_retry_at.is_not(None),
                    WebhookDelivery.next_retry_at <= now,
                )
                .order_by(WebhookDelivery.next_retry_at.asc())
                .limit(limit_per_org)
            )
            before = {d.id: (d.status, d.attempts) for d in result.scalars()}
            for delivery_id, (old_status, old_attempts) in before.items():
                counters["retried"] += 1
                delivery = await service.retry_delivery(delivery_id, processor)
                if delivery.status == WebhookDeliveryStatus.SUCCEEDED.value:
                    counters["succeeded"] += 1
                elif delivery.status == WebhookDeliveryStatus.DEAD_LETTER.value:
                    counters["dead_lettered"] += 1
                    if old_status != WebhookDeliveryStatus.DEAD_LETTER.value:
                        pass  # first transition already counted above
                else:
                    counters["failed"] += 1
                _ = old_attempts
        return counters

    # ------------------------------------------------------------ internal

    async def _notify_dead_letter(self, delivery: WebhookDelivery) -> None:
        """Alert OWNER/ADMIN users that a webhook event exhausted its retries."""
        result = await self.session.execute(
            select(Membership.user_id).where(
                Membership.org_id == self.org_id,
                Membership.role.in_(["OWNER", "ADMIN"]),
            )
        )
        recipients = [str(row) for row in result.scalars()]
        if not recipients:
            return
        router = NotificationRouter(self.session, self.org_id)
        for user_id in recipients:
            await router.dispatch(
                user_id=user_id,
                title="🚨 Webhook en dead-letter",
                body=(
                    f"{delivery.provider} / {delivery.event_type} agotó "
                    f"{delivery.max_attempts} reintentos: {delivery.last_error or 'sin detalle'}"
                ),
                category="webhook_dlq",
                data={
                    "delivery_id": str(delivery.id),
                    "provider": delivery.provider,
                    "event_type": delivery.event_type,
                },
                channels=["in_app"],
            )


__all__ = [
    "BASE_RETRY_DELAY_SECONDS",
    "MAX_RETRY_DELAY_SECONDS",
    "WebhookDLQService",
    "WebhookDeliveryNotFound",
    "next_retry_delay",
]
