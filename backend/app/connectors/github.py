"""GitHub REST API connector (issues, comments, pull requests, repositories)."""

from typing import Any
from urllib.parse import quote

from app.connectors.base import BaseConnector, ConnectorResult
from app.core.config import settings


class GitHubConnector(BaseConnector):
    """GitHub REST connector authenticated with a personal access token."""

    provider = "github"
    base_url = settings.github_api_url
    auth_style = "bearer"

    def default_headers(self) -> dict[str, str]:
        headers = super().default_headers()
        headers["Accept"] = "application/vnd.github+json"
        headers["X-GitHub-Api-Version"] = "2022-11-28"
        return headers

    async def health_check(self) -> ConnectorResult:
        """Verify the token by reading the authenticated user."""
        return await self.get("/user")

    async def create_issue(
        self, owner: str, repo: str, title: str, body: str = "", labels: list[str] | None = None
    ) -> ConnectorResult:
        """Open an issue in ``owner/repo``; data holds the created issue."""
        payload: dict[str, Any] = {"title": title, "body": body}
        if labels:
            payload["labels"] = labels
        return await self.post(f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/issues", json=payload)

    async def add_issue_comment(self, owner: str, repo: str, issue_number: int, body: str) -> ConnectorResult:
        """Comment on an issue or pull request; data holds the comment."""
        path = f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/issues/{issue_number}/comments"
        return await self.post(path, json={"body": body})

    async def list_pull_requests(
        self, owner: str, repo: str, state: str = "open", first: int = 25
    ) -> ConnectorResult:
        """List pull requests of a repository by state."""
        path = f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/pulls"
        return await self.get(path, params={"state": state, "per_page": first})

    async def get_repository(self, owner: str, repo: str) -> ConnectorResult:
        """Fetch repository metadata."""
        return await self.get(f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}")


__all__ = ["GitHubConnector"]
