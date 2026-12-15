"""Fase 3B E2E coverage against PostgreSQL + RLS: Stripe billing, SSO/OIDC, RBAC & isolation."""

from __future__ import annotations

import hashlib
import hmac
import json
import time
import uuid
from unittest.mock import AsyncMock, patch

from sqlalchemy import select

from app.core.config import settings
from app.core.security import create_access_token
from app.db.models import (
    AuditLog,
    BillingSubscription,
    Membership,
    Organization,
    OrgSSOConfig,
    User,
)
from app.db.session import tenant_session
from app.services.billing_service import PLAN_CATALOG
from app.services.sso_service import SSOService


async def _make_role_auth(org_id: str, role: str) -> tuple[dict[str, str], str]:
    suffix = uuid.uuid4().hex[:10]
    user = User(
        email=f"{role.lower()}-{suffix}@fase3b.example",
        password_hash="not-used-in-api-tests",
        full_name=f"Fase3B {role}",
        is_active=True,
    )
    async with tenant_session(org_id) as session:
        session.add(user)
        await session.flush()
        session.add(
            Membership(
                org_id=uuid.UUID(org_id),
                user_id=user.id,
                role=role,
                is_default=False,
            )
        )
        await session.flush()
        user_id = str(user.id)
    token = create_access_token(user_id, org_id, role)
    return {"Authorization": f"Bearer {token}"}, user_id


def _sign_stripe_header(raw_body: bytes, secret: str) -> str:
    ts = int(time.time())
    digest = hmac.new(
        secret.encode("utf-8"),
        f"{ts}.".encode() + raw_body,
        hashlib.sha256,
    ).hexdigest()
    return f"t={ts},v1={digest}"


async def test_billing_and_sso_admin_endpoints_enforce_rbac(tenant) -> None:
    client, owner_auth = tenant["client"], tenant["auth"]
    member_auth, _ = await _make_role_auth(tenant["org_id"], "MEMBER")
    viewer_auth, _ = await _make_role_auth(tenant["org_id"], "VIEWER")
    admin_auth, _ = await _make_role_auth(tenant["org_id"], "ADMIN")

    for forbidden_auth in (member_auth, viewer_auth):
        assert (
            await client.get("/api/v1/billing/summary", headers=forbidden_auth)
        ).status_code == 403
        assert (
            await client.post(
                "/api/v1/billing/checkout",
                headers=forbidden_auth,
                json={"plan": "pro"},
            )
        ).status_code == 403
        assert (
            await client.post("/api/v1/billing/portal", headers=forbidden_auth)
        ).status_code == 403
        assert (
            await client.get("/api/v1/sso/config", headers=forbidden_auth)
        ).status_code == 403
        assert (
            await client.put(
                "/api/v1/sso/config",
                headers=forbidden_auth,
                json={"enabled": False, "protocol": "oidc", "default_role": "MEMBER"},
            )
        ).status_code == 403

    for allowed_auth in (admin_auth, owner_auth):
        billing_resp = await client.get("/api/v1/billing/summary", headers=allowed_auth)
        assert billing_resp.status_code == 200, billing_resp.text
        billing_body = billing_resp.json()
        assert billing_body["org_id"] == tenant["org_id"]
        assert billing_body["plan"] == "free"
        assert len(billing_body["plans"]) == 3

        sso_resp = await client.get("/api/v1/sso/config", headers=allowed_auth)
        assert sso_resp.status_code == 200, sso_resp.text
        assert sso_resp.json()["enabled"] is False

    # Missing Stripe secret key must return controlled HTTP 503
    with (
        patch.object(settings, "stripe_secret_key", ""),
        patch.object(settings, "stripe_price_pro", ""),
    ):
        checkout_resp = await client.post(
            "/api/v1/billing/checkout",
            headers=owner_auth,
            json={"plan": "pro"},
        )
        assert checkout_resp.status_code == 503
        portal_resp = await client.post("/api/v1/billing/portal", headers=owner_auth)
        assert portal_resp.status_code == 503


