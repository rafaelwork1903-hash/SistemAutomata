"""Unit coverage for Fase 2B: OAuth2 flows for GitHub, Slack, Linear, Google/Gmail."""

from __future__ import annotations

import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.security import (
    TOKEN_TYPE_OAUTH_STATE,
    create_oauth_state_token,
    decode_token,
)
from app.services.oauth_service import (
    OAUTH_REFRESHABLE,
    OAuthService,
)


def _make_session() -> MagicMock:
    session = MagicMock()
    session.add = MagicMock()
    session.flush = AsyncMock()
    session.get = AsyncMock(return_value=None)

    # Create a mock result that has scalar_one_or_none
    mock_result = MagicMock()
    mock_result.scalar_one_or_none = MagicMock(return_value=None)
    mock_result.scalar_one = MagicMock()

    # execute should return an awaitable that resolves to mock_result
    async def mock_execute(*args, **kwargs):
        return mock_result

    session.execute = mock_execute
    return session


class TestOAuthStateToken:
    def test_create_and_decode_state_token_roundtrip(self) -> None:
        state = create_oauth_state_token(
            user_id="user-123",
            org_id="org-456",
            provider="github",
            nonce="test-nonce-123",
            integration_name="GitHub OAuth",
        )
        claims = decode_token(state, expected_type=TOKEN_TYPE_OAUTH_STATE)
        assert claims["sub"] == "user-123"
        assert claims["org_id"] == "org-456"
        assert claims["provider"] == "github"
        assert claims["nonce"] == "test-nonce-123"
        assert claims["integration_name"] == "GitHub OAuth"
        assert claims["type"] == TOKEN_TYPE_OAUTH_STATE

    def test_decode_state_wrong_type_raises(self) -> None:
        access = create_oauth_state_token(
            user_id="user-123",
            org_id="org-456",
            provider="github",
            nonce="test-nonce-123",
        )
        # Manually tamper to change type
        import jwt

        from app.core.config import settings
        payload = jwt.decode(access, settings.jwt_secret_key, algorithms=[settings.jwt_algorithm])
        payload["type"] = "access"
        tampered = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
        with pytest.raises(jwt.InvalidTokenError):
            decode_token(tampered, expected_type=TOKEN_TYPE_OAUTH_STATE)


class TestOAuthServiceCatalog:
    def test_list_providers_returns_four_providers(self) -> None:
        providers = OAuthService.list_providers()
        assert len(providers) == 4
        provider_names = {p["provider"] for p in providers}
        assert provider_names == {"github", "slack", "linear", "gmail"}
        for p in providers:
            assert "configured" in p
            assert "supports_refresh" in p
            assert "default_scopes" in p
            assert "authorize_url" in p

    def test_list_providers_refreshable_matches_refreshable_set(self) -> None:
        providers = OAuthService.list_providers()
        refreshable = {p["provider"] for p in providers if p["supports_refresh"]}
        assert refreshable == OAUTH_REFRESHABLE

    def test_require_credentials_raises_when_missing(self) -> None:
        with patch.multiple(
            "app.services.oauth_service.settings",
            github_oauth_client_id="",
            github_oauth_client_secret="",
        ):
            with pytest.raises(Exception) as exc_info:
                OAuthService._require_credentials("github")
            assert exc_info.value.status_code == 503
            assert "no configurado" in exc_info.value.detail


class TestExtractAccessToken:
    def test_extract_from_oauth_json(self) -> None:
        payload = json.dumps({"access_token": "gho_abc123", "refresh_token": "refresh_123", "token_type": "Bearer"})
        assert OAuthService.extract_access_token(payload) == "gho_abc123"

    def test_extract_from_plain_pat(self) -> None:
        assert OAuthService.extract_access_token("sk_live_abcdef123456") == "sk_live_abcdef123456"

    def test_extract_empty_returns_empty(self) -> None:
        assert OAuthService.extract_access_token("") == ""
        assert OAuthService.extract_access_token("   ") == ""

    def test_extract_invalid_json_returns_plain(self) -> None:
        assert OAuthService.extract_access_token("{not json}") == "{not json}"

    def test_extract_non_dict_json_returns_plain(self) -> None:
        assert OAuthService.extract_access_token("[]") == "[]"
        assert OAuthService.extract_access_token('"string"') == '"string"'


