"""Node executors — one handler per workflow node type.

Executors receive ``(config, context)`` and return a JSON-serializable
dict. Side-effecting nodes (external systems) go through connectors;
tenant data operations go through the injected services bundle so the
engine stays storage-agnostic and testable.
"""

import asyncio
import json
import logging
import re
import uuid
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select

from app.connectors import (
    ConnectorContext,
    GenericHTTPConnector,
    get_connector,
)
from app.core.config import settings
from app.core.crypto import VaultError, decrypt_secret, extract_access_token
from app.core.observability import metrics_registry
from app.db.models import Integration, IntegrationStatus, Provider, SandboxStatus, Task
from app.services.quota_service import QuotaService
from app.services.sandbox_service import SandboxService

logger = logging.getLogger(__name__)

MAX_DELAY_SECONDS = 300.0
_REF_RE = re.compile(r"\{\{\s*([^{}]+?)\s*\}\}")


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
                method=str(_resolve_ref(config.get("method", "GET"), context)).upper(),
                url=str(_resolve_ref(config.get("url", ""), context)),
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
                    team_id=str(_resolve_ref(config["team_id"], context)),
                    title=str(_resolve_ref(config.get("title", ""), context)),
                    description=str(_resolve_ref(config.get("description", ""), context)),
                )
            elif action == "update_issue":
                result = await connector.update_issue(
                    issue_id=str(_resolve_ref(config["issue_id"], context)),
                    title=_resolve_ref(config.get("title"), context) if config.get("title") is not None else None,
                    description=_resolve_ref(config.get("description"), context)
                    if config.get("description") is not None
                    else None,
                    state_id=_resolve_ref(config.get("state_id"), context)
                    if config.get("state_id") is not None
                    else None,
                )
            elif action == "add_label":
                result = await connector.add_label(
                    str(_resolve_ref(config["issue_id"], context)),
                    str(_resolve_ref(config["label_id"], context)),
                )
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
            owner = str(_resolve_ref(config["owner"], context))
            repo = str(_resolve_ref(config["repo"], context))
            if action == "create_issue":
                result = await connector.create_issue(
                    owner=owner,
                    repo=repo,
                    title=str(_resolve_ref(config.get("title", ""), context)),
                    body=str(_resolve_ref(config.get("body", ""), context)),
                )
            elif action == "add_comment":
                result = await connector.add_issue_comment(
                    owner=owner,
                    repo=repo,
                    issue_number=int(_resolve_ref(config["issue_number"], context)),
                    body=str(_resolve_ref(config.get("body", ""), context)),
                )
            else:
                raise ValueError(f"Unknown github action {action!r}")
        finally:
            if self.services.http_client is None:
                await connector.close()
        return {"ok": result.ok, "data": result.data, "error": result.error}

    async def node_odoo_action(self, config: dict, context: dict) -> dict:
        connector = await _connector_factory(self.services, Provider.ODOO.value)
        action = str(config.get("action", "search_read"))
        model = str(_resolve_ref(config["model"], context))
        try:
            if action == "search_read":
                result = await connector.search_read(
                    model=model,
                    domain=list(config.get("domain") or []),
                    fields=list(config.get("fields") or []),
                    limit=int(config.get("limit", 50)),
                )
            elif action == "create_record":
                result = await connector.create_record(model=model, values=dict(config["values"]))
            elif action == "write_record":
                result = await connector.write_record(
                    model=model,
                    record_id=int(_resolve_ref(config["record_id"], context)),
                    values=dict(config["values"]),
                )
            else:
                raise ValueError(f"Unknown odoo action {action!r}")
        finally:
            if self.services.http_client is None:
                await connector.close()
        return {"ok": result.ok, "data": result.data, "error": result.error}

    async def node_slack_message(self, config: dict, context: dict) -> dict:
        connector = await _connector_factory(self.services, Provider.SLACK.value)
        try:
            thread_ts = config.get("thread_ts")
            result = await connector.post_message(
                channel=str(_resolve_ref(config["channel"], context)),
                text=str(_resolve_ref(config.get("text", ""), context)),
                blocks=config.get("blocks"),
                thread_ts=str(_resolve_ref(thread_ts, context)) if thread_ts is not None else None,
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
                    Integration.status == IntegrationStatus.CONNECTED.value,
                )
            )
        ).scalar_one_or_none()
        if integration is None:
            raise RuntimeError("No connected 'mcp' integration for this organization")
        bridge = MCPBridge(self.services.org_id, dict(integration.config or {}))
        raw_args = dict(config.get("arguments", {}))
        resolved_args = {
            key: _resolve_ref(val, context) if isinstance(val, str) else val
            for key, val in raw_args.items()
        }
        try:
            result = await bridge.call_tool(str(config["tool"]), resolved_args)
        except MCPError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": not result.is_error, "content": result.content}

    # --- platform data ------------------------------------------------------------

    async def node_create_task(self, config: dict, context: dict) -> dict:
        session = self.services.extra["session"]
        task = Task(
            org_id=uuid.UUID(self.services.org_id),
            title=str(_resolve_ref(config.get("title", "Tarea automática"), context)),
            description=str(_resolve_ref(config.get("description", ""), context)) or None,
            priority=str(config.get("priority", "medium")),
            assignee_type=str(config.get("assignee_type", "human")),
            agent_label_authorized=bool(config.get("agent_label_authorized", False)),
            metadata_={"source": "workflow"},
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
        title = str(_resolve_ref(config.get("title", "Notificación"), context))
        body = str(_resolve_ref(config.get("body", ""), context))
        task_id = _resolve_ref(config.get("task_id"), context)
        await self.services.create_notification(
            org_id=self.services.org_id,
            user_id=user_id,
            title=title,
            body=body,
            category=str(config.get("category", "workflow")),
            data={"source": "workflow"},
            task_id=task_id,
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
        goal = config.get("goal")
        result = await self.services.enqueue_agent_run(
            org_id=self.services.org_id,
            task_id=str(task_id),
            profile_name=config.get("profile"),
            goal=str(_resolve_ref(goal, context)) if goal is not None else None,
        )
        return {"ok": True, **(result or {})}

    async def node_sandbox_exec(self, config: dict, context: dict) -> dict:
        """Execute commands (and optional HTTPS repo clone) inside an ephemeral sandbox."""
        session = self.services.extra["session"]
        org_uuid = uuid.UUID(str(self.services.org_id))
        await QuotaService(session, org_uuid).check_quota(org_uuid, "sandbox_runs")

        raw_commands = config.get("commands")
        if isinstance(raw_commands, str):
            commands = [str(_resolve_ref(raw_commands, context))]
        elif isinstance(raw_commands, list):
            commands = [str(_resolve_ref(item, context)) for item in raw_commands]
        else:
            commands = []

        raw_repo = config.get("repo_url")
        repo_url = str(_resolve_ref(raw_repo, context)) if raw_repo else None
        raw_ref = config.get("ref")
        ref = str(_resolve_ref(raw_ref, context)) if raw_ref else None

        github_token: str | None = None
        if repo_url and bool(config.get("use_github_token", True)):
            integration = (
                await session.execute(
                    select(Integration).where(
                        Integration.org_id == org_uuid,
                        Integration.provider == Provider.GITHUB.value,
                        Integration.status == IntegrationStatus.CONNECTED.value,
                    )
                )
            ).scalar_one_or_none()
            if integration is not None and integration.secret_envelope:
                try:
                    plaintext = decrypt_secret(self.services.org_id, integration.secret_envelope)
                    github_token = extract_access_token(plaintext) or None
                except VaultError:
                    github_token = None

        timeout_seconds = int(self.timeout_for(config))
        service = SandboxService(session, self.services.org_id)
        run = await service.execute_in_sandbox(
            self.services.org_id,
            repo_url=repo_url,
            ref=ref,
            commands=commands,
            github_token=github_token,
            timeout_seconds=timeout_seconds,
        )
        metrics_registry.record_sandbox_run(run.status)
        return {
            "ok": run.status == SandboxStatus.SUCCEEDED.value,
            "run_id": str(run.id),
            "status": run.status,
            "exit_code": run.exit_code,
            "stdout": run.stdout,
            "stderr": run.stderr,
            "truncated": run.truncated,
        }


def build_workflow_services(
    session: Any,
    org_id: str | uuid.UUID,
    *,
    user_id: str | uuid.UUID | None = None,
    enqueue: Any = None,
    http_client: Any = None,
) -> WorkflowServices:
    """Build a fully-wired ``WorkflowServices`` bundle for API, worker and webhooks."""
    org_str = str(org_id)
    default_user_str = str(user_id) if user_id else None

    async def create_notification(
        *,
        org_id: str,
        user_id: Any,
        title: str,
        body: str,
        category: str,
        data: dict[str, Any],
        task_id: Any = None,
        channels: list[str] | None = None,
    ) -> None:
        from app.db.models import Membership
        from app.services.notification_router import NotificationRouter

        target_user = str(user_id) if user_id else ""
        if not target_user or target_user.startswith("{{"):
            target_user = default_user_str or ""
        if not target_user:
            row = (
                await session.execute(
                    select(Membership.user_id)
                    .where(
                        Membership.org_id == uuid.UUID(org_str),
                        Membership.role.in_(["OWNER", "ADMIN"]),
                    )
                    .order_by(Membership.created_at.asc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            target_user = str(row) if row else ""
        if not target_user:
            logger.warning("Workflow notify_user skipped (no target user_id in org %s)", org_str)
            return

        resolved_task_id = str(task_id) if task_id and not str(task_id).startswith("{{") else None
        router = NotificationRouter(session, org_id)
        await router.dispatch(
            user_id=target_user,
            title=title,
            body=body,
            category=category,
            data=data,
            task_id=resolved_task_id,
            channels=channels,
        )

    async def enqueue_agent_run(
        *,
        org_id: str,
        task_id: str,
        profile_name: str | None = None,
        goal: str | None = None,
    ) -> dict[str, Any]:
        from app.ai.agent_runtime import AgentRuntime, RuntimeDeps
        from app.ai.tool_executor import OrgToolExecutor
        from app.services.task_orchestrator import TaskOrchestrator

        orchestrator = TaskOrchestrator(session, org_id)
        run = await orchestrator.start_agent_run(
            task_id,
            requested_by=default_user_str,
            profile_name=profile_name,
            goal=goal,
        )
        await session.flush()
        if enqueue is not None and settings.agent_execution_mode == "worker":
            job_id = await enqueue(
                "agent_run_execute",
                org_id=str(org_id),
                run_id=str(run.id),
                user_id=default_user_str,
            )
            if job_id is not None:
                return {"run_id": str(run.id), "status": run.status, "job_id": job_id}

        executor = OrgToolExecutor(session, org_id, actor_user_id=default_user_str, http_client=http_client)
        runtime = AgentRuntime(
            session,
            RuntimeDeps(tool_executor=executor, requested_by=default_user_str),
        )
        run = await runtime.execute_run(str(run.id))
        return {"run_id": str(run.id), "status": run.status}

    return WorkflowServices(
        org_id=org_str,
        create_notification=create_notification,
        enqueue_agent_run=enqueue_agent_run,
        http_client=http_client,
        extra={"session": session},
    )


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


def _lookup_ref(path: str, context: dict[str, Any]) -> tuple[bool, Any]:
    parts = [part.strip() for part in path.split(".") if part.strip()]
    if not parts:
        return False, None
    root = parts[0]
    nodes_scope = context.get("nodes") or {}
    if root in ("input", "nodes"):
        scope = context.get(root)
        rest = parts[1:]
    elif isinstance(nodes_scope, dict) and root in nodes_scope:
        scope = nodes_scope[root]
        rest = parts[1:]
    else:
        return False, None

    if scope is None:
        return False, None
    current: Any = scope
    for part in rest:
        if isinstance(current, dict) and part in current:
            current = current[part]
        else:
            return False, None
    return True, current


def _resolve_ref(value: Any, context: dict[str, Any]) -> Any:
    """Resolve ``{{input.path}}``, ``{{nodes.<id>.path}}`` and ``{{<id>.path}}`` refs.

    Supports both full-string typed references and partial interpolation inside
    larger strings (e.g. ``"🚨 {{input.title}}"``).
    """
    if not isinstance(value, str) or "{{" not in value:
        return value

    stripped = value.strip()
    full_match = _REF_RE.fullmatch(stripped)
    if full_match:
        found, resolved = _lookup_ref(full_match.group(1), context)
        return resolved if found else value

    def _replace(match: re.Match[str]) -> str:
        found, resolved = _lookup_ref(match.group(1), context)
        if not found or resolved is None:
            return match.group(0)
        return str(resolved)

    return _REF_RE.sub(_replace, value)


__all__ = [
    "MAX_DELAY_SECONDS",
    "NodeExecutorRegistry",
    "UnknownNodeTypeError",
    "WorkflowServices",
    "build_workflow_services",
    "resolve_connector_for",
]
