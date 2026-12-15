"""Base contract for every external-system connector.

A connector is a thin, stateless-per-call adapter built around one
``httpx.AsyncClient``. Credentials are provided per organization from the
encrypted vault (``Integration.secret_envelope``) — connectors never log
or persist secrets.
"""

import abc
from dataclasses import dataclass, field
from typing import Any, Self

import httpx

from app.core.crypto import decrypt_secret, extract_access_token, mask_secret

DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=10.0)


class ConnectorError(Exception):
    """Base error for all connector failures."""


class ConnectorAuthError(ConnectorError):
    """Credentials missing, expired or rejected (HTTP 401/403)."""


class ConnectorRateLimitError(ConnectorError):
    """Remote API answered 429."""


class ConnectorUnavailableError(ConnectorError):
    """Network failure, timeout or 5xx from the remote system."""


@dataclass
class ConnectorResult:
    """Normalized response envelope returned by connector calls."""

    ok: bool
    data: Any = None
    error: str | None = None
    status_code: int | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_response(cls, response: httpx.Response) -> "ConnectorResult":
        try:
            payload: Any = response.json()
        except ValueError:
            payload = response.text
        if response.is_success:
            return cls(ok=True, data=payload, status_code=response.status_code)
        return cls(ok=False, data=payload, error=response.text[:500], status_code=response.status_code)


@dataclass
class ConnectorContext:
    """Per-organization connection parameters."""

    org_id: str
    provider: str
    config: dict[str, Any] = field(default_factory=dict)
    secret_envelope: str | None = None

    def secret(self) -> str:
        """Decrypt and return the connector credential (API key or OAuth2 access_token)."""
        if not self.secret_envelope:
            raise ConnectorAuthError(f"No credential stored for {self.provider}")
        return extract_access_token(decrypt_secret(self.org_id, self.secret_envelope))

    def masked_secret(self) -> str:
        if not self.secret_envelope:
            return ""
        try:
            return mask_secret(self.secret())
        except Exception:  # noqa: BLE001 - masking must never raise
            return ""


class BaseConnector(abc.ABC):
    """Common lifecycle for all connectors."""

    provider: str = "base"
    base_url: str = ""
    auth_style: str = "bearer"  # bearer | token_header | query | none

    def __init__(self, context: ConnectorContext, client: httpx.AsyncClient | None = None):
        self.context = context
        self._client = client
        self._owns_client = client is None

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = httpx.AsyncClient(
                base_url=self.base_url,
                timeout=DEFAULT_TIMEOUT,
                headers=self.default_headers(),
            )
        return self._client

    def default_headers(self) -> dict[str, str]:
        """Headers applied to every request (auth resolved per style)."""
        headers = {"Accept": "application/json", "User-Agent": "SistemAutomata/0.1"}
        if self.auth_style == "bearer":
            token = self.context.secret()
            headers["Authorization"] = f"Bearer {token}"
        return headers

    def auth_params(self) -> dict[str, str]:
        """Query parameters when the API expects key-in-URL auth."""
        return {}

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> ConnectorResult:
        """Execute a request translating transport errors into typed errors."""
        merged_params = {**self.auth_params(), **(params or {})}
        try:
            response = await self.client.request(
                method,
                path,
                json=json,
                params=merged_params or None,
                headers=headers,
            )
        except httpx.TimeoutException as exc:
            raise ConnectorUnavailableError(f"{self.provider} timeout: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ConnectorUnavailableError(f"{self.provider} unavailable: {exc}") from exc

        if response.status_code == 429:
            raise ConnectorRateLimitError(f"{self.provider} rate limited")
        if response.status_code in (401, 403):
            raise ConnectorAuthError(f"{self.provider} rejected credentials ({response.status_code})")
        return ConnectorResult.from_response(response)

    async def get(self, path: str, **kwargs: Any) -> ConnectorResult:
        return await self.request("GET", path, **kwargs)

    async def post(self, path: str, **kwargs: Any) -> ConnectorResult:
        return await self.request("POST", path, **kwargs)

    async def patch(self, path: str, **kwargs: Any) -> ConnectorResult:
        return await self.request("PATCH", path, **kwargs)

    async def put(self, path: str, **kwargs: Any) -> ConnectorResult:
        return await self.request("PUT", path, **kwargs)

    async def delete(self, path: str, **kwargs: Any) -> ConnectorResult:
        return await self.request("DELETE", path, **kwargs)

    async def health_check(self) -> ConnectorResult:
        """Cheap authenticated call to verify credentials; override per API."""
        return await self.get("")

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        await self.close()

    async def close(self) -> None:
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None


__all__ = [
    "DEFAULT_TIMEOUT",
    "BaseConnector",
    "ConnectorAuthError",
    "ConnectorContext",
    "ConnectorError",
    "ConnectorRateLimitError",
    "ConnectorResult",
    "ConnectorUnavailableError",
]
