"""GitHub REST API connector (issues, comments, pull requests, repositories, git)."""

import base64
import logging
from typing import Any
from urllib.parse import quote

from app.connectors.base import BaseConnector, ConnectorResult
from app.core.config import settings

logger = logging.getLogger(__name__)


def _encode_path(path: str) -> str:
    return "/".join(quote(part, safe="") for part in path.lstrip("/").split("/") if part)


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

    async def get_file_content(
        self, owner: str, repo: str, path: str, ref: str | None = None
    ) -> ConnectorResult:
        """Read a repository file; adds ``decoded_content`` when base64-encoded."""
        api_path = f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/contents/{_encode_path(path)}"
        params = {"ref": ref} if ref else None
        result = await self.get(api_path, params=params)
        if result.ok and isinstance(result.data, dict) and result.data.get("encoding") == "base64":
            raw_content = result.data.get("content") or ""
            try:
                decoded = base64.b64decode(raw_content).decode("utf-8", errors="replace")
                result.data = {**result.data, "decoded_content": decoded}
            except Exception:  # noqa: BLE001 - best-effort decode
                logger.debug("Failed to decode base64 file content for %s/%s:%s", owner, repo, path)
        return result

    async def get_pull_request_diff(self, owner: str, repo: str, pull_number: int) -> ConnectorResult:
        """Fetch changed files and patches for a pull request."""
        api_path = f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/pulls/{pull_number}/files"
        return await self.get(api_path, params={"per_page": 100})

    async def create_branch(
        self, owner: str, repo: str, branch: str, from_branch: str = "main"
    ) -> ConnectorResult:
        """Create a new branch pointing at ``from_branch`` HEAD."""
        repo_prefix = f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}"
        ref_res = await self.get(f"{repo_prefix}/git/ref/heads/{quote(from_branch, safe='/')}")
        if not ref_res.ok:
            return ref_res
        sha = ((ref_res.data or {}).get("object") or {}).get("sha") if isinstance(ref_res.data, dict) else None
        if not sha:
            return ConnectorResult(ok=False, data=ref_res.data, error=f"Missing SHA for branch {from_branch}")
        return await self.post(
            f"{repo_prefix}/git/refs",
            json={"ref": f"refs/heads/{branch}", "sha": sha},
        )

    async def create_or_update_file(
        self,
        owner: str,
        repo: str,
        path: str,
        content: str,
        message: str,
        branch: str,
        sha: str | None = None,
    ) -> ConnectorResult:
        """Create or update a file on a branch via the Contents API."""
        api_path = f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/contents/{_encode_path(path)}"
        payload: dict[str, Any] = {
            "message": message,
            "content": base64.b64encode(content.encode("utf-8")).decode("ascii"),
            "branch": branch,
        }
        if sha:
            payload["sha"] = sha
        return await self.put(api_path, json=payload)

    async def create_pull_request(
        self,
        owner: str,
        repo: str,
        title: str,
        head: str,
        base: str = "main",
        body: str = "",
        draft: bool = True,
    ) -> ConnectorResult:
        """Open a pull request (Draft by default)."""
        api_path = f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/pulls"
        return await self.post(
            api_path,
            json={"title": title, "head": head, "base": base, "body": body, "draft": draft},
        )

    async def list_workflow_runs(
        self,
        owner: str,
        repo: str,
        *,
        status: str | None = "failure",
        per_page: int = 10,
    ) -> ConnectorResult:
        """List recent GitHub Actions workflow runs for ``owner/repo``."""
        api_path = f"/repos/{quote(owner, safe='')}/{quote(repo, safe='')}/actions/runs"
        params: dict[str, Any] = {"per_page": max(1, min(int(per_page), 50))}
        if status:
            params["status"] = status
        return await self.get(api_path, params=params)


__all__ = ["GitHubConnector"]
