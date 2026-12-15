"""Pydantic schemas for Stripe billing and Enterprise SSO/OIDC endpoints (Fase 3B)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.observability import QuotaLimitsRead, QuotaUsageRead, QuotaUtilizationRead


class PlanCatalogItemRead(BaseModel):
    id: Literal["free", "pro", "enterprise"]
    name: str
    tagline: str
    monthly_price_usd: int
    quotas: QuotaLimitsRead
    features: list[str]
    is_current: bool = False
    checkout_available: bool = False


class BillingSummaryRead(BaseModel):
    org_id: str
    plan: Literal["free", "pro", "enterprise"]
    status: Literal["active", "trialing", "past_due", "canceled"]
    stripe_customer_id: str | None = None
    stripe_subscription_id: str | None = None
    current_period_end: str | None = None
    cancel_at_period_end: bool = False
    stripe_configured: bool = False
    portal_available: bool = False
    configured_prices: dict[str, bool] = Field(default_factory=dict)
    period: str
    quotas: QuotaLimitsRead
    usage: QuotaUsageRead
    utilization: QuotaUtilizationRead
    plans: list[PlanCatalogItemRead]


class BillingCheckoutRequest(BaseModel):
    plan: Literal["pro", "enterprise"]


class BillingCheckoutResponse(BaseModel):
    checkout_url: str
    session_id: str
    plan: Literal["pro", "enterprise"]


class BillingPortalResponse(BaseModel):
    portal_url: str


class SSOConfigRead(BaseModel):
    org_id: str
    org_slug: str
    enabled: bool = False
    protocol: Literal["oidc", "saml"] = "oidc"
    provider_name: str = ""
    issuer_url: str = ""
    client_id: str = ""
    has_client_secret: bool = False
    secret_masked: str = ""
    allowed_domains: list[str] = Field(default_factory=list)
    default_role: Literal["VIEWER", "MEMBER"] = "MEMBER"
    auto_provision: bool = False
    callback_url: str
    updated_at: str | None = None


class SSOConfigUpdate(BaseModel):
    enabled: bool = False
    protocol: Literal["oidc", "saml"] = "oidc"
    provider_name: str = Field(default="", max_length=120)
    issuer_url: str = Field(default="", max_length=500)
    client_id: str = Field(default="", max_length=255)
    client_secret: str | None = Field(default=None, max_length=2000)
    clear_client_secret: bool = False
    allowed_domains: list[str] = Field(default_factory=list)
    default_role: str = Field(default="MEMBER", max_length=20)
    auto_provision: bool = False


class SSOAuthorizeResponse(BaseModel):
    org_slug: str
    provider_name: str
    authorize_url: str
    state: str
    expires_in: int


class SSOCallbackResponse(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int
    org_id: str
    org_slug: str
    user_id: str
    email: str
    role: str


__all__ = [
    "BillingCheckoutRequest",
    "BillingCheckoutResponse",
    "BillingPortalResponse",
    "BillingSummaryRead",
    "PlanCatalogItemRead",
    "SSOAuthorizeResponse",
    "SSOCallbackResponse",
    "SSOConfigRead",
    "SSOConfigUpdate",
]
