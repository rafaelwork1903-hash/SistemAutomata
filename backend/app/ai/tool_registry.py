"""Tool registry — the vetted action surface exposed to AI agents.

Every tool declares a JSON-schema for its arguments, a ``risk_level``
(``READ``, ``WRITE_SOFT``, ``WRITE_CRITICAL``) and whether executing it
requires the Human-in-the-Loop approval gate. Agents can only call tools
registered here (plus org-scoped MCP tools discovered at runtime).
"""

import enum
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


class RiskLevel(str, enum.Enum):
    READ = "READ"
    WRITE_SOFT = "WRITE_SOFT"
    WRITE_CRITICAL = "WRITE_CRITICAL"


@dataclass(slots=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON schema
    requires_approval: bool = False
    risk_level: RiskLevel = RiskLevel.READ
    handler: Callable[..., Any] | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.risk_level == RiskLevel.WRITE_CRITICAL:
            self.requires_approval = True

    def validate_args(self, args: dict[str, Any]) -> list[str]:
        """Lightweight required-property validation (no JSON-schema dep)."""
        errors: list[str] = []
        required = self.parameters.get("required", [])
        properties = self.parameters.get("properties", {})
        for key in required:
            if key not in args:
                errors.append(f"missing required argument {key!r}")
        for key in args:
            if key not in properties:
                errors.append(f"unknown argument {key!r}")
        return errors


_REGISTRY: dict[str, ToolSpec] = {}


def tool(
    name: str,
    description: str,
    parameters: dict[str, Any],
    requires_approval: bool = False,
    risk_level: RiskLevel = RiskLevel.READ,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator registering a tool handler."""

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        spec = ToolSpec(
            name=name,
            description=description,
            parameters=parameters,
            requires_approval=requires_approval,
            risk_level=risk_level,
            handler=func,
        )
        _REGISTRY[name] = spec
        return func

    return decorator


def get_tool(name: str) -> ToolSpec:
    if name not in _REGISTRY:
        raise KeyError(f"Unknown tool {name!r}")
    return _REGISTRY[name]


def list_tools(include_restricted: bool = True) -> list[dict[str, Any]]:
    specs = [
        {
            "name": spec.name,
            "description": spec.description,
            "parameters": spec.parameters,
            "requires_approval": spec.requires_approval,
            "risk_level": spec.risk_level.value,
        }
        for spec in _REGISTRY.values()
        if include_restricted or not spec.requires_approval
    ]
    return sorted(specs, key=lambda item: item["name"])


# --- Built-in tool declarations (handlers wired in OrgToolExecutor) --------

_BUILTIN_TOOLS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="http_request",
        description="Perform an outbound HTTP request against an allowed host.",
        parameters={
            "type": "object",
            "properties": {
                "method": {"type": "string", "enum": ["GET", "POST", "PUT", "PATCH", "DELETE"]},
                "url": {"type": "string"},
                "headers": {"type": "object"},
                "json": {"type": "object"},
            },
            "required": ["method", "url"],
        },
        requires_approval=True,
        risk_level=RiskLevel.WRITE_CRITICAL,
    ),
    ToolSpec(
        name="linear_list_issues",
        description="List Linear issues for the organization (optionally filtered by team_id).",
        parameters={
            "type": "object",
            "properties": {
                "team_id": {"type": "string"},
                "first": {"type": "integer"},
            },
            "required": [],
        },
        requires_approval=False,
        risk_level=RiskLevel.READ,
    ),
    ToolSpec(
        name="linear_create_issue",
        description="Create a Linear issue in the given team.",
        parameters={
            "type": "object",
            "properties": {
                "team_id": {"type": "string"},
                "title": {"type": "string"},
                "description": {"type": "string"},
            },
            "required": ["team_id", "title"],
        },
        requires_approval=True,
        risk_level=RiskLevel.WRITE_CRITICAL,
    ),
    ToolSpec(
        name="linear_update_issue",
        description="Update title/description/state of a Linear issue.",
        parameters={
            "type": "object",
            "properties": {
                "issue_id": {"type": "string"},
                "title": {"type": "string"},
                "description": {"type": "string"},
                "state_id": {"type": "string"},
            },
            "required": ["issue_id"],
        },
        requires_approval=True,
        risk_level=RiskLevel.WRITE_CRITICAL,
    ),
    ToolSpec(
        name="github_list_prs",
        description="List pull requests on a GitHub repository.",
        parameters={
            "type": "object",
            "properties": {
                "owner": {"type": "string"},
                "repo": {"type": "string"},
                "state": {"type": "string", "enum": ["open", "closed", "all"]},
                "first": {"type": "integer"},
            },
            "required": ["owner", "repo"],
        },
        requires_approval=False,
        risk_level=RiskLevel.READ,
    ),
    ToolSpec(
        name="github_get_repo",
        description="Fetch metadata for a GitHub repository.",
        parameters={
            "type": "object",
            "properties": {
                "owner": {"type": "string"},
                "repo": {"type": "string"},
            },
            "required": ["owner", "repo"],
        },
        requires_approval=False,
        risk_level=RiskLevel.READ,
    ),
    ToolSpec(
        name="github_get_file",
        description="Read a file's contents from a GitHub repository.",
        parameters={
            "type": "object",
            "properties": {
                "owner": {"type": "string"},
                "repo": {"type": "string"},
                "path": {"type": "string"},
                "ref": {"type": "string"},
            },
            "required": ["owner", "repo", "path"],
        },
        requires_approval=False,
        risk_level=RiskLevel.READ,
    ),
    ToolSpec(
        name="github_get_pr_diff",
        description="Inspect changed files and patches for a GitHub pull request.",
        parameters={
            "type": "object",
            "properties": {
                "owner": {"type": "string"},
                "repo": {"type": "string"},
                "pull_number": {"type": "integer"},
            },
            "required": ["owner", "repo", "pull_number"],
        },
        requires_approval=False,
        risk_level=RiskLevel.READ,
    ),
    ToolSpec(
        name="github_add_comment",
        description="Post a review/status comment on a GitHub issue or pull request.",
        parameters={
            "type": "object",
            "properties": {
                "owner": {"type": "string"},
                "repo": {"type": "string"},
                "issue_number": {"type": "integer"},
                "body": {"type": "string"},
            },
            "required": ["owner", "repo", "issue_number", "body"],
        },
        requires_approval=False,
        risk_level=RiskLevel.WRITE_SOFT,
    ),
    ToolSpec(
        name="github_create_issue",
        description="Create a GitHub issue on a repository.",
        parameters={
            "type": "object",
            "properties": {
                "owner": {"type": "string"},
                "repo": {"type": "string"},
                "title": {"type": "string"},
                "body": {"type": "string"},
            },
            "required": ["owner", "repo", "title"],
        },
        requires_approval=True,
        risk_level=RiskLevel.WRITE_CRITICAL,
    ),
    ToolSpec(
        name="github_create_draft_pr",
        description="Create a branch (optional), commit file changes (optional) and open a Draft Pull Request.",
        parameters={
            "type": "object",
            "properties": {
                "owner": {"type": "string"},
                "repo": {"type": "string"},
                "title": {"type": "string"},
                "head": {"type": "string"},
                "base": {"type": "string"},
                "body": {"type": "string"},
                "from_branch": {"type": "string"},
                "files": {"type": "array"},
            },
            "required": ["owner", "repo", "title", "head"],
        },
        requires_approval=True,
        risk_level=RiskLevel.WRITE_CRITICAL,
    ),
    ToolSpec(
        name="odoo_search_read",
        description="Search and read records from an Odoo model via JSON-RPC.",
        parameters={
            "type": "object",
            "properties": {
                "model": {"type": "string"},
                "domain": {"type": "array"},
                "fields": {"type": "array"},
                "limit": {"type": "integer"},
            },
            "required": ["model"],
        },
        requires_approval=False,
        risk_level=RiskLevel.READ,
    ),
    ToolSpec(
        name="odoo_create_record",
        description="Create a new record in an Odoo model via JSON-RPC.",
        parameters={
            "type": "object",
            "properties": {
                "model": {"type": "string"},
                "values": {"type": "object"},
            },
            "required": ["model", "values"],
        },
        requires_approval=True,
        risk_level=RiskLevel.WRITE_CRITICAL,
    ),
    ToolSpec(
        name="odoo_write_record",
        description="Update an existing record in an Odoo model via JSON-RPC.",
        parameters={
            "type": "object",
            "properties": {
                "model": {"type": "string"},
                "record_id": {"type": "integer"},
                "values": {"type": "object"},
            },
            "required": ["model", "record_id", "values"],
        },
        requires_approval=True,
        risk_level=RiskLevel.WRITE_CRITICAL,
    ),
    ToolSpec(
        name="slack_post_message",
        description="Post a message to a Slack channel or DM.",
        parameters={
            "type": "object",
            "properties": {
                "channel": {"type": "string"},
                "text": {"type": "string"},
            },
            "required": ["channel", "text"],
        },
        requires_approval=False,
        risk_level=RiskLevel.WRITE_SOFT,
    ),
    ToolSpec(
        name="notify_user",
        description="Send an in-app/email/push notification to a workspace user.",
        parameters={
            "type": "object",
            "properties": {
                "user_id": {"type": "string"},
                "title": {"type": "string"},
                "body": {"type": "string"},
                "channels": {"type": "array"},
            },
            "required": ["user_id", "title"],
        },
        requires_approval=False,
        risk_level=RiskLevel.WRITE_SOFT,
    ),
    ToolSpec(
        name="update_task",
        description="Update status/priority of the current org's task.",
        parameters={
            "type": "object",
            "properties": {
                "task_id": {"type": "string"},
                "status": {"type": "string"},
                "priority": {"type": "string"},
            },
            "required": ["task_id", "status"],
        },
        requires_approval=False,
        risk_level=RiskLevel.WRITE_SOFT,
    ),
    ToolSpec(
        name="sandbox_run",
        description=(
            "Clone an HTTPS repository (optional) and run test/lint commands inside an "
            "ephemeral isolated Docker sandbox."
        ),
        parameters={
            "type": "object",
            "properties": {
                "commands": {"type": "array", "items": {"type": "string"}},
                "repo_url": {"type": "string"},
                "ref": {"type": "string"},
                "timeout_seconds": {"type": "integer"},
                "use_github_token": {"type": "boolean"},
            },
            "required": ["commands"],
        },
        requires_approval=True,
        risk_level=RiskLevel.WRITE_CRITICAL,
    ),
)


def _seed_builtin_tools() -> None:
    for spec in _BUILTIN_TOOLS:
        _REGISTRY.setdefault(spec.name, spec)


_seed_builtin_tools()


__all__ = ["RiskLevel", "ToolSpec", "get_tool", "list_tools", "tool"]
