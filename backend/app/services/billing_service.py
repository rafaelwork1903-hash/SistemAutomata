"""Stripe billing, plan catalog, and organization quota synchronization (Fase 3B)."""

from __future__ import annotations

import hashlib
import hmac
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import BillingSubscription, Organization, Plan, SubscriptionStatus
from app.db.session import set_rls_org
from app.services.audit_service import record_audit
from app.services.quota_service import QuotaService

logger = logging.getLogger(__name__)

STRIPE_API_BASE = "https://api.stripe.com/v1"
STRIPE_SIGNATURE_TOLERANCE_SECONDS = 300

PLAN_CATALOG: dict[str, dict[str, Any]] = {
    Plan.FREE.value: {
        "id": Plan.FREE.value,
        "name": "Free",
        "tagline": "Operación base para equipos evaluando agentes autónomos",
        "monthly_price_usd": 0,
        "quotas": {
            "max_agent_runs_per_month": 500,
            "max_llm_tokens_per_month": 2_000_000,
            "max_sandbox_runs_per_month": 100,
            "max_active_workflows": 50,
        },
        "features": [
            "500 ejecuciones de agentes / mes",
            "2M tokens LLM / mes",
            "100 ejecuciones de sandbox Docker / mes",
            "Hasta 50 workflows activos",
        ],
    },
    Plan.PRO.value: {
        "id": Plan.PRO.value,
        "name": "Pro",
        "tagline": "Escala operativa para equipos de producto y operaciones",
        "monthly_price_usd": 79,
        "quotas": {
            "max_agent_runs_per_month": 5_000,
            "max_llm_tokens_per_month": 20_000_000,
            "max_sandbox_runs_per_month": 1_000,
            "max_active_workflows": 250,
        },
        "features": [
            "5,000 ejecuciones de agentes / mes",
            "20M tokens LLM / mes",
            "1,000 ejecuciones de sandbox Docker / mes",
            "Hasta 250 workflows activos",
            "Soporte prioritario y portal Stripe",
        ],
    },
    Plan.ENTERPRISE.value: {
        "id": Plan.ENTERPRISE.value,
        "name": "Enterprise",
        "tagline": "Capacidad ilimitada, SSO/OIDC corporativo y gobierno estricto",
        "monthly_price_usd": 299,
        "quotas": {
            "max_agent_runs_per_month": 0,
            "max_llm_tokens_per_month": 0,
            "max_sandbox_runs_per_month": 0,
            "max_active_workflows": 0,
        },
        "features": [
            "Ejecuciones, tokens y sandboxes ilimitados (0 = sin límite)",
            "Workflows activos ilimitados",
            "Enterprise SSO (OIDC / SAML) por organización",
            "Aislamiento RLS + auditoría forense completa",
        ],
    },
}


class BillingError(Exception):
    """Base error for Stripe billing operations."""


class BillingValidationError(BillingError):
    """Raised when billing request arguments are invalid."""


class BillingUnavailableError(BillingError):
    """Raised when Stripe credentials or price IDs are not configured (HTTP 503)."""


class StripeSignatureError(BillingError):
    """Raised when a Stripe webhook signature is missing, malformed, expired, or invalid."""


