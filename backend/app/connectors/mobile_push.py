"""Mobile push connector — Expo Push API and Firebase Cloud Messaging (FCM).

Delivers push notifications with explicit ``httpx.AsyncClient`` timeouts,
masks push tokens in every log/error string, and returns tokens flagged as
unregistered (``DeviceNotRegistered`` / ``NotRegistered`` / ``InvalidRegistration``)
so callers can deactivate stale rows (``is_active = False``).
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)

EXPO_PUSH_URL = "https://exp.host/--/api/v2/push/send"
FCM_LEGACY_SEND_URL = "https://fcm.googleapis.com/fcm/send"
DEFAULT_TIMEOUT_SECONDS = 10.0

_FCM_INVALID_ERRORS = frozenset({"NotRegistered", "InvalidRegistration"})


def mask_push_token(token: str) -> str:
    """Return a non-secret preview of a push token for UI display and safe logging."""
    clean = (token or "").strip()
    if not clean:
        return ""
    if len(clean) <= 8:
        return "*" * len(clean)
    if len(clean) <= 20:
        return f"{clean[:4]}...{clean[-4:]}"
    return f"{clean[:10]}...{clean[-6:]}"


@dataclass(slots=True)
class MobilePushDispatchSummary:
    """Outcome of a batched mobile push dispatch."""

    sent: int = 0
    failed: int = 0
    sent_tokens: list[str] = field(default_factory=list)
    invalid_tokens: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


class MobilePushConnector:
    """Async mobile push sender for Expo and FCM device tokens."""

    provider = "mobile_push"

    def __init__(
        self,
        *,
        expo_access_token: str | None = None,
        fcm_server_key: str | None = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.expo_access_token = (
            settings.expo_access_token if expo_access_token is None else expo_access_token
        )
        self.fcm_server_key = (
            settings.fcm_server_key if fcm_server_key is None else fcm_server_key
        )
        self.timeout = float(timeout)
        self._client = client

    def _build_timeout(self) -> httpx.Timeout:
        return httpx.Timeout(self.timeout, connect=min(self.timeout, 5.0))

    async def send_expo(
        self,
        tokens: Sequence[str],
        *,
        title: str,
        body: str = "",
        data: dict[str, Any] | None = None,
    ) -> MobilePushDispatchSummary:
        """Send notifications via Expo Push HTTP API and detect ``DeviceNotRegistered``."""
        summary = MobilePushDispatchSummary()
        clean_tokens = [t.strip() for t in tokens if t and t.strip()]
        if not clean_tokens:
            return summary

        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if self.expo_access_token:
            headers["Authorization"] = f"Bearer {self.expo_access_token}"

        messages = [
            {
                "to": token,
                "title": title,
                "body": body,
                "data": data or {},
                "sound": "default",
            }
            for token in clean_tokens
        ]

        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=self._build_timeout())
        try:
            response = await client.post(EXPO_PUSH_URL, headers=headers, json=messages)
            if response.status_code >= 400:
                logger.warning("Expo push HTTP error status=%s", response.status_code)
                summary.failed += len(clean_tokens)
                summary.errors.append(f"expo_http_{response.status_code}")
                return summary
            payload = response.json()
        except httpx.HTTPError as exc:
            logger.warning("Expo push request failed: %s", exc.__class__.__name__)
            summary.failed += len(clean_tokens)
            summary.errors.append(f"expo_network_{exc.__class__.__name__}")
            return summary
        except Exception as exc:  # noqa: BLE001 - safe fallback on unexpected response
            logger.warning("Expo push response parse failed: %s", exc.__class__.__name__)
            summary.failed += len(clean_tokens)
            summary.errors.append("expo_invalid_response")
            return summary
        finally:
            if owns_client:
                await client.aclose()

        tickets = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(tickets, list):
            summary.failed += len(clean_tokens)
            summary.errors.append("expo_invalid_response")
            return summary

        for token, ticket in zip(clean_tokens, tickets, strict=False):
            if not isinstance(ticket, dict):
                summary.failed += 1
                summary.errors.append("expo_invalid_ticket")
                continue
            if ticket.get("status") == "ok":
                summary.sent += 1
                summary.sent_tokens.append(token)
                continue

            details = ticket.get("details") if isinstance(ticket.get("details"), dict) else {}
            error_code = str(details.get("error") or ticket.get("message") or "expo_error")
            summary.failed += 1
            if "DeviceNotRegistered" in error_code:
                summary.invalid_tokens.append(token)
                logger.info("Deactivating unregistered Expo token (%s)", mask_push_token(token))
                summary.errors.append("expo_device_not_registered")
            else:
                summary.errors.append(f"expo_{error_code[:60]}")

        return summary

    async def send_fcm(
        self,
        tokens: Sequence[str],
        *,
        title: str,
        body: str = "",
        data: dict[str, Any] | None = None,
    ) -> MobilePushDispatchSummary:
        """Send notifications via FCM legacy HTTP endpoint when ``FCM_SERVER_KEY`` is set."""
        summary = MobilePushDispatchSummary()
        clean_tokens = [t.strip() for t in tokens if t and t.strip()]
        if not clean_tokens:
            return summary

        if not self.fcm_server_key:
            summary.failed += len(clean_tokens)
            summary.errors.append("fcm_not_configured")
            return summary

        headers = {
            "Authorization": f"key={self.fcm_server_key}",
            "Content-Type": "application/json",
        }
        payload_body = {
            "registration_ids": clean_tokens,
            "notification": {"title": title, "body": body},
            "data": data or {},
        }

        owns_client = self._client is None
        client = self._client or httpx.AsyncClient(timeout=self._build_timeout())
        try:
            response = await client.post(FCM_LEGACY_SEND_URL, headers=headers, json=payload_body)
            if response.status_code >= 400:
                logger.warning("FCM push HTTP error status=%s", response.status_code)
                summary.failed += len(clean_tokens)
                summary.errors.append(f"fcm_http_{response.status_code}")
                return summary
            payload = response.json()
        except httpx.HTTPError as exc:
            logger.warning("FCM push request failed: %s", exc.__class__.__name__)
            summary.failed += len(clean_tokens)
            summary.errors.append(f"fcm_network_{exc.__class__.__name__}")
            return summary
        except Exception as exc:  # noqa: BLE001 - safe fallback on unexpected response
            logger.warning("FCM push response parse failed: %s", exc.__class__.__name__)
            summary.failed += len(clean_tokens)
            summary.errors.append("fcm_invalid_response")
            return summary
        finally:
            if owns_client:
                await client.aclose()

        results = payload.get("results") if isinstance(payload, dict) else None
        if not isinstance(results, list):
            summary.failed += len(clean_tokens)
            summary.errors.append("fcm_invalid_response")
            return summary

        for token, item in zip(clean_tokens, results, strict=False):
            if not isinstance(item, dict):
                summary.failed += 1
                summary.errors.append("fcm_invalid_result")
                continue
            if item.get("message_id"):
                summary.sent += 1
                summary.sent_tokens.append(token)
                continue

            err_code = str(item.get("error") or "fcm_error")
            summary.failed += 1
            if err_code in _FCM_INVALID_ERRORS:
                summary.invalid_tokens.append(token)
                logger.info("Deactivating unregistered FCM token (%s)", mask_push_token(token))
                summary.errors.append(f"fcm_{err_code}")
            else:
                summary.errors.append(f"fcm_{err_code[:60]}")

        return summary

    async def send_devices(
        self,
        devices: Sequence[Any],
        *,
        title: str,
        body: str = "",
        data: dict[str, Any] | None = None,
    ) -> MobilePushDispatchSummary:
        """Dispatch a notification across active mobile push devices grouped by platform."""
        expo_tokens: list[str] = []
        fcm_tokens: list[str] = []
        apns_count = 0

        for device in devices:
            platform = str(getattr(device, "platform", "")).lower()
            token = str(getattr(device, "token", "")).strip()
            if not token:
                continue
            if platform == "expo":
                expo_tokens.append(token)
            elif platform == "fcm":
                fcm_tokens.append(token)
            elif platform == "apns":
                apns_count += 1

        combined = MobilePushDispatchSummary()
        for sub in (
            await self.send_expo(expo_tokens, title=title, body=body, data=data),
            await self.send_fcm(fcm_tokens, title=title, body=body, data=data),
        ):
            combined.sent += sub.sent
            combined.failed += sub.failed
            combined.sent_tokens.extend(sub.sent_tokens)
            combined.invalid_tokens.extend(sub.invalid_tokens)
            combined.errors.extend(sub.errors)

        if apns_count > 0:
            combined.failed += apns_count
            combined.errors.append("apns_not_configured")

        return combined


__all__ = [
    "EXPO_PUSH_URL",
    "FCM_LEGACY_SEND_URL",
    "MobilePushConnector",
    "MobilePushDispatchSummary",
    "mask_push_token",
]
