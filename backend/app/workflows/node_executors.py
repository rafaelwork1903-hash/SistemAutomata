"""Node executors — one handler per workflow node type.

Executors receive ``(config, context)`` and return a JSON-serializable
dict. Side-effecting nodes (external systems) go through connectors;
tenant data operations go through the injected services bundle so the
engine stays storage-agnostic and testable.
"""

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select

from app.connectors import (
    ConnectorContext,
    GenericHTTPConnector,
    get_connector,
)
from app.db.models import Integration, Provider, Task

logger = logging.getLogger(__name__)

MAX_DELAY_SECONDS = 300.0


class UnknownNodeTypeError(ValueError):
    pass


@dataclass(slots=True)
class WorkflowServices:
    """Injected side-effect services (wired by the worker/API layer)."""

    org_id: str
    # async (org_id, user_id|None, title, body, category, data, task_id|None) -> None
    create_notification: Any = None
    # async (org_id, profile_name|None) -> dict|None: enqueue an agent run
    enqueue_agent_run: Any = None
    http_client: Any = None  # shared httpx.AsyncClient (optional)
    extra: dict[str, Any] = field(default_factory=dict)


def resolve_connector_for(services: WorkflowServices, provider: str) -> Any:
    """Build a connector from the org's stored Integration (encrypted vault)."""
    return _connector_factory(services, provider)


async def _connector_factory(services: WorkflowServices, provider: str) -> Any:
    integration = (
        await services.extra["session"].execute(
            select(Integration).where(
                Integration.org_id == uuid.UUID(services.org_id),
                Integration.provider == provider,
                Integration.status == "connected",
            )
        )
    ).scalar_one_or_none()
    if integration is None:
        raise RuntimeError(f"No connected '{provider}' integration for this organization")
    context = ConnectorContext(
        org_id=services.org_id,
        provider=provider,
        config=integration.config or {},
        secret_envelope=integration.secret_envelope,
    )
    return get_connector(provider, context, client=services.http_client)