def verify_stripe_signature(
    raw_body: bytes,
    sig_header: str | None,
    *,
    secret: str | None = None,
    tolerance_seconds: int = STRIPE_SIGNATURE_TOLERANCE_SECONDS,
    now: float | None = None,
) -> bool:
    """Verify Stripe ``Stripe-Signature`` HMAC-SHA256 header with replay protection.

    Expected header format: ``t=<unix_ts>,v1=<hex_sig>[,v1=<hex_sig>...]``.
    Returns ``True`` if valid; raises ``StripeSignatureError`` otherwise.
    """
    signing_secret = (secret if secret is not None else settings.stripe_webhook_secret).strip()
    if not signing_secret:
        raise BillingUnavailableError("Stripe webhook secret is not configured")
    if not sig_header or not sig_header.strip():
        raise StripeSignatureError("Missing Stripe-Signature header")

    timestamp_str: str | None = None
    v1_signatures: list[str] = []
    for part in sig_header.split(","):
        item = part.strip()
        if not item or "=" not in item:
            continue
        key, value = item.split("=", 1)
        key = key.strip()
        value = value.strip()
        if key == "t" and timestamp_str is None:
            timestamp_str = value
        elif key == "v1" and value:
            v1_signatures.append(value)

    if not timestamp_str or not v1_signatures:
        raise StripeSignatureError("Malformed Stripe-Signature header")

    try:
        timestamp = int(timestamp_str)
    except ValueError as exc:
        raise StripeSignatureError("Invalid timestamp in Stripe-Signature header") from exc

    current_ts = time.time() if now is None else now
    if tolerance_seconds > 0 and abs(current_ts - timestamp) > tolerance_seconds:
        raise StripeSignatureError("Stripe-Signature timestamp outside replay tolerance")

    signed_payload = f"{timestamp_str}.".encode() + raw_body
    expected_sig = hmac.new(
        signing_secret.encode("utf-8"),
        signed_payload,
        hashlib.sha256,
    ).hexdigest()

    if not any(hmac.compare_digest(expected_sig, candidate) for candidate in v1_signatures):
        raise StripeSignatureError("Invalid Stripe-Signature HMAC digest")
    return True


def _price_id_for_plan(plan: str) -> str:
    if plan == Plan.PRO.value:
        return settings.stripe_price_pro.strip()
    if plan == Plan.ENTERPRISE.value:
        return settings.stripe_price_enterprise.strip()
    return ""


def _plan_from_price_id(price_id: str | None) -> str | None:
    if not price_id:
        return None
    if settings.stripe_price_pro and price_id == settings.stripe_price_pro.strip():
        return Plan.PRO.value
    if settings.stripe_price_enterprise and price_id == settings.stripe_price_enterprise.strip():
        return Plan.ENTERPRISE.value
    return None


def _parse_unix_timestamp(value: Any) -> datetime | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value <= 0:
        return None
    return datetime.fromtimestamp(float(value), tz=UTC)


def _normalize_subscription_status(raw_status: str | None) -> str:
    mapping = {
        "active": SubscriptionStatus.ACTIVE.value,
        "trialing": SubscriptionStatus.TRIALING.value,
        "past_due": SubscriptionStatus.PAST_DUE.value,
        "unpaid": SubscriptionStatus.PAST_DUE.value,
        "incomplete": SubscriptionStatus.PAST_DUE.value,
        "canceled": SubscriptionStatus.CANCELED.value,
        "incomplete_expired": SubscriptionStatus.CANCELED.value,
    }
    return mapping.get((raw_status or "").lower(), SubscriptionStatus.ACTIVE.value)


def _extract_event_org_id_hint(event: dict[str, Any]) -> uuid.UUID | None:
    obj = (event.get("data") or {}).get("object") or {}
    if not isinstance(obj, dict):
        return None
    metadata = obj.get("metadata") or {}
    candidates = [
        metadata.get("org_id") if isinstance(metadata, dict) else None,
        obj.get("client_reference_id"),
    ]
    sub_details = obj.get("subscription_details")
    if isinstance(sub_details, dict):
        sub_meta = sub_details.get("metadata")
        if isinstance(sub_meta, dict):
            candidates.append(sub_meta.get("org_id"))
    for raw in candidates:
        if isinstance(raw, str) and raw.strip():
            try:
                return uuid.UUID(raw.strip())
            except ValueError:
                continue
    return None


def _extract_plan_from_event_object(obj: dict[str, Any]) -> str | None:
    metadata = obj.get("metadata")
    if isinstance(metadata, dict):
        raw_plan = str(metadata.get("plan") or "").strip().lower()
        if raw_plan in PLAN_CATALOG:
            return raw_plan

    items = obj.get("items")
    if isinstance(items, dict):
        data_list = items.get("data")
        if isinstance(data_list, list):
            for entry in data_list:
                if not isinstance(entry, dict):
                    continue
                price = entry.get("price")
                if isinstance(price, dict):
                    matched = _plan_from_price_id(price.get("id"))
                    if matched:
                        return matched
    return None


