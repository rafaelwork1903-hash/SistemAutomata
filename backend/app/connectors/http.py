"""Generic HTTP/REST connector for arbitrary outbound API calls.

This is the executor behind the "API HTTP" workflow node: method, URL,
headers, query and JSON body come from node configuration, never from a
connector-level ``base_url``. Only absolute ``http(s)`` URLs are accepted.
"""

from typing import Any
from urllib.parse import urlparse

import httpx

from app.connectors.base import (
    BaseConnector,
    ConnectorAuthError,
    ConnectorContext,
    ConnectorError,
    ConnectorRateLimitError,
    ConnectorResult,
    ConnectorUnavailableError,
)


class GenericHTTPConnector(BaseConnector):
    """Per-call HTTP executor with optional configured header auth."""

    provider = "http"

    def __init__(self, context: ConnectorContext, client: httpx.AsyncClient | None = None):
        super().__init__(context, client)
        self.auth_style = str(context.config.get("auth_style", "none"))
        # Target URLs are always absolute; never join them against a base_url.
        self.base_url = ""

    async def call(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        json_body: Any | None = None,
        timeout: float | None = None,
    ) -> ConnectorResult:
        """Execute one HTTP call against an absolute ``http(s)`` URL."""
        self._validate_url(url)
        request_kwargs: dict[str, Any] = {
            "params": params,
            "headers": self._auth_headers(headers),
        }
        if json_body is not None:
            request_kwargs["json"] = json_body
        if timeout is not None:
            request_kwargs["timeout"] = timeout
        try:
            response = await self.client.request(method.upper(), url, **request_kwargs)
        except httpx.TimeoutException as exc:
            raise ConnectorUnavailableError(f"{self.provider} timeout: {exc}") from exc
        except httpx.HTTPError as exc:
            raise ConnectorUnavailableError(f"{self.provider} unavailable: {exc}") from exc

        if response.status_code == 429:
            raise ConnectorRateLimitError(f"{self.provider} rate limited")
        if response.status_code in (401, 403):
            raise ConnectorAuthError(f"{self.provider} rejected credentials ({response.status_code})")
        return ConnectorResult.from_response(response)

    def _auth_headers(self, headers: dict[str, str] | None) -> dict[str, str]:
        """Merge per-call headers with the optional configured secret header."""
        merged = dict(headers or {})
        header_name = str(self.context.config.get("header_name") or "")
        if header_name and self.context.secret_envelope:
            merged[header_name] = self.context.secret()
        return merged

    @staticmethod
    def _validate_url(url: str) -> None:
        """Reject non-http(s) URLs and internal/private network hosts (SSRF protection)."""
        import ipaddress

        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise ConnectorError("Only absolute http(s) URLs are allowed")
        hostname = (parsed.hostname or "").strip().lower()
        if not hostname:
            raise ConnectorError("URL must include a host")
        if hostname in ("localhost", "localhost.localdomain") or hostname.endswith(".local"):
            raise ConnectorError("Requests to localhost or .local hosts are blocked")
        try:
            ip = ipaddress.ip_address(hostname)
        except ValueError:
            return
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        ):
            raise ConnectorError("Requests to private or internal IP addresses are blocked")


__all__ = ["GenericHTTPConnector"]
