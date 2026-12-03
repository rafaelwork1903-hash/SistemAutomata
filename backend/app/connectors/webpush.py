"""Web Push (VAPID) connector built on ``pywebpush``.

``pywebpush`` is synchronous, so sends run in a worker thread. Expired
subscriptions (HTTP 404/410 from the push service) surface as
``error="subscription_expired"`` with status 410 so callers can prune them.
"""

import asyncio
import json
from typing import Any

import httpx
from pywebpush import WebPushException, webpush

from app.connectors.base import (
    ConnectorAuthError,
    ConnectorContext,
    ConnectorError,
    ConnectorResult,
)
from app.core.config import settings

_EXPIRED_STATUS_CODES = (404, 410)


class WebPushConnector:
    """Delivers encrypted Web Push notifications with VAPID server keys."""

    provider = "webpush"

    def __init__(self, context: ConnectorContext | None = None, client: httpx.AsyncClient | None = None):
        config = context.config if context is not None else {}
        self.public_key = str(config.get("vapid_public_key") or settings.vapid_public_key)
        self.private_key = str(config.get("vapid_private_key") or settings.vapid_private_key)
        self.subject = str(config.get("vapid_subject") or settings.vapid_subject)
        self._client = client  # kept for factory symmetry; pywebpush manages its own transport

    @property
    def configured(self) -> bool:
        """Whether every VAPID setting required to sign pushes is present."""
        return bool(self.public_key and self.private_key and self.subject)

    async def send(self, subscription: dict[str, Any], payload: dict[str, Any]) -> ConnectorResult:
        """Deliver ``payload`` to one browser push subscription."""
        _validate_subscription(subscription)
        if not self.configured:
            raise ConnectorAuthError("Web Push VAPID keys are not configured")
        try:
            # pywebpush performs synchronous HTTP; run it off the event loop.
            await asyncio.to_thread(
                webpush,
                subscription_info=subscription,
                data=json.dumps(payload),
                vapid_private_key=self.private_key,
                vapid_claims={"sub": self.subject},
            )
        except WebPushException as exc:
            return _translate_push_error(exc)
        except ConnectorError:
            raise
        except Exception as exc:  # noqa: BLE001 - pywebpush raises assorted library errors
            return ConnectorResult(ok=False, error=str(exc)[:300])
        return ConnectorResult(ok=True, data={"sent": True})

    async def health_check(self) -> ConnectorResult:
        """Push services have no ping; report VAPID configuration state."""
        return ConnectorResult(ok=self.configured, data={"configured": self.configured})


def _validate_subscription(subscription: dict[str, Any]) -> None:
    """Ensure the subscription carries an endpoint plus p256dh/auth keys."""
    if not isinstance(subscription, dict):
        raise ConnectorError("Push subscription must be an object")
    keys = subscription.get("keys")
    valid = (
        bool(subscription.get("endpoint"))
        and isinstance(keys, dict)
        and bool(keys.get("p256dh"))
        and bool(keys.get("auth"))
    )
    if not valid:
        raise ConnectorError("Invalid push subscription: endpoint and keys.p256dh/auth are required")


def _translate_push_error(exc: WebPushException) -> ConnectorResult:
    """Map push-service responses; 404/410 mean the subscription is gone."""
    status = getattr(exc.response, "status_code", None)
    if status in _EXPIRED_STATUS_CODES:
        return ConnectorResult(ok=False, error="subscription_expired", status_code=410)
    message = str(getattr(exc, "message", None) or exc)
    return ConnectorResult(ok=False, error=message[:300], status_code=status)


__all__ = ["WebPushConnector"]
