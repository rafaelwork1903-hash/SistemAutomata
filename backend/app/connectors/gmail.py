"""Gmail API connector (OAuth2 bearer auth, MIME sending, message search)."""

import base64
from email.message import EmailMessage
from urllib.parse import quote

from app.connectors.base import BaseConnector, ConnectorError, ConnectorResult
from app.core.config import settings


class GmailConnector(BaseConnector):
    """Gmail REST connector authenticated with an OAuth2 access token."""

    provider = "gmail"
    base_url = settings.gmail_api_url
    auth_style = "bearer"

    async def health_check(self) -> ConnectorResult:
        """Verify credentials by reading the mailbox profile."""
        return await self.get("/gmail/v1/users/me/profile")

    async def send_message(
        self, to: str, subject: str, body: str, cc: list[str] | None = None
    ) -> ConnectorResult:
        """Send an RFC 2822 message through the Gmail API."""
        _validate_headers(to, subject, *(cc or ()))
        message = EmailMessage()
        message["To"] = to
        message["Subject"] = subject
        if cc:
            message["Cc"] = ", ".join(cc)
        message.set_content(body)
        raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
        return await self.post("/gmail/v1/users/me/messages/send", json={"raw": raw})

    async def list_messages(self, query: str = "is:unread", max_results: int = 20) -> ConnectorResult:
        """Search messages; data holds lightweight id/threadId entries."""
        return await self.get(
            "/gmail/v1/users/me/messages",
            params={"q": query, "maxResults": max_results},
        )

    async def get_message(self, message_id: str) -> ConnectorResult:
        """Fetch one full message (metadata plus base64url body parts)."""
        return await self.get(f"/gmail/v1/users/me/messages/{quote(message_id, safe='')}")


def _validate_headers(*values: str) -> None:
    """Reject header values that would break RFC 2822 (header injection)."""
    for value in values:
        if "\r" in value or "\n" in value:
            raise ConnectorError("Gmail message headers must not contain line breaks")


__all__ = ["GmailConnector"]