class TestOAuthServiceBuildAuthorizeUrl:
    async def test_build_authorize_url_github(self) -> None:
        session = _make_session()
        org_id = uuid.uuid4()
        service = OAuthService(session, org_id)

        with patch.multiple(
            "app.services.oauth_service.settings",
            github_oauth_client_id="gh_client_123",
            github_oauth_client_secret="gh_secret_123",
            oauth_redirect_base_url="http://localhost:8000",
            oauth_state_ttl_seconds=600,
        ), patch("app.services.oauth_service.create_oauth_state_token", return_value="signed-state-token"), patch(
            "app.services.oauth_service._store_nonce", new=AsyncMock()
        ):
            result = await service.build_authorize_url("github", user_id="user-1", integration_name="GitHub OAuth")

        assert result["provider"] == "github"
        assert "github.com/login/oauth/authorize" in result["authorize_url"]
        assert "client_id=gh_client_123" in result["authorize_url"]
        assert "redirect_uri=http%3A%2F%2Flocalhost%3A8000%2Fapi%2Fv1%2Foauth%2Fgithub%2Fcallback" in result["authorize_url"]
        # urllib.parse.urlencode uses + for spaces in query strings
        assert "scope=repo+read%3Auser" in result["authorize_url"]
        assert result["state"] == "signed-state-token"
        assert result["expires_in"] == 600

    async def test_build_authorize_url_gmail_includes_access_type_offline(self) -> None:
        session = _make_session()
        org_id = uuid.uuid4()
        service = OAuthService(session, org_id)

        with patch.multiple(
            "app.services.oauth_service.settings",
            google_oauth_client_id="gg_client_123",
            google_oauth_client_secret="gg_secret_123",
            oauth_redirect_base_url="http://localhost:8000",
            oauth_state_ttl_seconds=600,
        ), patch("app.services.oauth_service.create_oauth_state_token", return_value="signed-state-token"), patch(
            "app.services.oauth_service._store_nonce", new=AsyncMock()
        ):
            result = await service.build_authorize_url("gmail", user_id="user-1")

        assert "accounts.google.com/o/oauth2/v2/auth" in result["authorize_url"]
        assert "access_type=offline" in result["authorize_url"]
        assert "prompt=consent" in result["authorize_url"]
        assert "response_type=code" in result["authorize_url"]

    async def test_build_authorize_url_unknown_provider_raises(self) -> None:
        session = _make_session()
        org_id = uuid.uuid4()
        service = OAuthService(session, org_id)
        with pytest.raises(Exception) as exc_info:
            await service.build_authorize_url("unknown", user_id="user-1")
        assert exc_info.value.status_code == 400
        assert "no soportado" in exc_info.value.detail


class TestOAuthServiceHandleCallback:
    async def test_handle_callback_validates_state_and_exchanges_code(self) -> None:
        session = _make_session()
        org_id = uuid.uuid4()
        service = OAuthService(session, org_id)

        # Create a valid state token (user_id must be valid UUID for created_by)
        user_id_str = str(uuid.uuid4())
        state = create_oauth_state_token(
            user_id=user_id_str,
            org_id=str(org_id),
            provider="github",
            nonce="valid-nonce-123",
            integration_name="GitHub OAuth",
        )

        with patch.multiple(
            "app.services.oauth_service.settings",
            github_oauth_client_id="gh_client_123",
            github_oauth_client_secret="gh_secret_123",
            oauth_redirect_base_url="http://localhost:8000",
        ), patch("app.services.oauth_service._consume_nonce", new=AsyncMock(return_value=True)), patch.object(
            service, "_exchange_code_for_tokens", new=AsyncMock(
                return_value={
                    "access_token": "gho_newtoken",
                    "refresh_token": "refresh_new",
                    "token_type": "Bearer",
                    "scope": "repo read:user",
                    "expires_in": 3600,
                    "login": "octocat",
                    "id": 123,
                }
            )
        ), patch("app.services.oauth_service.set_rls_org", new=AsyncMock()), patch(
            "app.services.oauth_service.encrypt_secret", return_value="encrypted-envelope"
        ), patch("app.services.audit_service.record_audit", new=AsyncMock()) as audit:
            integration = await service.handle_callback("github", code="auth-code-123", state=state)

        assert integration.provider == "github"
        assert integration.name == "GitHub OAuth"
        assert integration.status == "connected"
        assert integration.secret_envelope == "encrypted-envelope"
        assert integration.config["auth_mode"] == "oauth2"
        assert "repo" in integration.config["scopes"]
        assert "read:user" in integration.config["scopes"]
        assert integration.config["oauth_account"]["login"] == "octocat"
        audit.assert_awaited_once()

    async def test_handle_callback_replay_nonce_rejected(self) -> None:
        session = _make_session()
        org_id = uuid.uuid4()
        service = OAuthService(session, org_id)

        state = create_oauth_state_token(
            user_id="user-1",
            org_id=str(org_id),
            provider="github",
            nonce="replay-nonce",
        )

        with patch("app.services.oauth_service._consume_nonce", new=AsyncMock(return_value=False)), pytest.raises(
            Exception
        ) as exc_info:
            await service.handle_callback("github", code="code", state=state)
        assert exc_info.value.status_code == 400
        assert "replay" in exc_info.value.detail

    async def test_handle_callback_provider_mismatch_rejected(self) -> None:
        session = _make_session()
        org_id = uuid.uuid4()
        service = OAuthService(session, org_id)

        state = create_oauth_state_token(
            user_id="user-1",
            org_id=str(org_id),
            provider="github",
            nonce="mismatch-nonce",
        )

        with patch("app.services.oauth_service._consume_nonce", new=AsyncMock(return_value=True)), pytest.raises(
            Exception
        ) as exc_info:
            await service.handle_callback("slack", code="code", state=state)
        assert exc_info.value.status_code == 400
        assert "no coincide" in exc_info.value.detail

    async def test_handle_callback_org_mismatch_rejected(self) -> None:
        session = _make_session()
        org_id = uuid.uuid4()
        other_org = uuid.uuid4()
        service = OAuthService(session, org_id)

        state = create_oauth_state_token(
            user_id="user-1",
            org_id=str(other_org),
            provider="github",
            nonce="org-mismatch-nonce",
        )

        with patch("app.services.oauth_service._consume_nonce", new=AsyncMock(return_value=True)), pytest.raises(
            Exception
        ) as exc_info:
            await service.handle_callback("github", code="code", state=state)
        assert exc_info.value.status_code == 400
        assert "no pertenece" in exc_info.value.detail