async def resolve_stripe_event_org_id(
    session: AsyncSession,
    event: dict[str, Any],
) -> uuid.UUID | None:
    """Resolve scalar ``org_id`` for a Stripe event before entering error-prone blocks."""
    hint = _extract_event_org_id_hint(event)
    if hint is not None:
        return hint

    obj = (event.get("data") or {}).get("object") or {}
    if not isinstance(obj, dict):
        return None

    customer_id = obj.get("customer") if isinstance(obj.get("customer"), str) else None
    subscription_id = None
    if isinstance(obj.get("subscription"), str):
        subscription_id = obj["subscription"]
    elif str(obj.get("object") or "") == "subscription" and isinstance(obj.get("id"), str):
        subscription_id = obj["id"]

    # When metadata lacks org_id (e.g. invoice.payment_failed or Customer Portal events),
    # query Organization.settings["billing"] first because billing_subscriptions has
    # FORCE ROW LEVEL SECURITY and returns 0 rows before set_rls_org() is bound.
    if subscription_id:
        row = (
            await session.execute(
                select(Organization.id).where(
                    Organization.settings["billing"]["stripe_subscription_id"].astext
                    == subscription_id
                )
            )
        ).scalar_one_or_none()
        if row is not None:
            return row
        row = (
            await session.execute(
                select(BillingSubscription.org_id).where(
                    BillingSubscription.stripe_subscription_id == subscription_id
                )
            )
        ).scalar_one_or_none()
        if row is not None:
            return row
    if customer_id:
        row = (
            await session.execute(
                select(Organization.id).where(
                    Organization.settings["billing"]["stripe_customer_id"].astext == customer_id
                )
            )
        ).scalar_one_or_none()
        if row is not None:
            return row
        row = (
            await session.execute(
                select(BillingSubscription.org_id).where(
                    BillingSubscription.stripe_customer_id == customer_id
                )
            )
        ).scalar_one_or_none()
        if row is not None:
            return row
    return None


