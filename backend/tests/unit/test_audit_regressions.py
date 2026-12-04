"""Regression tests for Hito 1A audit fixes (Odoo JSON-RPC, SSRF, RBAC, imports)."""

import pytest

from app.connectors.base import ConnectorContext, ConnectorError, ConnectorResult
from app.connectors.http import GenericHTTPConnector
from app.connectors.odoo import OdooConnector, _without_rpc_error
from app.core.rbac import Role, role_at_least
from app.services.task_orchestrator import TaskOrchestrator


class TestOdooConnectorFixes:
    def test_client_uses_odoo_timeout_setting(self) -> None:
        ctx = ConnectorContext(
            org_id="00000000-0000-0000-0000-000000000001",
            provider="odoo",
            config={"host": "https://demo.odoo.com", "database": "demo"},
        )
        connector = OdooConnector(ctx)
        client = connector.client
        assert client.timeout.read is not None

    def test_without_rpc_error_unwraps_result(self) -> None:
        raw = ConnectorResult(ok=True, data={"jsonrpc": "2.0", "id": 1, "result": 42}, status_code=200)
        unwrapped = _without_rpc_error(raw)
        assert unwrapped.ok is True
        assert unwrapped.data == 42

    def test_without_rpc_error_handles_rpc_error(self) -> None:
        raw = ConnectorResult(
            ok=True,
            data={"jsonrpc": "2.0", "id": 1, "error": {"message": "Access Denied"}},
            status_code=200,
        )
        failed = _without_rpc_error(raw)
        assert failed.ok is False
        assert "Access Denied" in (failed.error or "")


class TestHTTPConnectorSSRF:
    @pytest.mark.parametrize(
        "url",
        [
            "http://localhost:8000/secret",
            "http://127.0.0.1:5432/",
            "http://169.254.169.254/latest/meta-data/",
            "http://10.0.0.5/internal",
            "http://192.168.1.1/admin",
            "http://service.local/api",
            "file:///etc/passwd",
        ],
    )
    def test_private_and_local_urls_blocked(self, url: str) -> None:
        with pytest.raises(ConnectorError):
            GenericHTTPConnector._validate_url(url)

    def test_public_https_url_allowed(self) -> None:
        GenericHTTPConnector._validate_url("https://api.github.com/repos/org/repo")


class TestImportAndRbacRegressions:
    def test_task_orchestrator_importable_with_list_method(self) -> None:
        assert hasattr(TaskOrchestrator, "list")
        assert hasattr(TaskOrchestrator, "agent_runs")

    def test_viewer_does_not_satisfy_member_role(self) -> None:
        assert role_at_least(Role.VIEWER, Role.MEMBER) is False
        assert role_at_least(Role.MEMBER, Role.MEMBER) is True
        assert role_at_least(Role.ADMIN, Role.MEMBER) is True
