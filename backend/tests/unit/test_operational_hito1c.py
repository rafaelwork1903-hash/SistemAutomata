"""Unit tests for Hito 1C operational layer (RiskLevel, OrgToolExecutor, DAG refs, HMAC, sync)."""

from __future__ import annotations

import hashlib
import hmac
import time
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from app.ai.mcp_bridge import MCPTool, MCPToolResult
from app.ai.tool_executor import OrgToolExecutor
from app.ai.tool_registry import RiskLevel, ToolSpec, get_tool, list_tools
from app.api.v1.webhooks import _verify_github_signature, _verify_slack_signature
from app.connectors.base import ConnectorResult
from app.db.models import Integration, Task
from app.services.task_orchestrator import TaskOrchestrator
from app.workflows.node_executors import NodeExecutorRegistry, WorkflowServices, _resolve_ref


def _make_session() -> MagicMock:
    session = MagicMock()
    session.add = MagicMock()
    session.flush = AsyncMock()
    session.get = AsyncMock(return_value=None)
    session.execute = AsyncMock()
    return session


class TestRiskLevelAndTools:
    def test_risk_levels_and_approval_enforcement(self) -> None:
        listed = {item["name"]: item for item in list_tools()}
        expected = {
            "linear_list_issues": RiskLevel.READ.value,
            "github_list_prs": RiskLevel.READ.value,
            "github_get_repo": RiskLevel.READ.value,
            "github_get_file": RiskLevel.READ.value,
            "github_get_pr_diff": RiskLevel.READ.value,
            "github_add_comment": RiskLevel.WRITE_SOFT.value,
            "github_create_draft_pr": RiskLevel.WRITE_CRITICAL.value,
            "odoo_search_read": RiskLevel.READ.value,
            "odoo_create_record": RiskLevel.WRITE_CRITICAL.value,
            "odoo_write_record": RiskLevel.WRITE_CRITICAL.value,
        }
        for name, level in expected.items():
            assert listed[name]["risk_level"] == level
            spec = get_tool(name)
            if level == RiskLevel.WRITE_CRITICAL.value:
                assert spec.requires_approval is True

    def test_write_critical_always_forces_requires_approval(self) -> None:
        spec = ToolSpec(
            name="danger_op",
            description="x",
            parameters={"type": "object", "properties": {}},
            requires_approval=False,
            risk_level=RiskLevel.WRITE_CRITICAL,
        )
        assert spec.requires_approval is True


