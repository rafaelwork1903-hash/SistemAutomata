"""Fase 2B E2E coverage: OAuth2 RBAC, callback persistence, Vault encryption, replay & RLS."""

from __future__ import annotations

import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

from sqlalchemy import select

from app.connectors.base import ConnectorContext
from app.core.crypto import decrypt_secret
from app.core.security import create_access_token
from app.db.models import AuditLog, Integration, Membership, User
from app.db.session import tenant_session


async def _make_role_auth(org_id: str, role: str) -> tuple[dict[str, str], str]:
    suffix = uuid.uuid4().hex[:10]
    user = User(
        email=f"{role.lower()}-{suffix}@fase2b.example",
        password_hash="not-used-in-api-tests",
        full_name=f"Fase2B {role}",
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


def _mock_httpx_post(payload: dict) -> MagicMock:
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_response = MagicMock()
    mock_response.raise_for_status = MagicMock()
    mock_response.json.return_value = payload
    mock_client.post.return_value = mock_response
    return mock_client


async def test_oauth_admin_endpoints_enforce_rbac(tenant) -> None:
    client, owner_auth = tenant["client"], tenant["auth"]
    member_auth, _ = await _make_role_auth(tenant["org_id"], "MEMBER")
    viewer_auth, _ = await _make_role_auth(tenant["org_id"], "VIEWER")
    admin_auth, _ = await _make_role_auth(tenant["org_id"], "ADMIN")
    fake_id = str(uuid.uuid4())

    with patch.multiple(
        "app.services.oauth_service.settings",
        linear_oauth_client_id="lin-client",
        linear_oauth_client_secret="lin-secret",
    ):
        for forbidden_auth in (member_auth, viewer_auth):
            assert (
                await client.get("/api/v1/oauth/providers", headers=forbidden_auth)
            ).status_code == 403
            assert (
                await client.get("/api/v1/oauth/linear/authorize", headers=forbidden_auth)
            ).status_code == 403
            assert (
                await client.post(
                    f"/api/v1/oauth/linear/{fake_id}/refresh", headers=forbidden_auth
                )
            ).status_code == 403

        for allowed_auth in (admin_auth, owner_auth):
            providers_resp = await client.get("/api/v1/oauth/providers", headers=allowed_auth)
            assert providers_resp.status_code == 200
            providers = providers_resp.json()
            assert {p["provider"] for p in providers} == {"github", "slack", "linear", "gmail"}
            linear_meta = next(p for p in providers if p["provider"] == "linear")
            assert linear_meta["configured"] is True

            auth_resp = await client.get("/api/v1/oauth/linear/authorize", headers=allowed_auth)
            assert auth_resp.status_code == 200
            assert "state" in auth_resp.json()
            assert "lin-secret" not in auth_resp.text


async def test_oauth_full_flow_vault_encryption_audit_replay_and_refresh(tenant) -> None:
    client, auth = tenant["client"], tenant["auth"]

    with patch.multiple(
        "app.services.oauth_service.settings",
        linear_oauth_client_id="lin-client-id",
        linear_oauth_client_secret="lin-client-secret",
        oauth_redirect_base_url="http://localhost:8000",
        frontend_base_url="http://localhost:3000",
    ):
        auth_resp = await client.get(
            "/api/v1/oauth/linear/authorize",
            headers=auth,
            params={"name": "Linear Workspace OAuth"},
        )
        assert auth_resp.status_code == 200
        state = auth_resp.json()["state"]

        token_client = _mock_httpx_post(
            {
                "access_token": "lin_oauth_access_1234",
                "refresh_token": "lin_oauth_refresh_5678",
                "token_type": "Bearer",
                "scope": "read write",
                "expires_in": 3600,
            }
        )
        with patch("app.services.oauth_service.httpx.AsyncClient", return_value=token_client):
            cb_resp = await client.get(
                "/api/v1/oauth/linear/callback",
                params={"code": "valid-auth-code", "state": state, "response_mode": "json"},
            )
        assert cb_resp.status_code == 200, cb_resp.text
        cb_body = cb_resp.json()
        assert cb_body["provider"] == "linear"
        assert cb_body["name"] == "Linear Workspace OAuth"
        assert cb_body["status"] == "connected"
        assert "lin_oauth_access_1234" not in cb_resp.text
        assert "lin_oauth_refresh_5678" not in cb_resp.text

        integration_id = uuid.UUID(cb_body["id"])

        # Replay of the exact same state must be rejected (single-use nonce).
        replay_resp = await client.get(
            "/api/v1/oauth/linear/callback",
            params={"code": "valid-auth-code", "state": state, "response_mode": "json"},
        )
        assert replay_resp.status_code == 400

        # Verify persisted row, Vault AES-256-GCM encryption, ConnectorContext extraction & AuditLog.
        async with tenant_session(tenant["org_id"]) as session:
            integration = await session.get(Integration, integration_id)
            assert integration is not None
            assert integration.org_id == uuid.UUID(tenant["org_id"])
            assert integration.config["auth_mode"] == "oauth2"
            assert "lin_oauth_access_1234" not in json.dumps(integration.config)
            assert integration.secret_envelope is not None
            assert integration.secret_envelope.startswith("v1:")

            decrypted = json.loads(decrypt_secret(tenant["org_id"], integration.secret_envelope))
            assert decrypted["access_token"] == "lin_oauth_access_1234"
            assert decrypted["refresh_token"] == "lin_oauth_refresh_5678"

            ctx = ConnectorContext(
                org_id=tenant["org_id"],
                provider="linear",
                config=integration.config,
                secret_envelope=integration.secret_envelope,
            )
            assert ctx.secret() == "lin_oauth_access_1234"

            connected_logs = (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == "integration.oauth_connected",
                        AuditLog.resource_id == str(integration_id),
                    )
                )
            ).scalars().all()
            assert len(connected_logs) == 1
            assert str(connected_logs[0].actor_user_id) == tenant["user_id"]

        # Cross-provider refresh route must be rejected.
        wrong_provider = await client.post(
            f"/api/v1/oauth/slack/{integration_id}/refresh", headers=auth
        )
        assert wrong_provider.status_code == 400

        # Valid refresh rotates secret_envelope and records integration.oauth_refreshed.
        refresh_client = _mock_httpx_post(
            {
                "access_token": "lin_oauth_access_rotated_9999",
                "token_type": "Bearer",
                "scope": "read write",
                "expires_in": 7200,
            }
        )
        with patch("app.services.oauth_service.httpx.AsyncClient", return_value=refresh_client):
            ref_resp = await client.post(
                f"/api/v1/oauth/linear/{integration_id}/refresh", headers=auth
            )
        assert ref_resp.status_code == 200, ref_resp.text
        assert "lin_oauth_access_rotated_9999" not in ref_resp.text

        async with tenant_session(tenant["org_id"]) as session:
            refreshed = await session.get(Integration, integration_id)
            assert refreshed is not None
            decrypted_after = json.loads(
                decrypt_secret(tenant["org_id"], refreshed.secret_envelope or "")
            )
            assert decrypted_after["access_token"] == "lin_oauth_access_rotated_9999"
            # Original refresh_token preserved when provider omits a new one.
            assert decrypted_after["refresh_token"] == "lin_oauth_refresh_5678"

            refresh_logs = (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == "integration.oauth_refreshed",
                        AuditLog.resource_id == str(integration_id),
                    )
                )
            ).scalars().all()
            assert len(refresh_logs) == 1
            assert str(refresh_logs[0].actor_user_id) == tenant["user_id"]


