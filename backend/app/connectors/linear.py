"""Linear GraphQL API connector.

Authenticates with a Linear API key (bearer style) and wraps GraphQL
operations behind the shared ``ConnectorResult`` contract. GraphQL-level
errors (HTTP 200 with an ``errors`` array) surface as ``ok=False``.
"""

from typing import Any

from app.connectors.base import BaseConnector, ConnectorError, ConnectorResult
from app.core.config import settings

_UPDATE_FIELD_TYPES: dict[str, str] = {
    "title": "String",
    "description": "String",
    "stateId": "String",
}


class LinearConnector(BaseConnector):
    """Linear connector authenticated with an API key."""

    provider = "linear"
    base_url = settings.linear_api_url
    auth_style = "bearer"

    async def graphql(self, query: str, variables: dict[str, Any] | None = None) -> ConnectorResult:
        """Execute a GraphQL operation; GraphQL errors mark ``ok=False``."""
        # The endpoint URL is passed absolute: httpx would otherwise merge the
        # empty path into a trailing-slash URL (``/graphql/``).
        result = await self.post(self.base_url, json={"query": query, "variables": variables or {}})
        return _without_graphql_errors(result)

    async def health_check(self) -> ConnectorResult:
        """Verify credentials with a cheap ``viewer`` query."""
        try:
            return await self.graphql("{ viewer { id } }")
        except ConnectorError as exc:
            return ConnectorResult(ok=False, error=str(exc))

    async def create_issue(
        self,
        team_id: str,
        title: str,
        description: str = "",
        label_ids: list[str] | None = None,
    ) -> ConnectorResult:
        """Create an issue; data holds the new issue ``id`` and ``identifier``."""
        result = await self.graphql(
            """
            mutation IssueCreate($teamId: String!, $title: String!, $description: String, $labelIds: [String!]) {
              issueCreate(
                input: { teamId: $teamId, title: $title, description: $description, labelIds: $labelIds }
              ) {
                success
                issue { id identifier title url }
              }
            }
            """,
            {"teamId": team_id, "title": title, "description": description, "labelIds": label_ids},
        )
        if result.ok:
            result.data = _payload_at(result.data, "issueCreate", "issue") or result.data
        return result

    async def update_issue(
        self,
        issue_id: str,
        title: str | None = None,
        description: str | None = None,
        state_id: str | None = None,
    ) -> ConnectorResult:
        """Update provided fields only; ``None`` leaves a field untouched."""
        candidates = (("title", title), ("description", description), ("stateId", state_id))
        values = {name: value for name, value in candidates if value is not None}
        if not values:
            raise ConnectorError("update_issue requires at least one field to update")
        declarations = ", ".join(f"${name}: {_UPDATE_FIELD_TYPES[name]}" for name in values)
        assignments = ", ".join(f"{name}: ${name}" for name in values)
        query = (
            f"mutation IssueUpdate($id: String!, {declarations}) {{"
            f" issueUpdate(id: $id, input: {{ {assignments} }})"
            f" {{ success issue {{ id identifier updatedAt }} }}"
            f"}}"
        )
        result = await self.graphql(query, {"id": issue_id, **values})
        if result.ok:
            result.data = _payload_at(result.data, "issueUpdate", "issue") or result.data
        return result

    async def list_teams(self) -> ConnectorResult:
        """List workspace teams (first page)."""
        result = await self.graphql(
            """
            query Teams {
              teams { nodes { id name key description } pageInfo { hasNextPage endCursor } }
            }
            """,
        )
        if result.ok:
            result.data = _payload_at(result.data, "teams") or result.data
        return result

    async def list_labels(self, team_id: str) -> ConnectorResult:
        """List labels available to a team."""
        result = await self.graphql(
            """
            query TeamLabels($teamId: String!) {
              issueLabels(filter: { team: { id: { eq: $teamId } } }) {
                nodes { id name color }
              }
            }
            """,
            {"teamId": team_id},
        )
        if result.ok:
            result.data = _payload_at(result.data, "issueLabels") or result.data
        return result

    async def add_label(self, issue_id: str, label_id: str) -> ConnectorResult:
        """Attach a label, preserving the issue's existing ones."""
        current = await self.graphql(
            "query IssueLabels($id: String!) { issue(id: $id) { id labels { nodes { id } } } }",
            {"id": issue_id},
        )
        if not current.ok:
            return current
        issue = _payload_at(current.data, "issue") or {}
        nodes = (issue.get("labels") or {}).get("nodes") or []
        existing = [node["id"] for node in nodes if isinstance(node, dict) and node.get("id")]
        label_ids = existing if label_id in existing else existing + [label_id]
        result = await self.graphql(
            """
            mutation AddLabel($id: String!, $labelIds: [String!]) {
              issueUpdate(id: $id, input: { labelIds: $labelIds }) { success }
            }
            """,
            {"id": issue_id, "labelIds": label_ids},
        )
        if result.ok:
            result.data = {"issueId": issue_id, "labelIds": label_ids}
        return result

    async def list_issues(self, team_id: str | None = None, first: int = 25) -> ConnectorResult:
        """List issues, optionally filtered by team."""
        selection = "{ nodes { id identifier title state { name } updatedAt }"
        selection += " pageInfo { hasNextPage endCursor } }"
        if team_id is None:
            query = f"query Issues($first: Int!) {{ issues(first: $first) {selection} }}"
            variables: dict[str, Any] = {"first": first}
        else:
            query = (
                f"query Issues($first: Int!, $teamId: String!) {{"
                f" issues(first: $first, filter: {{ team: {{ id: {{ eq: $teamId }} }} }}) {selection} }}"
            )
            variables = {"first": first, "teamId": team_id}
        result = await self.graphql(query, variables)
        if result.ok:
            result.data = _payload_at(result.data, "issues") or result.data
        return result


def _without_graphql_errors(result: ConnectorResult) -> ConnectorResult:
    """Downgrade HTTP-200 payloads that carry a GraphQL ``errors`` array."""
    payload = result.data
    if result.ok and isinstance(payload, dict) and payload.get("errors"):
        first = payload["errors"][0]
        message = first.get("message") if isinstance(first, dict) else str(first)
        return ConnectorResult(
            ok=False, data=payload, error=str(message or "GraphQL error"), status_code=result.status_code
        )
    return result


def _payload_at(data: Any, *path: str) -> Any:
    """Walk a GraphQL payload along ``path``; ``None`` when a key is absent."""
    node = data
    for key in ("data", *path):
        node = node.get(key) if isinstance(node, dict) else None
    return node


__all__ = ["LinearConnector"]