class BillingService:
    """Per-organization Stripe billing, Checkout/Portal, and quota sync service."""

    def __init__(self, session: AsyncSession, org_id: uuid.UUID | None = None) -> None:
        self.session = session
        self.org_id = org_id

    def _resolve_org_id(self, org_id: uuid.UUID | None) -> uuid.UUID:
        if org_id is not None and self.org_id is not None and org_id != self.org_id:
            raise BillingValidationError("Organization ID mismatch in BillingService")
        target = org_id or self.org_id
        if target is None:
            raise BillingValidationError("org_id is required")
        return target

    async def get_billing_summary(self, org_id: uuid.UUID | None = None) -> dict[str, Any]:
        """Return active plan, Stripe subscription metadata, quotas, and full plan catalog."""
        target_org_id = self._resolve_org_id(org_id)
        await set_rls_org(self.session, target_org_id)

        org = (
            await self.session.execute(
                select(Organization).where(Organization.id == target_org_id)
            )
        ).scalar_one_or_none()
        if org is None:
            raise BillingValidationError("Organization not found")

        subscription = (
            await self.session.execute(
                select(BillingSubscription).where(BillingSubscription.org_id == target_org_id)
            )
        ).scalar_one_or_none()

        quota_summary = await QuotaService(self.session, target_org_id).get_org_usage_and_quotas(
            target_org_id
        )

        active_plan = (
            subscription.plan
            if subscription is not None and subscription.plan in PLAN_CATALOG
            else (org.plan if org.plan in PLAN_CATALOG else Plan.FREE.value)
        )
        status_value = (
            subscription.status
            if subscription is not None
            else SubscriptionStatus.ACTIVE.value
        )
        stripe_configured = bool(settings.stripe_secret_key.strip())
        configured_prices = {
            Plan.PRO.value: bool(settings.stripe_price_pro.strip()),
            Plan.ENTERPRISE.value: bool(settings.stripe_price_enterprise.strip()),
        }

        catalog_items = []
        for plan_key in (Plan.FREE.value, Plan.PRO.value, Plan.ENTERPRISE.value):
            entry = PLAN_CATALOG[plan_key]
            catalog_items.append(
                {
                    "id": entry["id"],
                    "name": entry["name"],
                    "tagline": entry["tagline"],
                    "monthly_price_usd": entry["monthly_price_usd"],
                    "quotas": dict(entry["quotas"]),
                    "features": list(entry["features"]),
                    "is_current": active_plan == plan_key,
                    "checkout_available": (
                        stripe_configured and configured_prices.get(plan_key, False)
                    ),
                }
            )

        return {
            "org_id": str(target_org_id),
            "plan": active_plan,
            "status": status_value,
            "stripe_customer_id": subscription.stripe_customer_id if subscription else None,
            "stripe_subscription_id": (
                subscription.stripe_subscription_id if subscription else None
            ),
            "current_period_end": (
                subscription.current_period_end.isoformat()
                if subscription and subscription.current_period_end
                else None
            ),
            "cancel_at_period_end": (
                bool(subscription.cancel_at_period_end) if subscription else False
            ),
            "stripe_configured": stripe_configured,
            "portal_available": bool(
                stripe_configured and subscription and subscription.stripe_customer_id
            ),
            "configured_prices": configured_prices,
            "period": quota_summary["period"],
            "quotas": quota_summary["quotas"],
            "usage": quota_summary["usage"],
            "utilization": quota_summary["utilization"],
            "plans": catalog_items,
        }

    async def create_checkout_session(
        self,
        org_id: uuid.UUID,
        target_plan: str,
        *,
        actor_user_id: uuid.UUID | None = None,
    ) -> dict[str, str]:
        """Create a Stripe Checkout Session for upgrading to ``pro`` or ``enterprise``."""
        target_org_id = self._resolve_org_id(org_id)
        plan_key = target_plan.strip().lower()
        if plan_key not in (Plan.PRO.value, Plan.ENTERPRISE.value):
            raise BillingValidationError(
                "Checkout is only supported for 'pro' or 'enterprise' plans"
            )

        secret_key = settings.stripe_secret_key.strip()
        price_id = _price_id_for_plan(plan_key)
        if not secret_key or not price_id:
            raise BillingUnavailableError(
                "Stripe billing is not configured on this server "
                "(missing STRIPE_SECRET_KEY or plan price ID)"
            )

        await set_rls_org(self.session, target_org_id)
        subscription = (
            await self.session.execute(
                select(BillingSubscription).where(BillingSubscription.org_id == target_org_id)
            )
        ).scalar_one_or_none()

        return_base = settings.billing_portal_return_url.strip() or (
            f"{settings.frontend_base_url.rstrip('/')}/settings/billing"
        )
        form_data: dict[str, str] = {
            "mode": "subscription",
            "line_items[0][price]": price_id,
            "line_items[0][quantity]": "1",
            "success_url": f"{return_base}?checkout=success&plan={plan_key}",
            "cancel_url": f"{return_base}?checkout=canceled",
            "client_reference_id": str(target_org_id),
            "metadata[org_id]": str(target_org_id),
            "metadata[plan]": plan_key,
            "subscription_data[metadata][org_id]": str(target_org_id),
            "subscription_data[metadata][plan]": plan_key,
        }
        if subscription and subscription.stripe_customer_id:
            form_data["customer"] = subscription.stripe_customer_id

        payload = await self._stripe_post("/checkout/sessions", form_data)
        checkout_url = str(payload.get("url") or "")
        session_id = str(payload.get("id") or "")
        if not checkout_url:
            raise BillingUnavailableError("Stripe did not return a Checkout URL")

        await record_audit(
            self.session,
            org_id=target_org_id,
            actor_user_id=actor_user_id,
            action="billing.checkout_created",
            resource_type="billing_subscription",
            resource_id=subscription.id if subscription else None,
            data={"target_plan": plan_key, "checkout_session_id": session_id},
        )
        return {
            "checkout_url": checkout_url,
            "session_id": session_id,
            "plan": plan_key,
        }

    async def create_portal_session(
        self,
        org_id: uuid.UUID,
        *,
        actor_user_id: uuid.UUID | None = None,
    ) -> dict[str, str]:
        """Create a Stripe Customer Portal session for an org with an existing customer."""
        target_org_id = self._resolve_org_id(org_id)
        if not settings.stripe_secret_key.strip():
            raise BillingUnavailableError(
                "Stripe billing is not configured on this server (missing STRIPE_SECRET_KEY)"
            )

        await set_rls_org(self.session, target_org_id)
        subscription = (
            await self.session.execute(
                select(BillingSubscription).where(BillingSubscription.org_id == target_org_id)
            )
        ).scalar_one_or_none()

        if subscription is None or not subscription.stripe_customer_id:
            raise BillingValidationError(
                "This organization does not have an active Stripe customer yet"
            )

        return_url = settings.billing_portal_return_url.strip() or (
            f"{settings.frontend_base_url.rstrip('/')}/settings/billing"
        )
        payload = await self._stripe_post(
            "/billing_portal/sessions",
            {
                "customer": subscription.stripe_customer_id,
                "return_url": return_url,
            },
        )
        portal_url = str(payload.get("url") or "")
        if not portal_url:
            raise BillingUnavailableError("Stripe did not return a Customer Portal URL")

        await record_audit(
            self.session,
            org_id=target_org_id,
            actor_user_id=actor_user_id,
            action="billing.portal_opened",
            resource_type="billing_subscription",
            resource_id=subscription.id,
            data={"stripe_customer_id": subscription.stripe_customer_id},
        )
        return {"portal_url": portal_url}

    async def _stripe_post(self, path: str, form_data: dict[str, str]) -> dict[str, Any]:
        secret_key = settings.stripe_secret_key.strip()
        headers = {"Authorization": f"Bearer {secret_key}"}
        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                response = await client.post(
                    f"{STRIPE_API_BASE}{path}",
                    data=form_data,
                    headers=headers,
                )
        except httpx.HTTPError as exc:
            logger.warning("Stripe API request failed for %s: %s", path, exc)
            raise BillingUnavailableError("Unable to reach Stripe API") from exc

        if response.status_code >= 500:
            raise BillingUnavailableError(f"Stripe upstream error ({response.status_code})")
        if response.status_code >= 400:
            detail = "Stripe rejected the billing request"
            try:
                err_body = response.json()
                err_msg = (err_body.get("error") or {}).get("message")
                if isinstance(err_msg, str) and err_msg:
                    detail = err_msg
            except ValueError:
                pass
            raise BillingValidationError(detail)
        try:
            data = response.json()
        except ValueError as exc:
            raise BillingUnavailableError("Stripe returned a non-JSON response") from exc
        if not isinstance(data, dict):
            raise BillingUnavailableError("Stripe returned an unexpected payload")
        return dict(data)

    async def sync_org_plan_and_quotas(
        self,
        org_id: uuid.UUID,
        plan: str,
        *,
        status_value: str = SubscriptionStatus.ACTIVE.value,
        stripe_customer_id: str | None = None,
        stripe_subscription_id: str | None = None,
        current_period_end: datetime | None = None,
        cancel_at_period_end: bool | None = None,
        actor_user_id: uuid.UUID | None = None,
        event_type: str | None = None,
        update_quotas: bool = True,
    ) -> BillingSubscription:
        """Synchronize ``BillingSubscription``, ``Organization.plan``, and JSONB quotas."""
        plan_key = plan.strip().lower()
        if plan_key not in PLAN_CATALOG:
            raise BillingValidationError(f"Unsupported plan: {plan!r}")

        await set_rls_org(self.session, org_id)

        org = (
            await self.session.execute(select(Organization).where(Organization.id == org_id))
        ).scalar_one_or_none()
        if org is None:
            raise BillingValidationError(f"Organization {org_id} not found")

        subscription = (
            await self.session.execute(
                select(BillingSubscription).where(BillingSubscription.org_id == org_id)
            )
        ).scalar_one_or_none()

        previous_plan = org.plan
        if subscription is None:
            subscription = BillingSubscription(
                org_id=org_id,
                plan=plan_key,
                status=status_value,
                stripe_customer_id=stripe_customer_id,
                stripe_subscription_id=stripe_subscription_id,
                current_period_end=current_period_end,
                cancel_at_period_end=bool(cancel_at_period_end),
            )
            self.session.add(subscription)
        else:
            subscription.plan = plan_key
            subscription.status = status_value
            if stripe_customer_id is not None:
                subscription.stripe_customer_id = stripe_customer_id
            if stripe_subscription_id is not None:
                subscription.stripe_subscription_id = stripe_subscription_id
            if current_period_end is not None:
                subscription.current_period_end = current_period_end
            if cancel_at_period_end is not None:
                subscription.cancel_at_period_end = cancel_at_period_end

        org.plan = plan_key
        # INC-011: Organization.settings is plain JSONB without MutableDict —
        # always assign a fresh top-level dictionary so SQLAlchemy marks the column dirty.
        current_settings = dict(org.settings or {})
        billing_meta = dict(current_settings.get("billing") or {})
        if subscription.stripe_customer_id:
            billing_meta["stripe_customer_id"] = subscription.stripe_customer_id
        if subscription.stripe_subscription_id:
            billing_meta["stripe_subscription_id"] = subscription.stripe_subscription_id
        next_settings: dict[str, Any] = {**current_settings, "billing": billing_meta}
        if update_quotas:
            next_settings["quotas"] = dict(PLAN_CATALOG[plan_key]["quotas"])
        org.settings = next_settings

        await self.session.flush()

        await record_audit(
            self.session,
            org_id=org_id,
            actor_user_id=actor_user_id,
            action="billing.subscription_updated",
            resource_type="billing_subscription",
            resource_id=subscription.id,
            data={
                "event_type": event_type,
                "previous_plan": previous_plan,
                "plan": plan_key,
                "status": status_value,
                "stripe_customer_id": subscription.stripe_customer_id,
                "stripe_subscription_id": subscription.stripe_subscription_id,
                "cancel_at_period_end": subscription.cancel_at_period_end,
            },
        )
        return subscription

    async def handle_stripe_webhook_event(
        self,
        event: dict[str, Any],
        *,
        resolved_org_id: uuid.UUID | None = None,
        commit: bool = True,
    ) -> dict[str, Any]:
        """Process verified Stripe webhook events with RLS binding and explicit commit."""
        event_type = str(event.get("type") or "").strip()
        event_id = str(event.get("id") or "")
        obj = (event.get("data") or {}).get("object") or {}
        if not isinstance(obj, dict):
            obj = {}

        org_id = resolved_org_id or await resolve_stripe_event_org_id(self.session, event)
        if org_id is None:
            return {
                "handled": False,
                "event_id": event_id,
                "event_type": event_type,
                "reason": "org_id_not_resolved",
            }

        await set_rls_org(self.session, org_id)

        existing_sub = (
            await self.session.execute(
                select(BillingSubscription).where(BillingSubscription.org_id == org_id)
            )
        ).scalar_one_or_none()
        org = (
            await self.session.execute(select(Organization).where(Organization.id == org_id))
        ).scalar_one_or_none()
        if org is None:
            return {
                "handled": False,
                "event_id": event_id,
                "event_type": event_type,
                "reason": "organization_not_found",
            }

        customer_id = obj.get("customer") if isinstance(obj.get("customer"), str) else None
        subscription_id = (
            obj.get("subscription")
            if isinstance(obj.get("subscription"), str)
            else (
                obj.get("id")
                if str(obj.get("object") or "") == "subscription"
                and isinstance(obj.get("id"), str)
                else None
            )
        )
        current_period_end = _parse_unix_timestamp(obj.get("current_period_end"))
        cancel_at_period_end = (
            bool(obj["cancel_at_period_end"])
            if "cancel_at_period_end" in obj and isinstance(obj["cancel_at_period_end"], bool)
            else None
        )

        if event_type == "checkout.session.completed":
            if str(obj.get("payment_status") or "").strip().lower() == "unpaid":
                return {
                    "handled": False,
                    "event_id": event_id,
                    "event_type": event_type,
                    "org_id": str(org_id),
                    "reason": "payment_unpaid",
                }
            target_plan = _extract_plan_from_event_object(obj) or Plan.PRO.value
            sub = await self.sync_org_plan_and_quotas(
                org_id,
                target_plan,
                status_value=SubscriptionStatus.ACTIVE.value,
                stripe_customer_id=customer_id,
                stripe_subscription_id=subscription_id,
                current_period_end=current_period_end,
                cancel_at_period_end=False,
                event_type=event_type,
                update_quotas=True,
            )
            if commit:
                await self.session.commit()
            return {
                "handled": True,
                "event_id": event_id,
                "event_type": event_type,
                "org_id": str(org_id),
                "plan": sub.plan,
                "status": sub.status,
            }

        if event_type == "customer.subscription.updated":
            fallback_plan = (
                existing_sub.plan
                if existing_sub and existing_sub.plan in PLAN_CATALOG
                else (org.plan if org.plan in PLAN_CATALOG else Plan.FREE.value)
            )
            status_val = _normalize_subscription_status(obj.get("status"))
            if status_val == SubscriptionStatus.CANCELED.value:
                target_plan = Plan.FREE.value
                cancel_flag = True
            else:
                target_plan = _extract_plan_from_event_object(obj) or fallback_plan
                cancel_flag = cancel_at_period_end
            sub = await self.sync_org_plan_and_quotas(
                org_id,
                target_plan,
                status_value=status_val,
                stripe_customer_id=customer_id,
                stripe_subscription_id=subscription_id,
                current_period_end=current_period_end,
                cancel_at_period_end=cancel_flag,
                event_type=event_type,
                update_quotas=True,
            )
            if commit:
                await self.session.commit()
            return {
                "handled": True,
                "event_id": event_id,
                "event_type": event_type,
                "org_id": str(org_id),
                "plan": sub.plan,
                "status": sub.status,
            }

        if event_type == "customer.subscription.deleted":
            sub = await self.sync_org_plan_and_quotas(
                org_id,
                Plan.FREE.value,
                status_value=SubscriptionStatus.CANCELED.value,
                stripe_customer_id=customer_id,
                stripe_subscription_id=subscription_id,
                current_period_end=current_period_end,
                cancel_at_period_end=True,
                event_type=event_type,
                update_quotas=True,
            )
            if commit:
                await self.session.commit()
            return {
                "handled": True,
                "event_id": event_id,
                "event_type": event_type,
                "org_id": str(org_id),
                "plan": sub.plan,
                "status": sub.status,
            }

        if event_type == "invoice.payment_failed":
            current_plan = (
                existing_sub.plan
                if existing_sub and existing_sub.plan in PLAN_CATALOG
                else (org.plan if org.plan in PLAN_CATALOG else Plan.FREE.value)
            )
            sub = await self.sync_org_plan_and_quotas(
                org_id,
                current_plan,
                status_value=SubscriptionStatus.PAST_DUE.value,
                stripe_customer_id=customer_id,
                stripe_subscription_id=subscription_id,
                event_type=event_type,
                update_quotas=False,
            )
            if commit:
                await self.session.commit()
            return {
                "handled": True,
                "event_id": event_id,
                "event_type": event_type,
                "org_id": str(org_id),
                "plan": sub.plan,
                "status": sub.status,
            }

        return {
            "handled": False,
            "event_id": event_id,
            "event_type": event_type,
            "org_id": str(org_id),
            "reason": "event_type_ignored",
        }


__all__ = [
    "PLAN_CATALOG",
    "STRIPE_API_BASE",
    "STRIPE_SIGNATURE_TOLERANCE_SECONDS",
    "BillingError",
    "BillingService",
    "BillingUnavailableError",
    "BillingValidationError",
    "StripeSignatureError",
    "resolve_stripe_event_org_id",
    "verify_stripe_signature",
]