async def test_stripe_webhook_updates_plan_quotas_subscription_and_audit(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    org_id = tenant["org_id"]
    webhook_secret = "whsec_e2e_fase3b_test_secret"

    checkout_event = {
        "id": f"evt_{uuid.uuid4().hex[:10]}",
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "id": "cs_test_123",
                "customer": "cus_e2e_123",
                "subscription": "sub_e2e_123",
                "client_reference_id": org_id,
                "metadata": {"org_id": org_id, "plan": "pro"},
            }
        },
    }
    raw_body = json.dumps(checkout_event).encode("utf-8")

    with patch.object(settings, "stripe_webhook_secret", webhook_secret):
        # Invalid signature -> 401
        bad_resp = await client.post(
            "/api/v1/webhooks/stripe",
            content=raw_body,
            headers={
                "Content-Type": "application/json",
                "Stripe-Signature": "t=1700000000,v1=invalid",
            },
        )
        assert bad_resp.status_code == 401

        # Valid signed webhook -> 200 and updates Organization.plan + quotas + BillingSubscription
        good_resp = await client.post(
            "/api/v1/webhooks/stripe",
            content=raw_body,
            headers={
                "Content-Type": "application/json",
                "Stripe-Signature": _sign_stripe_header(raw_body, webhook_secret),
            },
        )
        assert good_resp.status_code == 200, good_resp.text
        assert good_resp.json()["handled"] is True
        assert good_resp.json()["plan"] == "pro"

    summary_resp = await client.get("/api/v1/billing/summary", headers=auth)
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["plan"] == "pro"
    assert summary["status"] == "active"
    assert summary["stripe_customer_id"] == "cus_e2e_123"
    assert summary["quotas"] == PLAN_CATALOG["pro"]["quotas"]

    async with tenant_session(org_id) as session:
        org = (
            await session.execute(
                select(Organization).where(Organization.id == uuid.UUID(org_id))
            )
        ).scalar_one()
        assert org.plan == "pro"
        assert org.settings["quotas"] == PLAN_CATALOG["pro"]["quotas"]

        sub = (
            await session.execute(
                select(BillingSubscription).where(
                    BillingSubscription.org_id == uuid.UUID(org_id)
                )
            )
        ).scalar_one()
        assert sub.stripe_subscription_id == "sub_e2e_123"

        logs = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.org_id == uuid.UUID(org_id),
                    AuditLog.action == "billing.subscription_updated",
                )
            )
        ).scalars().all()
        assert len(logs) == 1
        assert logs[0].data["plan"] == "pro"

    # Payment failed webhook WITHOUT metadata.org_id must still resolve org under FORCE RLS
    payment_failed_event = {
        "id": f"evt_{uuid.uuid4().hex[:10]}",
        "type": "invoice.payment_failed",
        "data": {
            "object": {
                "id": "in_e2e_123",
                "customer": "cus_e2e_123",
                "subscription": "sub_e2e_123",
            }
        },
    }
    pf_raw = json.dumps(payment_failed_event).encode("utf-8")
    with patch.object(settings, "stripe_webhook_secret", webhook_secret):
        pf_resp = await client.post(
            "/api/v1/webhooks/stripe",
            content=pf_raw,
            headers={
                "Content-Type": "application/json",
                "Stripe-Signature": _sign_stripe_header(pf_raw, webhook_secret),
            },
        )
        assert pf_resp.status_code == 200, pf_resp.text
        assert pf_resp.json()["handled"] is True
        assert pf_resp.json()["status"] == "past_due"
        assert pf_resp.json()["plan"] == "pro"

    # Cancellation webhook downgrades back to free + canceled
    cancel_event = {
        "id": f"evt_{uuid.uuid4().hex[:10]}",
        "type": "customer.subscription.deleted",
        "data": {
            "object": {
                "id": "sub_e2e_123",
                "object": "subscription",
                "customer": "cus_e2e_123",
                "metadata": {"org_id": org_id},
            }
        },
    }
    cancel_raw = json.dumps(cancel_event).encode("utf-8")
    with patch.object(settings, "stripe_webhook_secret", webhook_secret):
        cancel_resp = await client.post(
            "/api/v1/webhooks/stripe",
            content=cancel_raw,
            headers={
                "Content-Type": "application/json",
                "Stripe-Signature": _sign_stripe_header(cancel_raw, webhook_secret),
            },
        )
        assert cancel_resp.status_code == 200, cancel_resp.text
        assert cancel_resp.json()["plan"] == "free"
        assert cancel_resp.json()["status"] == "canceled"


