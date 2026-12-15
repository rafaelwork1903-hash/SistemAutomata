"""Fase 3B unit tests: Stripe HMAC, plan/quota sync, SSO anti-SSRF, nonce & domain rules."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.api.v1.webhooks import replay_webhook_delivery
from app.core.crypto import decrypt_secret
from app.core.security import TOKEN_TYPE_SSO_STATE, create_sso_state_token, decode_token
from app.db.models import BillingSubscription, Organization, OrgSSOConfig
from app.services.billing_service import (
    PLAN_CATALOG,
    BillingService,
    BillingUnavailableError,
    StripeSignatureError,
    verify_stripe_signature,
)
from app.services.sso_service import (
    _MEMORY_SSO_NONCES,
    SSOForbiddenDomainError,
    SSOProviderError,
    SSOService,
    SSOValidationError,
    _consume_sso_nonce,
    _store_sso_nonce,
    normalize_allowed_domains,
    validate_issuer_url,
)


def _sign_stripe(raw_body: bytes, secret: str, timestamp: int | None = None) -> str:
    ts = int(time.time()) if timestamp is None else timestamp
    sig = hmac.new(
        secret.encode("utf-8"),
        f"{ts}.".encode() + raw_body,
        hashlib.sha256,
    ).hexdigest()
    return f"t={ts},v1={sig}"


# ---------------------------------------------------------------------------
# Stripe HMAC-SHA256 verification
# ---------------------------------------------------------------------------


def test_verify_stripe_signature_accepts_valid_and_multi_v1() -> None:
    secret = "whsec_test_3b_secret"
    body = json.dumps({"id": "evt_1", "type": "checkout.session.completed"}).encode("utf-8")
    now = 1_700_000_100.0
    sig_header = _sign_stripe(body, secret, timestamp=1_700_000_050)
    assert verify_stripe_signature(body, sig_header, secret=secret, now=now) is True

    multi = f"t=1700000050,v1=deadbeef,{sig_header.split(',', 1)[1]}"
    assert verify_stripe_signature(body, multi, secret=secret, now=now) is True


def test_verify_stripe_signature_rejects_tampered_expired_and_missing() -> None:
    secret = "whsec_test_3b_secret"
    body = b'{"id":"evt_2","type":"invoice.payment_failed"}'
    now = 1_700_000_500.0

    # Tampered payload
    header = _sign_stripe(body, secret, timestamp=int(now))
    with pytest.raises(StripeSignatureError, match="Invalid Stripe-Signature"):
        verify_stripe_signature(body + b" ", header, secret=secret, now=now)

    # Expired timestamp (> 300s tolerance)
    old_header = _sign_stripe(body, secret, timestamp=int(now - 301))
    with pytest.raises(StripeSignatureError, match="replay tolerance"):
        verify_stripe_signature(body, old_header, secret=secret, now=now)

    # Missing / malformed header
    with pytest.raises(StripeSignatureError, match="Missing"):
        verify_stripe_signature(body, None, secret=secret, now=now)
    with pytest.raises(StripeSignatureError, match="Malformed"):
        verify_stripe_signature(body, "v1=abc", secret=secret, now=now)

    # Missing secret -> 503-equivalent error
    with pytest.raises(BillingUnavailableError):
        verify_stripe_signature(body, header, secret="", now=now)


# ---------------------------------------------------------------------------
# Plan catalog & INC-011 JSONB top-level dict reassignment
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sync_org_plan_and_quotas_assigns_fresh_settings_dict() -> None:
    org_id = uuid.uuid4()
    original_settings = {"linear_ai_label": "ai-agent", "quotas": {"max_active_workflows": 50}}
    org = Organization(
        id=org_id,
        name="Acme",
        slug="acme",
        plan="free",
        settings=original_settings,
    )

    org_result = MagicMock()
    org_result.scalar_one_or_none.return_value = org
    sub_result = MagicMock()
    sub_result.scalar_one_or_none.return_value = None

    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[org_result, sub_result])
    session.add = MagicMock()
    session.flush = AsyncMock()

    with (
        patch("app.services.billing_service.set_rls_org", new=AsyncMock()),
        patch("app.services.billing_service.record_audit", new=AsyncMock()) as audit_mock,
    ):
        svc = BillingService(session, org_id)
        sub = await svc.sync_org_plan_and_quotas(
            org_id,
            "pro",
            stripe_customer_id="cus_123",
            stripe_subscription_id="sub_123",
            event_type="checkout.session.completed",
        )

    assert isinstance(sub, BillingSubscription)
    assert org.plan == "pro"
    # INC-011: top-level dict MUST be a brand-new dict object so SQLAlchemy marks JSONB dirty
    assert org.settings is not original_settings
    assert org.settings["linear_ai_label"] == "ai-agent"
    assert org.settings["quotas"] == PLAN_CATALOG["pro"]["quotas"]
    audit_mock.assert_awaited_once()
    assert audit_mock.await_args.kwargs["action"] == "billing.subscription_updated"


# ---------------------------------------------------------------------------
# SSO anti-SSRF issuer_url validation & domain normalization
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_url",
    [
        "",
        "http://idp.acme.com",
        "https://localhost/oauth2",
        "https://sub.localhost/oauth2",
        "https://idp.internal/oauth2",
        "https://127.0.0.1/oauth2",
        "https://169.254.169.254/latest/meta-data",
        "https://10.0.0.1/oauth2",
        "https://192.168.1.50/oauth2",
        "https://[::1]/oauth2",
        "https://[::ffff:169.254.169.254]/oauth2",
        "https://100.64.0.1/oauth2",
        "https://redis/oauth2",
        "https://user:pass@idp.acme.com/oauth2",
    ],
)
def test_validate_issuer_url_blocks_ssrf_and_insecure_schemes(bad_url: str) -> None:
    with pytest.raises(SSOValidationError):
        validate_issuer_url(bad_url)


def test_validate_issuer_url_accepts_public_https_and_strips_trailing_slash() -> None:
    cleaned = validate_issuer_url("https://acme.okta.com/oauth2/default/")
    assert cleaned == "https://acme.okta.com/oauth2/default"


def test_normalize_allowed_domains() -> None:
    assert normalize_allowed_domains([" @Acme.COM ", "acme.com", "corp.es"]) == [
        "acme.com",
        "corp.es",
    ]
    with pytest.raises(SSOValidationError):
        normalize_allowed_domains(["not a domain"])


# ---------------------------------------------------------------------------
# SSO role bounds, Vault encryption & single-use nonce (INC-014)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize("forbidden_role", ["ADMIN", "OWNER", "SUPERADMIN"])
async def test_sso_upsert_rejects_privileged_default_roles(forbidden_role: str) -> None:
    org_id = uuid.uuid4()
    org = SimpleNamespace(id=org_id, slug="acme", is_active=True)
    org_result = MagicMock()
    org_result.scalar_one_or_none.return_value = org

    session = AsyncMock()
    session.execute = AsyncMock(return_value=org_result)

    with patch("app.services.sso_service.set_rls_org", new=AsyncMock()):
        svc = SSOService(session, org_id)
        with pytest.raises(SSOValidationError, match="VIEWER or MEMBER"):
            await svc.upsert_config(
                org_id,
                {
                    "enabled": True,
                    "protocol": "oidc",
                    "issuer_url": "https://idp.acme.com",
                    "client_id": "cid-1",
                    "default_role": forbidden_role,
                },
            )


@pytest.mark.asyncio
async def test_sso_upsert_encrypts_secret_and_masks_output() -> None:
    org_id = uuid.uuid4()
    org = SimpleNamespace(id=org_id, slug="acme", is_active=True)

    org_res = MagicMock()
    org_res.scalar_one_or_none.return_value = org
    cfg_res = MagicMock()
    cfg_res.scalar_one_or_none.return_value = None

    added: list[object] = []
    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[org_res, cfg_res])
    session.add = MagicMock(side_effect=added.append)
    session.flush = AsyncMock()

    with (
        patch("app.services.sso_service.set_rls_org", new=AsyncMock()),
        patch("app.services.sso_service.record_audit", new=AsyncMock()) as audit_mock,
    ):
        svc = SSOService(session, org_id)
        out = await svc.upsert_config(
            org_id,
            {
                "enabled": True,
                "protocol": "oidc",
                "provider_name": "Okta",
                "issuer_url": "https://acme.okta.com/oauth2/default",
                "client_id": "okta-client",
                "client_secret": "shh-very-secret-4321",
                "allowed_domains": ["acme.com"],
                "default_role": "VIEWER",
                "auto_provision": True,
            },
        )

    assert len(added) == 1
    stored = added[0]
    assert isinstance(stored, OrgSSOConfig)
    assert stored.client_secret_envelope is not None
    assert "shh-very-secret-4321" not in stored.client_secret_envelope
    assert decrypt_secret(str(org_id), stored.client_secret_envelope) == "shh-very-secret-4321"

    assert out["has_client_secret"] is True
    assert "shh-very-secret-4321" not in out["secret_masked"]
    assert out["secret_masked"].endswith("4321")
    assert "client_secret" not in out
    audit_mock.assert_awaited_once()
    assert audit_mock.await_args.kwargs["action"] == "org.sso_updated"


@pytest.mark.asyncio
async def test_sso_nonce_memory_fallback_uses_epoch_float_and_is_single_use() -> None:
    _MEMORY_SSO_NONCES.clear()
    nonce = "nonce-unit-test-123"

    with patch("app.services.sso_service.Redis.from_url", side_effect=RuntimeError("no redis")):
        await _store_sso_nonce(nonce, 120)
        assert isinstance(_MEMORY_SSO_NONCES[nonce], float)

        first = await _consume_sso_nonce(nonce)
        second = await _consume_sso_nonce(nonce)

    assert first is True
    assert second is False


@pytest.mark.asyncio
async def test_sso_callback_rejects_disallowed_email_domain() -> None:
    org_id = uuid.uuid4()
    nonce = "nonce-domain-check"
    state = create_sso_state_token(str(org_id), "acme", nonce)
    claims = decode_token(state, expected_type=TOKEN_TYPE_SSO_STATE)
    assert claims["org_slug"] == "acme"

    org = SimpleNamespace(id=org_id, slug="acme", is_active=True)
    cfg = OrgSSOConfig(
        org_id=org_id,
        enabled=True,
        protocol="oidc",
        provider_name="Okta",
        issuer_url="https://acme.okta.com/oauth2/default",
        client_id="cid-1",
        allowed_domains=["acme.com"],
        default_role="MEMBER",
        auto_provision=True,
    )

    org_res = MagicMock()
    org_res.scalar_one_or_none.return_value = org
    cfg_res = MagicMock()
    cfg_res.scalar_one_or_none.return_value = cfg

    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[org_res, cfg_res])

    svc = SSOService(session)
    with (
        patch("app.services.sso_service._consume_sso_nonce", new=AsyncMock(return_value=True)),
        patch("app.services.sso_service.set_rls_org", new=AsyncMock()),
        patch.object(
            svc,
            "exchange_oidc_code",
            new=AsyncMock(return_value={"email": "outsider@evil.example", "full_name": "Outsider"}),
        ),
        pytest.raises(SSOForbiddenDomainError, match="not allowed"),
    ):
        await svc.handle_oidc_callback("acme", code="code-123", state=state)


# ---------------------------------------------------------------------------
# Audit regressions: unpaid checkout, canceled downgrade, DLQ replay & OIDC claims
# ---------------------------------------------------------------------------


def _fake_id_token(claims: dict[str, object]) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"RS256"}').decode().rstrip("=")
    payload = (
        base64.urlsafe_b64encode(json.dumps(claims).encode("utf-8")).decode().rstrip("=")
    )
    return f"{header}.{payload}.sig"


@pytest.mark.asyncio
async def test_stripe_webhook_rejects_unpaid_checkout_and_downgrades_canceled_update() -> None:
    org_id = uuid.uuid4()
    org = Organization(id=org_id, name="Acme", slug="acme", plan="enterprise", settings={})
    sub = BillingSubscription(org_id=org_id, plan="enterprise", status="active")

    sub_res = MagicMock()
    sub_res.scalar_one_or_none.return_value = sub
    org_res = MagicMock()
    org_res.scalar_one_or_none.return_value = org

    session = AsyncMock()
    session.execute = AsyncMock(side_effect=[sub_res, org_res])
    session.commit = AsyncMock()

    svc = BillingService(session, org_id)
    with patch("app.services.billing_service.set_rls_org", new=AsyncMock()):
        unpaid = await svc.handle_stripe_webhook_event(
            {
                "id": "evt_unpaid",
                "type": "checkout.session.completed",
                "data": {
                    "object": {
                        "payment_status": "unpaid",
                        "metadata": {"org_id": str(org_id), "plan": "pro"},
                    }
                },
            },
            resolved_org_id=org_id,
        )
    assert unpaid["handled"] is False
    assert unpaid["reason"] == "payment_unpaid"
    session.commit.assert_not_awaited()

    # customer.subscription.updated with status=canceled must downgrade back to free
    sub_res2 = MagicMock()
    sub_res2.scalar_one_or_none.return_value = sub
    org_res2 = MagicMock()
    org_res2.scalar_one_or_none.return_value = org
    org_res3 = MagicMock()
    org_res3.scalar_one_or_none.return_value = org
    sub_res3 = MagicMock()
    sub_res3.scalar_one_or_none.return_value = sub

    session2 = AsyncMock()
    session2.execute = AsyncMock(side_effect=[sub_res2, org_res2, org_res3, sub_res3])
    session2.flush = AsyncMock()
    session2.commit = AsyncMock()

    svc2 = BillingService(session2, org_id)
    with (
        patch("app.services.billing_service.set_rls_org", new=AsyncMock()),
        patch("app.services.billing_service.record_audit", new=AsyncMock()),
    ):
        updated = await svc2.handle_stripe_webhook_event(
            {
                "id": "evt_canceled",
                "type": "customer.subscription.updated",
                "data": {
                    "object": {
                        "id": "sub_1",
                        "object": "subscription",
                        "customer": "cus_1",
                        "status": "canceled",
                        "metadata": {"org_id": str(org_id), "plan": "enterprise"},
                    }
                },
            },
            resolved_org_id=org_id,
        )
    assert updated["handled"] is True
    assert updated["plan"] == "free"
    assert updated["status"] == "canceled"
    assert org.plan == "free"
    assert org.settings["quotas"] == PLAN_CATALOG["free"]["quotas"]
    assert org.settings["billing"]["stripe_customer_id"] == "cus_1"
    assert org.settings["billing"]["stripe_subscription_id"] == "sub_1"


@pytest.mark.asyncio
async def test_replay_webhook_delivery_supports_stripe_without_double_commit() -> None:
    org_id = uuid.uuid4()
    org = Organization(id=org_id, name="Acme", slug="acme", plan="free", settings={})
    session = AsyncMock()
    session.get = AsyncMock(return_value=org)
    delivery = SimpleNamespace(
        provider="stripe",
        event_type="checkout.session.completed",
        endpoint_path="/api/v1/webhooks/stripe",
        payload={"id": "evt_dlq_1", "type": "checkout.session.completed", "data": {"object": {}}},
        headers={},
    )
    with patch.object(
        BillingService,
        "handle_stripe_webhook_event",
        new=AsyncMock(return_value={"handled": True}),
    ) as handler_mock:
        await replay_webhook_delivery(session, org_id, delivery)

    handler_mock.assert_awaited_once()
    assert handler_mock.await_args.kwargs["commit"] is False
    assert handler_mock.await_args.kwargs["resolved_org_id"] == org_id


@pytest.mark.asyncio
async def test_exchange_oidc_code_rejects_unverified_email_bad_nonce_bad_aud_and_expired() -> None:
    org_id = uuid.uuid4()
    cfg = OrgSSOConfig(
        org_id=org_id,
        enabled=True,
        protocol="oidc",
        issuer_url="https://idp.acme.example/oauth2",
        client_id="client-expected",
    )
    svc = SSOService(AsyncMock())

    def _mock_client(id_token: str) -> MagicMock:
        resp = MagicMock()
        resp.status_code = 200
        resp.json.return_value = {"id_token": id_token}
        client_inst = AsyncMock()
        client_inst.post = AsyncMock(return_value=resp)
        cm = MagicMock()
        cm.__aenter__ = AsyncMock(return_value=client_inst)
        cm.__aexit__ = AsyncMock(return_value=False)
        return cm

    # Unverified email must be rejected with 403-equivalent SSOForbiddenDomainError
    unverified_tok = _fake_id_token(
        {
            "email": "admin@acme.example",
            "email_verified": False,
            "aud": "client-expected",
            "nonce": "nonce-1",
            "exp": int(time.time()) + 300,
        }
    )
    with (
        patch(
            "app.services.sso_service.httpx.AsyncClient",
            return_value=_mock_client(unverified_tok),
        ),
        pytest.raises(SSOForbiddenDomainError, match="not verified"),
    ):
        await svc.exchange_oidc_code(
            cfg,
            code="c1",
            redirect_uri="https://app.example/cb",
            client_secret="sec",
            expected_nonce="nonce-1",
        )

    # Nonce mismatch -> SSOValidationError
    bad_nonce_tok = _fake_id_token(
        {
            "email": "user@acme.example",
            "email_verified": True,
            "aud": "client-expected",
            "nonce": "wrong-nonce",
            "exp": int(time.time()) + 300,
        }
    )
    with (
        patch(
            "app.services.sso_service.httpx.AsyncClient",
            return_value=_mock_client(bad_nonce_tok),
        ),
        pytest.raises(SSOValidationError, match="nonce mismatch"),
    ):
        await svc.exchange_oidc_code(
            cfg,
            code="c2",
            redirect_uri="https://app.example/cb",
            client_secret="sec",
            expected_nonce="nonce-1",
        )

    # Audience mismatch -> SSOProviderError
    bad_aud_tok = _fake_id_token(
        {
            "email": "user@acme.example",
            "email_verified": True,
            "aud": "other-client",
            "nonce": "nonce-1",
            "exp": int(time.time()) + 300,
        }
    )
    with (
        patch("app.services.sso_service.httpx.AsyncClient", return_value=_mock_client(bad_aud_tok)),
        pytest.raises(SSOProviderError, match="audience mismatch"),
    ):
        await svc.exchange_oidc_code(
            cfg,
            code="c3",
            redirect_uri="https://app.example/cb",
            client_secret="sec",
            expected_nonce="nonce-1",
        )

    # Expired id_token -> SSOProviderError
    expired_tok = _fake_id_token(
        {
            "email": "user@acme.example",
            "email_verified": True,
            "aud": "client-expected",
            "nonce": "nonce-1",
            "exp": int(time.time()) - 3600,
        }
    )
    with (
        patch("app.services.sso_service.httpx.AsyncClient", return_value=_mock_client(expired_tok)),
        pytest.raises(SSOProviderError, match="expired"),
    ):
        await svc.exchange_oidc_code(
            cfg,
            code="c4",
            redirect_uri="https://app.example/cb",
            client_secret="sec",
            expected_nonce="nonce-1",
        )