async def test_oauth_integrations_are_rls_isolated_between_tenants(
    tenant, second_tenant
) -> None:
    with patch.multiple(
        "app.services.oauth_service.settings",
        linear_oauth_client_id="lin-client-id",
        linear_oauth_client_secret="lin-client-secret",
    ):
        auth_resp = await tenant["client"].get(
            "/api/v1/oauth/linear/authorize", headers=tenant["auth"]
        )
        assert auth_resp.status_code == 200
        state = auth_resp.json()["state"]

        token_client = _mock_httpx_post(
            {
                "access_token": "lin_tenant_a_secret",
                "refresh_token": "lin_tenant_a_refresh",
                "token_type": "Bearer",
                "scope": "read",
                "expires_in": 3600,
            }
        )
        with patch("app.services.oauth_service.httpx.AsyncClient", return_value=token_client):
            cb_resp = await tenant["client"].get(
                "/api/v1/oauth/linear/callback",
                params={"code": "tenant-a-code", "state": state, "response_mode": "json"},
            )
        assert cb_resp.status_code == 200
        integration_id = cb_resp.json()["id"]

        # Second tenant cannot list or refresh tenant A's OAuth integration.
        other_list = await second_tenant["client"].get(
            "/api/v1/integrations", headers=second_tenant["auth"]
        )
        assert other_list.status_code == 200
        assert all(item["id"] != integration_id for item in other_list.json())

        cross_refresh = await second_tenant["client"].post(
            f"/api/v1/oauth/linear/{integration_id}/refresh",
            headers=second_tenant["auth"],
        )
        assert cross_refresh.status_code == 404