async def test_sso_config_encryption_and_oidc_authorize_callback_flow(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]
    org_id = tenant["org_id"]

    # Reject SSRF and ADMIN default_role
    assert (
        await client.put(
            "/api/v1/sso/config",
            headers=auth,
            json={
                "enabled": True,
                "protocol": "oidc",
                "issuer_url": "https://127.0.0.1/oauth2",
                "client_id": "cid-1",
                "default_role": "MEMBER",
            },
        )
    ).status_code == 400

    assert (
        await client.put(
            "/api/v1/sso/config",
            headers=auth,
            json={
                "enabled": True,
                "protocol": "oidc",
                "issuer_url": "https://idp.acme.example/oauth2",
                "client_id": "cid-1",
                "default_role": "ADMIN",
            },
        )
    ).status_code == 400

    # Save valid config with secret -> encrypted in Vault, masked in API
    secret_plain = "oidc-e2e-secret-7788"
    put_resp = await client.put(
        "/api/v1/sso/config",
        headers=auth,
        json={
            "enabled": True,
            "protocol": "oidc",
            "provider_name": "Acme Okta",
            "issuer_url": "https://idp.acme.example/oauth2/default",
            "client_id": "okta-e2e-client",
            "client_secret": secret_plain,
            "allowed_domains": ["acme.example"],
            "default_role": "VIEWER",
            "auto_provision": True,
        },
    )
    assert put_resp.status_code == 200, put_resp.text
    cfg_body = put_resp.json()
    org_slug = cfg_body["org_slug"]
    assert cfg_body["enabled"] is True
    assert cfg_body["has_client_secret"] is True
    assert secret_plain not in cfg_body["secret_masked"]
    assert cfg_body["secret_masked"].endswith("7788")
    assert "client_secret" not in cfg_body

    async with tenant_session(org_id) as session:
        stored = (
            await session.execute(
                select(OrgSSOConfig).where(OrgSSOConfig.org_id == uuid.UUID(org_id))
            )
        ).scalar_one()
        assert stored.client_secret_envelope is not None
        assert secret_plain not in stored.client_secret_envelope

    # Public authorize endpoint issues signed state
    authz_resp = await client.get(f"/api/v1/sso/{org_slug}/authorize")
    assert authz_resp.status_code == 200, authz_resp.text
    state_1 = authz_resp.json()["state"]
    assert authz_resp.json()["authorize_url"].startswith(
        "https://idp.acme.example/oauth2/default/authorize?"
    )

    # Disallowed email domain returns 403
    with patch.object(
        SSOService,
        "exchange_oidc_code",
        new=AsyncMock(return_value={"email": "intruder@other.example", "full_name": "Intruder"}),
    ):
        denied_resp = await client.get(
            f"/api/v1/sso/{org_slug}/callback",
            params={"code": "auth-code-1", "state": state_1, "response_mode": "json"},
        )
        assert denied_resp.status_code == 403

    # Fresh authorize -> valid domain auto-provisions user with VIEWER role + JWTs + AuditLog
    authz_resp_2 = await client.get(f"/api/v1/sso/{org_slug}/authorize")
    assert authz_resp_2.status_code == 200
    state_2 = authz_resp_2.json()["state"]
    sso_email = f"sso-{uuid.uuid4().hex[:8]}@acme.example"

    with patch.object(
        SSOService,
        "exchange_oidc_code",
        new=AsyncMock(return_value={"email": sso_email, "full_name": "SSO Operator"}),
    ):
        cb_resp = await client.get(
            f"/api/v1/sso/{org_slug}/callback",
            params={"code": "auth-code-2", "state": state_2, "response_mode": "json"},
        )
        assert cb_resp.status_code == 200, cb_resp.text
        tokens = cb_resp.json()
        assert tokens["email"] == sso_email
        assert tokens["role"] == "VIEWER"
        assert tokens["org_id"] == org_id

        # Replaying the same state/nonce must fail with 400
        replay_resp = await client.get(
            f"/api/v1/sso/{org_slug}/callback",
            params={"code": "auth-code-2", "state": state_2, "response_mode": "json"},
        )
        assert replay_resp.status_code == 400

    # Issued access_token authenticates /api/v1/auth/me
    me_resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == sso_email

    async with tenant_session(org_id) as session:
        sso_logs = (
            await session.execute(
                select(AuditLog).where(
                    AuditLog.org_id == uuid.UUID(org_id),
                    AuditLog.action == "auth.sso_login",
                )
            )
        ).scalars().all()
        assert len(sso_logs) == 1
        assert sso_logs[0].data["role"] == "VIEWER"


