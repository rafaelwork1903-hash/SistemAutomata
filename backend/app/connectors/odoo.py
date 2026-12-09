"""Odoo JSON-RPC connector.

Odoo exposes its API through a JSON-RPC endpoint (``/jsonrpc``) with the
``common`` (authentication) and ``object`` (``execute_kw``) services. This
standalone connector authenticates per call and returns the shared
``ConnectorResult`` envelope; transport failures raise typed errors.
"""

from typing import Any

import httpx

from app.connectors.base import (
    ConnectorAuthError,
    ConnectorContext,
    ConnectorError,
    ConnectorRateLimitError,
    ConnectorResult,
    ConnectorUnavailableError,
)
from app.core.config import settings


class OdooConnector:
    """JSON-RPC client for one organization's Odoo instance."""

    provider = "odoo"

    def __init__(self, context: ConnectorContext, client: httpx.AsyncClient | None = None):
        self.context = context
        self._client = client
        self._owns_client = client is None

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    @property
    def host(self) -> str:
        """Instance root URL, e.g. ``https://mycompany.odoo.com``."""
        host = str(self.context.config.get("host") or "").rstrip("/")
        if not host:
            raise ConnectorError(f"{self.provider}: missing 'host' in integration config")
        if not host.startswith(("http://", "https://")):
            raise ConnectorError(f"{self.provider}: 'host' must be an http(s) URL")
        return host

    @property
    def database(self) -> str:
        """Odoo database name from the integration config."""
        database = str(self.context.config.get("database") or "")
        if not database:
            raise ConnectorError(f"{self.provider}: missing 'database' in integration config")
        return database

    def _credentials(self) -> tuple[str, str]:
        """Parse the vault secret: ``LOGIN:PASSWORD`` or a bare API key."""
        secret = self.context.secret()
        if ":" in secret:
            login, password = secret.split(":", 1)
            return login, password
        login = str(self.context.config.get("login") or self.context.config.get("username") or "")
        if not login:
            raise ConnectorAuthError(
                f"{self.provider}: secret must be 'LOGIN:PASSWORD' or set 'login' in config"
            )
        return login, secret

    @property
    def client(self) -> httpx.AsyncClient:
        """Lazily created JSON-RPC HTTP client owned by this connector."""
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(settings.odoo_api_timeout_seconds, connect=10.0),
                headers={"Content-Type": "application/json", "User-Agent": "SistemAutomata/0.1"},
            )
            self._owns_client = True
        return self._client

    # ------------------------------------------------------------------
    # JSON-RPC plumbing
    # ------------------------------------------------------------------

    async def jsonrpc(self, service: str, method: str, args: list[Any]) -> ConnectorResult:
        """POST one JSON-RPC call; JSON-RPC ``error`` payloads mark ``ok=False``."""
        payload = {
            "jsonrpc": "2.0",
            "method": "call",
            "params": {"service": service, "method": method, "args": args},
            "id": 1,
        }
        try:
            response = await self.client.post(f"{self.host}/jsonrpc", json=payload)
        except httpx.TimeoutException as exc:
            raise ConnectorUnavailableError(f"{self.provider} timeout: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ConnectorUnavailableError(f"{self.provider} unavailable: {exc}") from exc

        if response.status_code == 429:
            raise ConnectorRateLimitError(f"{self.provider} rate limited")
        if response.status_code in (401, 403):
            raise ConnectorAuthError(f"{self.provider} rejected credentials ({response.status_code})")

        result = ConnectorResult.from_response(response)
        return _without_rpc_error(result)

    async def health_check(self) -> ConnectorResult:
        """Verify reachability with the unauthenticated ``common.version`` call."""
        try:
            return await self.jsonrpc("common", "version", [])
        except ConnectorError as exc:
            return ConnectorResult(ok=False, error=str(exc))

    # ------------------------------------------------------------------
    # Object service operations
    # ------------------------------------------------------------------

    async def search_read(
        self, model: str, domain: list[Any], fields: list[str], limit: int = 50
    ) -> ConnectorResult:
        """Authenticate and run ``search_read``; data holds record dicts."""
        return await self._call_with_auth(model, "search_read", [domain], {"fields": fields, "limit": limit})

    async def create_record(self, model: str, values: dict[str, Any]) -> ConnectorResult:
        """Authenticate and ``create`` one record; data holds the new id."""
        return await self._call_with_auth(model, "create", [values])

    async def write_record(self, model: str, record_id: int, values: dict[str, Any]) -> ConnectorResult:
        """Authenticate and ``write`` updates onto a record id."""
        return await self._call_with_auth(model, "write", [[record_id], values])

    async def fields_get(
        self, model: str, attributes: list[str] | None = None
    ) -> ConnectorResult:
        """Inspect field metadata of an Odoo model."""
        attrs = attributes or ["string", "type", "required"]
        return await self._call_with_auth(model, "fields_get", [], {"attributes": attrs})

    async def _call_with_auth(self, model: str, method: str, *args: Any) -> ConnectorResult:
        """Login then dispatch ``execute_kw`` with the caller's credentials."""
        login, password = self._credentials()
        uid = await self._authenticate(login, password)
        return await self.jsonrpc(
            "object",
            "execute_kw",
            [self.database, uid, password, model, method, *args],
        )

    async def _authenticate(self, login: str, password: str) -> int:
        """Resolve the numeric user id; raises ``ConnectorAuthError`` on failure."""
        result = await self.jsonrpc("common", "login", [self.database, login, password])
        uid = result.data
        if not isinstance(uid, int) or uid <= 0:
            raise ConnectorAuthError(
                f"{self.provider} authentication failed (check database and credentials)"
            )
        return uid

    async def close(self) -> None:
        """Release the owned HTTP client."""
        if self._client is not None and self._owns_client:
            await self._client.aclose()
            self._client = None


def _without_rpc_error(result: ConnectorResult) -> ConnectorResult:
    """Translate a JSON-RPC ``error`` payload into an ``ok=False`` result and unwrap ``result``."""
    payload = result.data
    if result.ok and isinstance(payload, dict):
        if payload.get("error"):
            error = payload["error"]
            detail = error.get("data") if isinstance(error, dict) and isinstance(error.get("data"), dict) else {}
            message = str(error.get("message") or detail.get("message") or "JSON-RPC error") if isinstance(error, dict) else str(error)
            return ConnectorResult(
                ok=False, data=payload, error=message, status_code=result.status_code
            )
        if "result" in payload:
            return ConnectorResult(
                ok=True, data=payload["result"], status_code=result.status_code
            )
    return result


__all__ = ["OdooConnector"]