class TestOAuthServiceRefresh:
    async def test_refresh_integration_token_github(self) -> None:
        session = _make_session()
        org_id = uuid.uuid4()
        service = OAuthService(session, org_id)

        integration_id = uuid.uuid4()
        # Mock existing integration with refresh token
        existing = SimpleNamespace(
            id=integration_id,
            org_id=org_id,
            provider="linear",
            name="Linear OAuth",
            config={"scopes": ["read", "write"]},
            secret_envelope="encrypted-old",
            status="connected",
        )
        session.get = AsyncMock(return_value=existing)

        with patch("app.services.oauth_service.decrypt_secret", return_value=json.dumps({
            "access_token": "lin_old",
            "refresh_token": "refresh_old",
            "token_type": "Bearer",
            "scope": "read write",
        })), patch("app.services.oauth_service.OAuthService._client_id_for", return_value="lin_client"), patch(
            "app.services.oauth_service.OAuthService._client_secret_for", return_value="lin_secret"
        ), patch("app.services.oauth_service.httpx.AsyncClient") as client_class, patch(
            "app.services.oauth_service.set_rls_org", new=AsyncMock()), patch(
            "app.services.oauth_service.encrypt_secret", return_value="encrypted-new"
        ), patch("app.services.audit_service.record_audit", new=AsyncMock()) as audit:

            mock_client = AsyncMock()
            mock_client.__aenter__.return_value = mock_client
            mock_response = MagicMock()
            mock_response.raise_for_status = MagicMock()
            mock_response.json.return_value = {
                "access_token": "lin_new",
                "refresh_token": "refresh_new",
                "token_type": "Bearer",
                "scope": "read write",
                "expires_in": 3600,
            }
            mock_client.post.return_value = mock_response
            client_class.return_value = mock_client

            integration = await service.refresh_integration_token(integration_id)

        assert integration.id == integration_id
        assert integration.secret_envelope == "encrypted-new"
        assert integration.config["token_expires_at"] is not None
        audit.assert_awaited_once()

    async def test_refresh_unsupported_provider_raises(self) -> None:
        session = _make_session()
        org_id = uuid.uuid4()
        service = OAuthService(session, org_id)

        integration_id = uuid.uuid4()
        existing = SimpleNamespace(
            id=integration_id,
            org_id=org_id,
            provider="github",  # in OAUTH_PROVIDERS but not in OAUTH_REFRESHABLE
            config={},
            secret_envelope="encrypted",
            status="connected",
        )
        session.get = AsyncMock(return_value=existing)

        with pytest.raises(Exception) as exc_info:
            await service.refresh_integration_token(integration_id)
        assert exc_info.value.status_code == 400
        assert "no soporta refresh" in exc_info.value.detail

    async def test_refresh_no_refresh_token_raises(self) -> None:
        session = _make_session()
        org_id = uuid.uuid4()
        service = OAuthService(session, org_id)

        integration_id = uuid.uuid4()
        existing = SimpleNamespace(
            id=integration_id,
            org_id=org_id,
            provider="linear",
            config={},
            secret_envelope="encrypted",
            status="connected",
        )
        session.get = AsyncMock(return_value=existing)

        with patch("app.services.oauth_service.decrypt_secret", return_value=json.dumps({
            "access_token": "gho_old",
            "token_type": "Bearer",
            "scope": "repo",
        })), patch("app.services.oauth_service.set_rls_org", new=AsyncMock()), pytest.raises(
            Exception
        ) as exc_info:
            await service.refresh_integration_token(integration_id)
        assert exc_info.value.status_code == 400
        assert "refresh_token almacenado" in exc_info.value.detail


__all__ = [
    "TestExtractAccessToken",
    "TestOAuthServiceBuildAuthorizeUrl",
    "TestOAuthServiceCatalog",
    "TestOAuthServiceHandleCallback",
    "TestOAuthServiceRefresh",
    "TestOAuthStateToken",
]