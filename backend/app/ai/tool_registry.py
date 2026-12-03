"""Tool registry — the vetted action surface exposed to AI agents.

Every tool declares a JSON-schema for its arguments and whether executing
it requires the Human-in-the-Loop approval gate. Agents can only call
tools registered here; handlers are resolved by the agent runtime.
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any


@dataclass(slots=True)
class ToolSpec:
    name: str
    description: str
    parameters: dict[str, Any]  # JSON schema
    requires_approval: bool = False
    handler: Callable[..., Any] | None = field(default=None, repr=False)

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
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """Decorator registering a tool handler."""

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        spec = ToolSpec(
            name=name,
            description=description,
            parameters=parameters,
            requires_approval=requires_approval,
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
        }
        for spec in _REGISTRY.values()
        if include_restricted or not spec.requires_approval
    ]
    return sorted(specs, key=lambda item: item["name"])


# --- Built-in tool declarations (handlers wired in agent_runtime) -----------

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
            },
            "required": ["user_id", "title"],
        },
        requires_approval=False,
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
    ),
)


def _seed_builtin_tools() -> None:
    for spec in _BUILTIN_TOOLS:
        _REGISTRY.setdefault(spec.name, spec)


_seed_builtin_tools()


__all__ = ["ToolSpec", "get_tool", "list_tools", "tool"]