class TestOrgToolExecutor:
    async def test_odoo_read_and_write_audit(self) -> None:
        org_id = uuid.uuid4()
        session = _make_session()
        integration = Integration(
            id=uuid.uuid4(),
            org_id=org_id,
            provider="odoo",
            name="Odoo prod",
            config={"host": "https://erp.example.com", "database": "prod"},
            status="connected",
        )
        scalars = MagicMock()
        scalars.__iter__ = lambda self: iter([integration])
        result_mock = MagicMock()
        result_mock.scalars.return_value = scalars
        session.execute = AsyncMock(return_value=result_mock)

        fake_odoo = MagicMock()
        fake_odoo.search_read = AsyncMock(return_value=ConnectorResult(ok=True, data=[{"id": 1}]))
        fake_odoo.write_record = AsyncMock(return_value=ConnectorResult(ok=True, data=True))
        fake_odoo.close = AsyncMock()

        executor = OrgToolExecutor(session, org_id)
        with patch("app.ai.tool_executor.get_connector", return_value=fake_odoo):
            read_out = await executor(get_tool("odoo_search_read"), {"model": "res.partner"})
            assert read_out["ok"] is True
            assert session.add.call_count == 0  # READ does not emit AuditLog

            write_out = await executor(
                get_tool("odoo_write_record"),
                {"model": "res.partner", "record_id": 1, "values": {"name": "Acme"}},
            )
            assert write_out["ok"] is True
            assert session.add.call_count == 1  # WRITE_CRITICAL emits AuditLog
        assert fake_odoo.close.await_count == 2

    async def test_github_create_draft_pr_commits_files_and_opens_draft(self) -> None:
        org_id = uuid.uuid4()
        session = _make_session()
        integration = Integration(
            id=uuid.uuid4(),
            org_id=org_id,
            provider="github",
            name="GitHub main",
            config={},
            status="connected",
        )
        result_mock = MagicMock()
        result_mock.scalars.return_value = [integration]
        session.execute = AsyncMock(return_value=result_mock)

        fake_gh = MagicMock()
        fake_gh.create_branch = AsyncMock(return_value=ConnectorResult(ok=True, data={"ref": "refs/heads/fix/1"}))
        fake_gh.create_or_update_file = AsyncMock(return_value=ConnectorResult(ok=True, data={"commit": {}}))
        fake_gh.create_pull_request = AsyncMock(
            return_value=ConnectorResult(ok=True, data={"number": 7, "draft": True})
        )
        fake_gh.close = AsyncMock()

        executor = OrgToolExecutor(session, org_id)
        with patch("app.ai.tool_executor.get_connector", return_value=fake_gh):
            out = await executor(
                get_tool("github_create_draft_pr"),
                {
                    "owner": "acme",
                    "repo": "app",
                    "title": "Fix bug",
                    "head": "fix/1",
                    "files": [{"path": "README.md", "content": "hi"}],
                },
            )
        assert out["ok"] is True
        assert out["data"]["draft"] is True
        fake_gh.create_branch.assert_awaited_once()
        fake_gh.create_or_update_file.assert_awaited_once()
        fake_gh.create_pull_request.assert_awaited_once()

    async def test_mcp_discovery_and_execution(self) -> None:
        org_id = uuid.uuid4()
        session = _make_session()
        integration = Integration(
            id=uuid.uuid4(),
            org_id=org_id,
            provider="mcp",
            name="Docs Server",
            config={"url": "https://mcp.example.com", "read_only_tools": ["search_docs"]},
            status="connected",
        )
        result_mock = MagicMock()
        result_mock.scalars.return_value = [integration]
        session.execute = AsyncMock(return_value=result_mock)

        executor = OrgToolExecutor(session, org_id)
        with patch("app.ai.tool_executor.MCPBridge") as bridge_cls:
            bridge = bridge_cls.return_value
            bridge.list_tools = AsyncMock(
                return_value=[
                    MCPTool(name="search_docs", description="Search"),
                    MCPTool(name="delete_doc", description="Delete"),
                ]
            )
            bridge.call_tool = AsyncMock(return_value=MCPToolResult(content="done", is_error=False))

            discovered = await executor.discover_mcp_tools()
            by_name = {spec.name: spec for spec in discovered}
            assert by_name["mcp__docs_server__search_docs"].risk_level == RiskLevel.READ
            assert by_name["mcp__docs_server__search_docs"].requires_approval is False
            assert by_name["mcp__docs_server__delete_doc"].risk_level == RiskLevel.WRITE_CRITICAL
            assert by_name["mcp__docs_server__delete_doc"].requires_approval is True

            res = await executor(by_name["mcp__docs_server__delete_doc"], {"id": "1"})
            assert res == {"ok": True, "content": "done"}


class TestNodeExecutorsAndRefs:
    def test_resolve_ref_partial_typed_and_alias(self) -> None:
        context = {
            "input": {"title": "DB caída", "pr_number": 42, "pr_title": "Fix pool"},
            "nodes": {"format": {"text": "Hola mundo", "count": 3}},
        }
        assert _resolve_ref("🚨 {{input.title}}", context) == "🚨 DB caída"
        assert (
            _resolve_ref("Revisar PR #{{input.pr_number}}: {{input.pr_title}}", context)
            == "Revisar PR #42: Fix pool"
        )
        assert _resolve_ref("{{input.pr_number}}", context) == 42
        assert _resolve_ref("{{nodes.format.count}}", context) == 3
        assert _resolve_ref("{{format.text}}", context) == "Hola mundo"
        assert _resolve_ref("{{missing.key}}", context) == "{{missing.key}}"

    async def test_node_odoo_action(self) -> None:
        session = _make_session()
        fake_odoo = MagicMock()
        fake_odoo.search_read = AsyncMock(return_value=ConnectorResult(ok=True, data=[{"id": 9}]))
        fake_odoo.close = AsyncMock()
        services = WorkflowServices(org_id=str(uuid.uuid4()), extra={"session": session})
        registry = NodeExecutorRegistry(services)
        with patch("app.workflows.node_executors._connector_factory", AsyncMock(return_value=fake_odoo)):
            res = await registry.execute(
                "odoo_action",
                {"action": "search_read", "model": "sale.order", "limit": 5},
                {"input": {}, "nodes": {}},
            )
        assert res["ok"] is True
        assert res["data"] == [{"id": 9}]


