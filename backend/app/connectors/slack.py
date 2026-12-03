"""Slack Web API connector (messages, channels, DMs, reactions)."""

from typing import Any

from app.connectors.base import BaseConnector, ConnectorResult
from app.core.config import settings


class SlackConnector(BaseConnector):
    """Slack Web API connector for a bot token (``xoxb-…``)."""

    provider = "slack"
    base_url = settings.slack_api_url
    auth_style = "bearer"

    def _slack(self, result: ConnectorResult) -> ConnectorResult:
        """Slack answers HTTP 200 with ``{"ok": false}`` on API errors."""
        payload = result.data
        if result.ok and isinstance(payload, dict) and payload.get("ok") is False:
            return ConnectorResult(
                ok=False,
                data=payload,
                error=str(payload.get("error") or "Slack API error"),
                status_code=result.status_code,
                meta=result.meta,
            )
        return result

    async def health_check(self) -> ConnectorResult:
        """Verify the bot token with ``auth.test``."""
        return self._slack(await self.post("/auth.test"))

    async def post_message(
        self,
        channel: str,
        text: str,
        blocks: list[dict[str, Any]] | None = None,
        thread_ts: str | None = None,
    ) -> ConnectorResult:
        """Post a message, optionally with Block Kit blocks or in a thread."""
        payload: dict[str, Any] = {"channel": channel, "text": text}
        if blocks is not None:
            payload["blocks"] = blocks
        if thread_ts is not None:
            payload["thread_ts"] = thread_ts
        return self._slack(await self.post("/chat.postMessage", json=payload))

    async def post_ephemeral(self, channel: str, user_id: str, text: str) -> ConnectorResult:
        """Post an ephemeral message visible only to one user."""
        return self._slack(
            await self.post(
                "/chat.postEphemeral",
                json={"channel": channel, "user": user_id, "text": text},
            )
        )

    async def list_channels(self) -> ConnectorResult:
        """List workspace channels the bot can access."""
        return self._slack(
            await self.post(
                "/conversations.list",
                json={"limit": 200, "types": "public_channel,private_channel"},
            )
        )

    async def open_dm(self, user_id: str) -> ConnectorResult:
        """Open (or reuse) a DM channel; data holds the channel id."""
        result = self._slack(await self.post("/conversations.open", json={"users": user_id}))
        if result.ok and isinstance(result.data, dict):
            channel = result.data.get("channel")
            if isinstance(channel, dict) and channel.get("id"):
                result.data = channel["id"]
        return result

    async def add_reaction(self, channel: str, timestamp: str, emoji: str) -> ConnectorResult:
        """Add an emoji reaction to a message."""
        return self._slack(
            await self.post(
                "/reactions.add",
                json={"channel": channel, "timestamp": timestamp, "name": emoji.strip(":")},
            )
        )


__all__ = ["SlackConnector"]