async def test_billing_and_sso_rls_isolation_between_tenants(tenant, second_tenant) -> None:
    client = tenant["client"]
    org_a, auth_a = tenant["org_id"], tenant["auth"]
    org_b, auth_b = second_tenant["org_id"], second_tenant["auth"]

    # Configure SSO and Stripe subscription on tenant A only
    put_a = await client.put(
        "/api/v1/sso/config",
        headers=auth_a,
        json={
            "enabled": True,
            "protocol": "oidc",
            "provider_name": "Tenant A IdP",
            "issuer_url": "https://idp.tenanta.example/oauth2",
            "client_id": "client-a",
            "client_secret": "secret-tenant-a-9999",
            "allowed_domains": ["tenanta.example"],
            "default_role": "MEMBER",
            "auto_provision": False,
        },
    )
    assert put_a.status_code == 200

    webhook_secret = "whsec_rls_isolation_test"
    event = {
        "id": f"evt_{uuid.uuid4().hex[:8]}",
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "customer": "cus_rls_a",
                "subscription": "sub_rls_a",
                "metadata": {"org_id": org_a, "plan": "enterprise"},
            }
        },
    }
    raw = json.dumps(event).encode("utf-8")
    with patch.object(settings, "stripe_webhook_secret", webhook_secret):
        wh_resp = await client.post(
            "/api/v1/webhooks/stripe",
            content=raw,
            headers={
                "Content-Type": "application/json",
                "Stripe-Signature": _sign_stripe_header(raw, webhook_secret),
            },
        )
        assert wh_resp.status_code == 200

    # Tenant B must see its own clean Free state and disabled SSO
    billing_b = await client.get("/api/v1/billing/summary", headers=auth_b)
    assert billing_b.status_code == 200
    assert billing_b.json()["plan"] == "free"
    assert billing_b.json()["stripe_customer_id"] is None

    sso_b = await client.get("/api/v1/sso/config", headers=auth_b)
    assert sso_b.status_code == 200
    assert sso_b.json()["enabled"] is False
    assert sso_b.json()["client_id"] == ""

    # Direct PostgreSQL RLS verification: tenant B session cannot see tenant A rows
    async with tenant_session(org_b) as session_b:
        subs_visible = (await session_b.execute(select(BillingSubscription))).scalars().all()
        ssos_visible = (await session_b.execute(select(OrgSSOConfig))).scalars().all()
        assert all(str(row.org_id) == org_b for row in subs_visible)
        assert all(str(row.org_id) == org_b for row in ssos_visible)
        assert len(subs_visible) == 0
        assert len(ssos_visible) == 0
