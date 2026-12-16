"""External service connectors.

Public surface: the ``BaseConnector`` contract and typed errors, the
per-provider connectors, the standalone ``OdooConnector`` and
``WebPushConnector``, and the ``get_connector`` factory used by
integration services.
"""

from typing import Any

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
from app.connectors.github import GitHubConnector
from app.connectors.gmail import GmailConnector
from app.connectors.http import GenericHTTPConnector
from app.connectors.linear import LinearConnector
from app.connectors.mobile_push import MobilePushConnector, mask_push_token
from app.connectors.odoo import OdooConnector
from app.connectors.slack import SlackConnector
from app.connectors.webpush import WebPushConnector

_REGISTRY: dict[str, type[Any]] = {
    "linear": LinearConnector,
    "github": GitHubConnector,
    "slack": SlackConnector,
    "gmail": GmailConnector,
    "odoo": OdooConnector,
    "http": GenericHTTPConnector,
}


def get_connector(
    provider: str, context: ConnectorContext, client: httpx.AsyncClient | None = None
) -> Any:
    """Instantiate the connector registered for ``provider``."""
    klass = _REGISTRY.get(provider.strip().lower())
    if klass is None:
        raise ConnectorError(f"Unknown connector provider: {provider!r}")
    return klass(context, client=client)


__all__ = [
    "BaseConnector",
    "ConnectorAuthError",
    "ConnectorContext",
    "ConnectorError",
    "ConnectorRateLimitError",
    "ConnectorResult",
    "ConnectorUnavailableError",
    "GenericHTTPConnector",
    "GitHubConnector",
    "GmailConnector",
    "LinearConnector",
    "MobilePushConnector",
    "OdooConnector",
    "SlackConnector",
    "WebPushConnector",
    "get_connector",
    "mask_push_token",
]
