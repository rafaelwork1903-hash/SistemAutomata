"""Organization-scoped tool executor — dispatches AI tool calls to real connectors & MCP."""

from __future__ import annotations

import logging
import re
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.mcp_bridge import MCPBridge, MCPError
from app.ai.tool_registry import RiskLevel, ToolSpec
from app.connectors import (
    ConnectorContext,
    GenericHTTPConnector,
    get_connector,
)
from app.core.crypto import VaultError, decrypt_secret, extract_access_token
from app.core.observability import metrics_registry
from app.db.models import (
    ActorType,
    Integration,
    IntegrationStatus,
    Provider,
    SandboxStatus,
    Task,
    TaskStatus,
)
from app.services.audit_service import record_audit
from app.services.notification_router import NotificationRouter
from app.services.quota_service import QuotaExceededError, QuotaService
from app.services.sandbox_service import SandboxError, SandboxService

logger = logging.getLogger(__name__)


def _slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_") or "server"


def _connector_result_dict(result: Any) -> dict[str, Any]:
    return {
        "ok": bool(result.ok),
        "data": result.data,
        "error": result.error,
        "status_code": result.status_code,
    }


class OrgToolExecutor:
    """Executes vetted tools within an organization's RLS & vault context."""

    def __init__(
        self,
        session: AsyncSession,
        org_id: str | uuid.UUID,
        actor_user_id: str | uuid.UUID | None = None,
        http_client: httpx.AsyncClient | None = None,
    ):
        self.session = session
        self.org_id = uuid.UUID(str(org_id))
        self.actor_user_id = uuid.UUID(str(actor_user_id)) if actor_user_id else None
        self.http_client = http_client

    async def __call__(self, spec: ToolSpec, args: dict[str, Any]) -> dict[str, Any]:
        output = await self._dispatch(spec, args)
        if spec.risk_level != RiskLevel.READ:
            await record_audit(
                self.session,
                org_id=self.org_id,
                actor_user_id=self.actor_user_id,
                actor_type=ActorType.AGENT.value,
                action=f"tool.{spec.name}",
                resource_type="tool",
                data={"args_keys": sorted(args.keys()), "ok": bool(output.get("ok"))},
            )
        return output

    async def _dispatch(self, spec: ToolSpec, args: dict[str, Any]) -> dict[str, Any]:
        name = spec.name
        if name == "http_request":
            return await self._exec_http(args)
        if name.startswith("linear_"):
            return await self._exec_linear(name, args)
        if name.startswith("github_"):
            return await self._exec_github(name, args)
        if name.startswith("odoo_"):
            return await self._exec_odoo(name, args)
        if name == "slack_post_message":
            return await self._exec_slack(args)
        if name == "notify_user":
            return await self._exec_notify(args)
        if name == "update_task":
            return await self._exec_update_task(args)
        if name == "sandbox_run":
            return await self._exec_sandbox(args)
        if name.startswith("mcp__"):
            return await self._exec_mcp(name, args)
        return {"ok": False, "error": f"No executor handler for tool {name!r}"}

    # ---------------------------------------------------------------- helpers

    async def _get_integration(self, provider: str, name: str | None = None) -> Integration:
        conditions = [
            Integration.org_id == self.org_id,
            Integration.provider == provider,
            Integration.status == IntegrationStatus.CONNECTED.value,
        ]
        result = await self.session.execute(
            select(Integration).where(*conditions).order_by(Integration.created_at.asc())
        )
        integrations = list(result.scalars())
        if name:
            for item in integrations:
                if _slugify(item.name) == name or item.name == name:
                    return item
        if not integrations:
            raise RuntimeError(f"No connected '{provider}' integration for this organization")
        return integrations[0]

    async def _connector(self, provider: str) -> Any:
        integration = await self._get_integration(provider)
        context = ConnectorContext(
            org_id=str(self.org_id),
            provider=provider,
            config=integration.config or {},
            secret_envelope=integration.secret_envelope,
        )
        return get_connector(provider, context, client=self.http_client)

    async def discover_mcp_tools(self) -> list[ToolSpec]:
        """Discover tools from all connected MCP integrations for this org."""
        result = await self.session.execute(
            select(Integration)
            .where(
                Integration.org_id == self.org_id,
                Integration.provider == Provider.MCP.value,
                Integration.status == IntegrationStatus.CONNECTED.value,
            )
            .order_by(Integration.created_at.asc())
        )
        specs: list[ToolSpec] = []
        for integration in result.scalars():
            config = dict(integration.config or {})
            read_only_tools = {str(t) for t in config.get("read_only_tools", []) or []}
            bridge = MCPBridge(str(self.org_id), config)
            try:
                tools = await bridge.list_tools()
            except MCPError as exc:
                logger.warning("MCP discovery failed for %s: %s", integration.name, exc)
                continue
            safe_server = _slugify(integration.name)
            for item in tools:
                risk = RiskLevel.READ if item.name in read_only_tools else RiskLevel.WRITE_CRITICAL
                specs.append(
                    ToolSpec(
                        name=f"mcp__{safe_server}__{item.name}",
                        description=item.description or f"MCP tool {item.name} ({integration.name})",
                        parameters=item.input_schema or {"type": "object", "properties": {}},
                        requires_approval=(risk == RiskLevel.WRITE_CRITICAL),
                        risk_level=risk,
                    )
                )
        return specs

    # ------------------------------------------------------------ tool impls

    async def _exec_http(self, args: dict[str, Any]) -> dict[str, Any]:
        connector = GenericHTTPConnector(
            ConnectorContext(org_id=str(self.org_id), provider="http"),
            client=self.http_client,
        )
        try:
            result = await connector.call(
                method=str(args["method"]).upper(),
                url=str(args["url"]),
                headers=args.get("headers"),
                json_body=args.get("json"),
                timeout=15.0,
            )
        finally:
            if self.http_client is None:
                await connector.close()
        return _connector_result_dict(result)

    async def _exec_linear(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        connector = await self._connector(Provider.LINEAR.value)
        try:
            if name == "linear_list_issues":
                result = await connector.list_issues(
                    team_id=args.get("team_id"),
                    first=int(args.get("first", 25)),
                )
            elif name == "linear_create_issue":
                result = await connector.create_issue(
                    team_id=str(args["team_id"]),
                    title=str(args["title"]),
                    description=str(args.get("description", "")),
                )
            elif name == "linear_update_issue":
                result = await connector.update_issue(
                    issue_id=str(args["issue_id"]),
                    title=args.get("title"),
                    description=args.get("description"),
                    state_id=args.get("state_id"),
                )
            else:
                return {"ok": False, "error": f"Unknown Linear tool {name!r}"}
        finally:
            if self.http_client is None:
                await connector.close()
        return _connector_result_dict(result)

    async def _exec_github(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        connector = await self._connector(Provider.GITHUB.value)
        try:
            owner = str(args["owner"])
            repo = str(args["repo"])
            if name == "github_list_prs":
                result = await connector.list_pull_requests(
                    owner, repo, state=str(args.get("state", "open")), first=int(args.get("first", 25))
                )
            elif name == "github_get_repo":
                result = await connector.get_repository(owner, repo)
            elif name == "github_get_file":
                result = await connector.get_file_content(owner, repo, str(args["path"]), ref=args.get("ref"))
            elif name == "github_get_pr_diff":
                result = await connector.get_pull_request_diff(owner, repo, int(args["pull_number"]))
            elif name == "github_add_comment":
                result = await connector.add_issue_comment(owner, repo, int(args["issue_number"]), str(args["body"]))
            elif name == "github_create_issue":
                result = await connector.create_issue(owner, repo, str(args["title"]), body=str(args.get("body", "")))
            elif name == "github_create_draft_pr":
                head = str(args["head"])
                base = str(args.get("base") or "main")
                files = args.get("files") or []
                if files:
                    branch_res = await connector.create_branch(
                        owner, repo, head, from_branch=str(args.get("from_branch") or base)
                    )
                    if not branch_res.ok and branch_res.status_code != 422:
                        return _connector_result_dict(branch_res)
                    for item in files:
                        file_res = await connector.create_or_update_file(
                            owner=owner,
                            repo=repo,
                            path=str(item["path"]),
                            content=str(item["content"]),
                            message=str(item.get("message") or f"chore: update {item['path']}"),
                            branch=head,
                            sha=item.get("sha"),
                        )
                        if not file_res.ok:
                            return _connector_result_dict(file_res)
                result = await connector.create_pull_request(
                    owner=owner,
                    repo=repo,
                    title=str(args["title"]),
                    head=head,
                    base=base,
                    body=str(args.get("body", "")),
                    draft=True,
                )
            else:
                return {"ok": False, "error": f"Unknown GitHub tool {name!r}"}
        finally:
            if self.http_client is None:
                await connector.close()
        return _connector_result_dict(result)

    async def _exec_odoo(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        connector = await self._connector(Provider.ODOO.value)
        try:
            model = str(args["model"])
            if name == "odoo_search_read":
                result = await connector.search_read(
                    model=model,
                    domain=list(args.get("domain") or []),
                    fields=list(args.get("fields") or []),
                    limit=int(args.get("limit", 50)),
                )
            elif name == "odoo_create_record":
                result = await connector.create_record(model=model, values=dict(args["values"]))
            elif name == "odoo_write_record":
                result = await connector.write_record(
                    model=model, record_id=int(args["record_id"]), values=dict(args["values"])
                )
            else:
                return {"ok": False, "error": f"Unknown Odoo tool {name!r}"}
        finally:
            if self.http_client is None:
                await connector.close()
        return _connector_result_dict(result)

    async def _exec_slack(self, args: dict[str, Any]) -> dict[str, Any]:
        connector = await self._connector(Provider.SLACK.value)
        try:
            result = await connector.post_message(channel=str(args["channel"]), text=str(args["text"]))
        finally:
            if self.http_client is None:
                await connector.close()
        return _connector_result_dict(result)

    async def _exec_notify(self, args: dict[str, Any]) -> dict[str, Any]:
        router = NotificationRouter(self.session, self.org_id)
        channels = [str(c) for c in (args.get("channels") or ["in_app"])]
        results = await router.dispatch(
            user_id=str(args["user_id"]),
            title=str(args["title"]),
            body=str(args.get("body") or ""),
            category="agent",
            channels=channels,
        )
        return {
            "ok": any(r.ok for r in results),
            "dispatched": [{"channel": r.channel, "ok": r.ok, "detail": r.detail} for r in results],
        }

    async def _exec_update_task(self, args: dict[str, Any]) -> dict[str, Any]:
        task = await self.session.get(Task, uuid.UUID(str(args["task_id"])))
        if task is None or task.org_id != self.org_id:
            return {"ok": False, "error": "Task not found in this organization"}
        task.status = str(args["status"])
        if args.get("priority"):
            task.priority = str(args["priority"])
        if task.status == TaskStatus.DONE.value and task.completed_at is None:
            task.completed_at = datetime.now(UTC)
        elif task.status != TaskStatus.DONE.value:
            task.completed_at = None
        await self.session.flush()
        return {"ok": True, "task_id": str(task.id), "status": task.status}

    async def _exec_mcp(self, full_name: str, args: dict[str, Any]) -> dict[str, Any]:
        parts = full_name.split("__", 2)
        if len(parts) != 3:
            return {"ok": False, "error": f"Invalid MCP tool identifier {full_name!r}"}
        _, server_slug, tool_name = parts
        integration = await self._get_integration(Provider.MCP.value, name=server_slug)
        bridge = MCPBridge(str(self.org_id), dict(integration.config or {}))
        try:
            result = await bridge.call_tool(tool_name, args)
        except MCPError as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": not result.is_error, "content": result.content}

    async def _resolve_github_token(self) -> str | None:
        try:
            integration = await self._get_integration(Provider.GITHUB.value)
        except RuntimeError:
            return None
        if not integration.secret_envelope:
            return None
        try:
            plaintext = decrypt_secret(str(self.org_id), integration.secret_envelope)
        except VaultError:
            return None
        token = extract_access_token(plaintext)
        return token or None

    async def _exec_sandbox(self, args: dict[str, Any]) -> dict[str, Any]:
        try:
            await QuotaService(self.session, self.org_id).check_quota(
                self.org_id, "sandbox_runs"
            )
        except QuotaExceededError as exc:
            return {"ok": False, "error": str(exc)}

        repo_url = args.get("repo_url")
        use_token = bool(args.get("use_github_token", True))
        github_token: str | None = None
        if repo_url and use_token:
            github_token = await self._resolve_github_token()

        service = SandboxService(self.session, self.org_id)
        try:
            run = await service.execute_in_sandbox(
                self.org_id,
                repo_url=str(repo_url) if repo_url else None,
                ref=str(args["ref"]) if args.get("ref") else None,
                commands=[str(c) for c in (args.get("commands") or [])],
                github_token=github_token,
                timeout_seconds=int(args["timeout_seconds"])
                if args.get("timeout_seconds") is not None
                else None,
                actor_user_id=self.actor_user_id,
            )
        except SandboxError as exc:
            return {"ok": False, "error": str(exc)}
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


__all__ = ["OrgToolExecutor"]