class TestWebhookSignaturesAndSync:
    def test_verify_slack_signature(self) -> None:
        secret = "slack-secret-123"
        now = 1_700_000_000.0
        ts = str(int(now - 30))
        body = b"command=%2Fautomata&text=status"
        sig = "v0=" + hmac.new(secret.encode(), f"v0:{ts}:".encode() + body, hashlib.sha256).hexdigest()

        assert _verify_slack_signature(secret, ts, body, sig, now=now) is True
        assert _verify_slack_signature(secret, ts, body, "v0=bad", now=now) is False
        # Replay > 300s rejected
        assert _verify_slack_signature(secret, str(int(now - 400)), body, sig, now=now) is False

    def test_verify_github_signature(self) -> None:
        secret = "gh-secret"
        body = b'{"action":"opened"}'
        sig = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        assert _verify_github_signature(secret, body, sig) is True
        assert _verify_github_signature(secret, body, "sha256=deadbeef") is False
        assert _verify_github_signature(secret, body, "missingprefix") is False

    async def test_task_orchestrator_sync_respects_human_vs_agent_and_best_effort(self) -> None:
        org_id = uuid.uuid4()
        session = _make_session()
        linear_int = Integration(
            id=uuid.uuid4(),
            org_id=org_id,
            provider="linear",
            name="Linear",
            config={"default_team_id": "team-1", "ai_label": "ai-agent"},
            status="connected",
        )
        result_mock = MagicMock()
        result_mock.scalars.return_value = [linear_int]
        session.execute = AsyncMock(return_value=result_mock)

        fake_linear = MagicMock()
        fake_linear.list_labels = AsyncMock(
            return_value=ConnectorResult(ok=True, data={"nodes": [{"id": "lbl-ai", "name": "ai-agent"}]})
        )
        fake_linear.create_issue = AsyncMock(
            return_value=ConnectorResult(ok=True, data={"id": "iss-1", "url": "https://linear.app/x", "identifier": "OPS-1"})
        )
        fake_linear.close = AsyncMock()

        orch = TaskOrchestrator(session, org_id)
        with patch("app.services.task_orchestrator.get_connector", return_value=fake_linear), patch(
            "app.services.task_orchestrator.publish_event", AsyncMock()
        ):
            human_task = Task(
                id=uuid.uuid4(),
                org_id=org_id,
                title="Tarea humana",
                assignee_type="human",
                agent_label_authorized=False,
                metadata_={},
            )
            await orch._sync_external_integrations(human_task)
            assert fake_linear.create_issue.call_args.kwargs["label_ids"] is None

            agent_task = Task(
                id=uuid.uuid4(),
                org_id=org_id,
                title="Tarea agente",
                assignee_type="agent",
                agent_label_authorized=True,
                metadata_={},
            )
            await orch._sync_external_integrations(agent_task)
            assert fake_linear.create_issue.call_args.kwargs["label_ids"] == ["lbl-ai"]

            # Best-effort: external error must not raise
            fake_linear.create_issue = AsyncMock(side_effect=RuntimeError("network down"))
            await orch._sync_external_integrations(
                SimpleNamespace(
                    id=uuid.uuid4(),
                    title="Fail safe",
                    description="",
                    assignee_type="human",
                    agent_label_authorized=False,
                    linear_issue_id=None,
                    metadata_={},
                )  # type: ignore[arg-type]
            )
            assert time.time() > 0
