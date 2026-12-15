"""Billing subscription and Enterprise SSO/OIDC configuration models (Fase 3B)."""

from __future__ import annotations

import enum
import uuid
from datetime import datetime

import sqlalchemy as sa
from sqlalchemy import Boolean, DateTime, Index, String, Text, UniqueConstraint, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.rbac import Role
from app.db.base import Base, OrgScopedMixin, TimestampMixin
from app.db.models.organization import Plan


class SubscriptionStatus(str, enum.Enum):
    ACTIVE = "active"
    TRIALING = "trialing"
    PAST_DUE = "past_due"
    CANCELED = "canceled"


SUBSCRIPTION_STATUSES: tuple[str, ...] = tuple(status.value for status in SubscriptionStatus)


class SSOProtocol(str, enum.Enum):
    OIDC = "oidc"
    SAML = "saml"


SSO_PROTOCOLS: tuple[str, ...] = tuple(proto.value for proto in SSOProtocol)

# Principle of least privilege: SSO auto-provisioning may NEVER assign ADMIN or OWNER.
SSO_ALLOWED_DEFAULT_ROLES: tuple[str, ...] = (Role.VIEWER.name, Role.MEMBER.name)


class BillingSubscription(OrgScopedMixin, TimestampMixin, Base):
    """Per-organization Stripe subscription state synchronized with Organization.plan."""

    __tablename__ = "billing_subscriptions"
    __table_args__ = (
        UniqueConstraint("org_id", name="uq_billing_subscriptions_org_id"),
        Index("ix_billing_subscriptions_stripe_customer_id", "stripe_customer_id"),
        Index("ix_billing_subscriptions_stripe_subscription_id", "stripe_subscription_id"),
        {"comment": "Tenant billing plan and Stripe subscription state"},
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    plan: Mapped[str] = mapped_column(
        String(20),
        default=Plan.FREE.value,
        nullable=False,
        server_default=Plan.FREE.value,
    )
    status: Mapped[str] = mapped_column(
        String(24),
        default=SubscriptionStatus.ACTIVE.value,
        nullable=False,
        server_default=SubscriptionStatus.ACTIVE.value,
    )
    stripe_customer_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    stripe_subscription_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    current_period_end: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    cancel_at_period_end: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default=sa.false()
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<BillingSubscription org={self.org_id} plan={self.plan} status={self.status}>"


class OrgSSOConfig(OrgScopedMixin, TimestampMixin, Base):
    """Per-organization Enterprise SSO (OIDC/SAML) identity provider configuration."""

    __tablename__ = "org_sso_configs"
    __table_args__ = (
        UniqueConstraint("org_id", name="uq_org_sso_configs_org_id"),
        {"comment": "Tenant Enterprise SSO/OIDC configuration with Vault-encrypted secret"},
    )

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4
    )
    enabled: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default=sa.false()
    )
    protocol: Mapped[str] = mapped_column(
        String(16),
        default=SSOProtocol.OIDC.value,
        nullable=False,
        server_default=SSOProtocol.OIDC.value,
    )
    provider_name: Mapped[str] = mapped_column(
        String(120), default="", nullable=False, server_default=""
    )
    issuer_url: Mapped[str] = mapped_column(
        String(500), default="", nullable=False, server_default=""
    )
    client_id: Mapped[str] = mapped_column(
        String(255), default="", nullable=False, server_default=""
    )
    client_secret_envelope: Mapped[str | None] = mapped_column(Text, nullable=True)
    allowed_domains: Mapped[list[str]] = mapped_column(
        JSONB, default=list, nullable=False, server_default=sa.text("'[]'::jsonb")
    )
    default_role: Mapped[str] = mapped_column(
        String(20),
        default=Role.MEMBER.name,
        nullable=False,
        server_default=Role.MEMBER.name,
    )
    auto_provision: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False, server_default=sa.false()
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<OrgSSOConfig org={self.org_id} protocol={self.protocol} enabled={self.enabled}>"


__all__ = [
    "SSO_ALLOWED_DEFAULT_ROLES",
    "SSO_PROTOCOLS",
    "SUBSCRIPTION_STATUSES",
    "BillingSubscription",
    "OrgSSOConfig",
    "SSOProtocol",
    "SubscriptionStatus",
]