class NodeExecutorRegistry:
    """Maps node type → handler with an optional per-node timeout."""

    def __init__(self, services: WorkflowServices, default_timeout: float = 30.0):
        self.services = services
        self.default_timeout = default_timeout

    def timeout_for(self, config: dict[str, Any]) -> float:
        raw = config.get("timeout_seconds")
        try:
            value = float(raw) if raw is not None else self.default_timeout
        except (TypeError, ValueError):
            return self.default_timeout
        return min(max(value, 1.0), 600.0)

    async def execute(
        self,
        node_type: str,
        config: dict[str, Any],
        context: dict[str, Any],
    ) -> dict[str, Any]:
        handler = getattr(self, f"node_{node_type}", None)
        if handler is None:
            raise UnknownNodeTypeError(f"Unknown node type {node_type!r}")
        return await handler(config, context)

    # --- triggers (no-ops; data arrives via run_input) -----------------------

    async def node_manual_trigger(self, config: dict, context: dict) -> dict:
        return {"triggered": "manual"}

    async def node_webhook_trigger(self, config: dict, context: dict) -> dict:
        return {"triggered": "webhook", "payload": context.get("input", {})}

    async def node_schedule_trigger(self, config: dict, context: dict) -> dict:
        return {"triggered": "schedule"}

    # --- control flow ---------------------------------------------------------

    async def node_condition(self, config: dict, context: dict) -> dict:
        """Compare two values; emits {"branch": "true"|"false"}."""
        left = _resolve_ref(config.get("left"), context)
        right = _resolve_ref(config.get("right"), context)
        operator = str(config.get("operator", "eq"))
        operators = {
            "eq": lambda a, b: a == b,
            "ne": lambda a, b: a != b,
            "gt": lambda a, b: _num(a) > _num(b),
            "gte": lambda a, b: _num(a) >= _num(b),
            "lt": lambda a, b: _num(a) < _num(b),
            "lte": lambda a, b: _num(a) <= _num(b),
            "contains": lambda a, b: str(b) in str(a),
        }
        if operator not in operators:
            raise ValueError(f"Unknown operator {operator!r}")
        result = bool(operators[operator](left, right))
        return {"branch": "true" if result else "false", "left": _safe(left), "right": _safe(right)}

    async def node_delay(self, config: dict, context: dict) -> dict:
        seconds = min(float(config.get("seconds", 1)), MAX_DELAY_SECONDS)
        await asyncio.sleep(seconds)
        return {"delayed_seconds": seconds}

    async def node_transform(self, config: dict, context: dict) -> dict:
        """Static JSON template with {{nodes.<id>.<path>}} / {{input.<path>}} refs."""
        template = config.get("template", {})
        if not isinstance(template, dict):
            raise ValueError("transform.template must be an object")  # noqa: TRY004 (config validation)
        return {
            key: _resolve_ref(value, context) if isinstance(value, str) else value
            for key, value in template.items()
        }

    # --- external systems -------------------------------------------------------

    async def node_http_request(self, config: dict, context: dict) -> dict:
        connector = GenericHTTPConnector(
            ConnectorContext(org_id=self.services.org_id, provider="http", config=config.get("auth_config", {})),
            client=self.services.http_client,
        )
        try:
            result = await connector.call(
                method=str(config.get("method", "GET")).upper(),
                url=str(config.get("url", "")),
                headers=config.get("headers"),
                params=config.get("params"),
                json_body=config.get("json") or config.get("body"),
                timeout=self.timeout_for(config),
            )
        finally:
            if self.services.http_client is None:
                await connector.close()
        return {"ok": result.ok, "status": result.status_code, "data": result.data, "error": result.error}

    async def node_linear_action(self, config: dict, context: dict) -> dict:
        connector = await _connector_factory(self.services, Provider.LINEAR.value)
        action = str(config.get("action", "create_issue"))
        try:
            if action == "create_issue":
                result = await connector.create_issue(
                    team_id=str(config["team_id"]),
                    title=_resolve_ref(config.get("title", ""), context),
                    description=_resolve_ref(config.get("description", ""), context),
                )
            elif action == "update_issue":
                result = await connector.update_issue(
                    issue_id=str(config["issue_id"]),
                    title=config.get("title"),
                    description=config.get("description"),
                    state_id=config.get("state_id"),
                )
            elif action == "add_label":
                result = await connector.add_label(str(config["issue_id"]), str(config["label_id"]))
            else:
                raise ValueError(f"Unknown linear action {action!r}")
        finally:
            if self.services.http_client is None:
                await connector.close()
        return {"ok": result.ok, "data": result.data, "error": result.error}

    async def node_github_action(self, config: dict, context: dict) -> dict:
        connector = await _connector_factory(self.services, Provider.GITHUB.value)
        action = str(config.get("action", "create_issue"))
        try:
            if action == "create_issue":
                result = await connector.create_issue(
                    owner=str(config["owner"]),
                    repo=str(config["repo"]),
                    title=_resolve_ref(config.get("title", ""), context),
                    body=_resolve_ref(config.get("body", ""), context),
                )
            elif action == "add_comment":
                result = await connector.add_issue_comment(
                    owner=str(config["owner"]),
                    repo=str(config["repo"]),
                    issue_number=int(config["issue_number"]),
                    body=_resolve_ref(config.get("body", ""), context),
                )
            else:
                raise ValueError(f"Unknown github action {action!r}")
        finally:
            if self.services.http_client is None:
                await connector.close()
        return {"ok": result.ok, "data": result.data, "error": result.error}

    async def node_slack_message(self, config: dict, context: dict) -> dict:
        connector = await _connector_factory(self.services, Provider.SLACK.value)
        try:
            result = await connector.post_message(
                channel=str(config["channel"]),
                text=_resolve_ref(config.get("text", ""), context),
                blocks=config.get("blocks"),
                thread_ts=config.get("thread_ts"),
            )
        finally:
            if self.services.http_client is None:
                await connector.close()
        return {"ok": result.ok, "data": result.data, "error": result.error}

    async def node_mcp_call(self, config: dict, context: dict) -> dict:
        from app.ai.mcp_bridge import MCPBridge, MCPError

        integration = (
            await self.services.extra["session"].execute(
                select(Integration).where(
                    Integration.org_id == uuid.UUID(self.services.org_id),
                    Integration.provider == Provider.MCP.value,
                    Integration.status == "connected",
                )
            )
        ).scalar_one_or_none()
        if integration is None:
            raise RuntimeError("No connected 'mcp' integration for this organization")
        bridge = MCPBridge(self.services.org_id, dict(integration.config or {}))
        try:
            result = await bridge.call_tool(str(config["tool"]), dict(config.get("arguments", {})))
        except MCPError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": not result.is_error, "content": result.content}

    # --- platform data ------------------------------------------------------------

    async def node_create_task(self, config: dict, context: dict) -> dict:
        session = self.services.extra["session"]
        task = Task(
            org_id=uuid.UUID(self.services.org_id),
            title=_resolve_ref(config.get("title", "Tarea automática"), context),
            description=_resolve_ref(config.get("description", ""), context) or None,
            priority=str(config.get("priority", "medium")),
            metadata={"source": "workflow"},
        )
        session.add(task)
        await session.flush()
        return {"ok": True, "task_id": str(task.id)}

    async def node_update_task(self, config: dict, context: dict) -> dict:
        session = self.services.extra["session"]
        task_id = _resolve_ref(config.get("task_id"), context)
        if not task_id:
            raise ValueError("update_task requires task_id")
        task = await session.get(Task, uuid.UUID(str(task_id)))
        if task is None or str(task.org_id) != str(self.services.org_id):
            raise ValueError("Task not found in this organization")
        if config.get("status"):
            task.status = str(config["status"])
        if config.get("priority"):
            task.priority = str(config["priority"])
        return {"ok": True, "task_id": str(task.id), "status": task.status}

    async def node_notify_user(self, config: dict, context: dict) -> dict:
        if self.services.create_notification is None:
            raise RuntimeError("Notification service not wired")
        user_id = _resolve_ref(config.get("user_id"), context)
        title = _resolve_ref(config.get("title", "Notificación"), context)
        body = _resolve_ref(config.get("body", ""), context)
        await self.services.create_notification(
            org_id=self.services.org_id,
            user_id=user_id,
            title=title,
            body=body,
            category=str(config.get("category", "workflow")),
            data={"source": "workflow"},
            task_id=config.get("task_id"),
            channels=list(config.get("channels") or ["in_app"]),
        )
        return {"ok": True, "notified": user_id}

    async def node_agent_task(self, config: dict, context: dict) -> dict:
        """Enqueue an AI agent run for a task (executed by the worker)."""
        if self.services.enqueue_agent_run is None:
            raise RuntimeError("Agent runner not wired")
        task_id = _resolve_ref(config.get("task_id"), context)
        if not task_id:
            raise ValueError("agent_task requires task_id")
        result = await self.services.enqueue_agent_run(
            org_id=self.services.org_id,
            task_id=str(task_id),
            profile_name=config.get("profile"),
            goal=config.get("goal"),
        )
        return {"ok": True, **result}


# --- helpers ------------------------------------------------------------------


def _num(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"Value {value!r} is not numeric") from exc


def _safe(value: Any) -> Any:
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)


def _resolve_ref(value: Any, context: dict[str, Any]) -> Any:
    """Resolve ``{{input.path.to.key}}`` / ``{{nodes.<id>.path}}`` references."""
    if not isinstance(value, str) or not value.startswith("{{") or not value.endswith("}}"):
        return value
    path = value[2:-2].strip()
    parts = path.split(".")
    root = parts[0]
    scope = context.get(root) if root in ("input", "nodes") else None
    if scope is None:
        return value
    current: Any = scope
    for part in parts[1:]:
        if isinstance(current, dict):
            current = current.get(part)
        else:
            return value
    return current


__all__ = [
    "MAX_DELAY_SECONDS",
    "NodeExecutorRegistry",
    "UnknownNodeTypeError",
    "WorkflowServices",
    "resolve_connector_for",
]
