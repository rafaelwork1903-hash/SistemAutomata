"""Unit tests for Fase 2C: Ephemeral Docker Sandbox, AI tool & DAG node."""

from __future__ import annotations

import base64
import json
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.ai.tool_executor import OrgToolExecutor
from app.ai.tool_registry import RiskLevel, get_tool, list_tools
from app.core.crypto import encrypt_secret
from app.db.models import AuditLog, Integration, SandboxRun, SandboxStatus
from app.services.sandbox_service import (
    DockerSandboxRunner,
    SandboxError,
    SandboxExecutionResult,
    SandboxService,
    SandboxUnavailableError,
    SandboxValidationError,
    build_sandbox_script,
    mask_tokens,
    truncate_output,
    validate_commands,
    validate_ref,
    validate_repo_url,
)
from app.workflows.node_executors import NodeExecutorRegistry, WorkflowServices


def _make_session() -> MagicMock:
    session = MagicMock()
    session.add = MagicMock()
    session.flush = AsyncMock()
    session.delete = AsyncMock()
    session.get = AsyncMock(return_value=None)
    session.execute = AsyncMock()
    return session


class _FakeRunner:
    def __init__(self, result: SandboxExecutionResult | Exception) -> None:
        self.result = result
        self.run_calls: list[dict] = []
        self.cleanup_calls: list[str] = []

    async def run(self, **kwargs) -> SandboxExecutionResult:
        self.run_calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result

    async def cleanup(self, container_name: str) -> None:
        self.cleanup_calls.append(container_name)


class TestSandboxValidationAndMasking:
    @pytest.mark.parametrize(
        "bad_url",
        [
            "",
            "   ",
            "http://github.com/acme/repo.git",
            "file:///etc/passwd",
            "ssh://git@github.com/acme/repo.git",
            "git://github.com/acme/repo.git",
            "https://localhost/acme/repo.git",
            "https://127.0.0.1/acme/repo.git",
            "https://169.254.169.254/latest/meta-data",
            "https://10.0.0.5/internal/repo.git",
            "https://172.16.0.10/repo.git",
            "https://192.168.1.5/repo.git",
            "https://repo.internal/team/app.git",
            "https://user:secret@github.com/acme/repo.git",
            "--upload-pack=/tmp/evil",
            "https://github.com/acme/repo.git --upload-pack=evil",
            "https://github.com/acme/repo.git\nrm -rf /",
        ],
    )
    def test_validate_repo_url_blocks_ssrf_and_flag_injection(self, bad_url: str) -> None:
        with pytest.raises(SandboxValidationError):
            validate_repo_url(bad_url)

    def test_validate_repo_url_accepts_https(self) -> None:
        assert (
            validate_repo_url("  https://github.com/acme/sistemautomata.git  ")
            == "https://github.com/acme/sistemautomata.git"
        )

    def test_validate_ref_rejects_flags_and_traversal(self) -> None:
        for bad in ("", "-evil", "--option", "feat/../main", "branch with spaces"):
            with pytest.raises(SandboxValidationError):
                validate_ref(bad)
        assert validate_ref("feat/fase-2c") == "feat/fase-2c"

    def test_validate_commands_bounds(self) -> None:
        with pytest.raises(SandboxValidationError):
            validate_commands([])
        with pytest.raises(SandboxValidationError):
            validate_commands(["   "])
        with pytest.raises(SandboxValidationError):
            validate_commands(["echo ok\x00"])
        assert validate_commands(["  pytest -q  "]) == ["pytest -q"]

    def test_mask_tokens_scrubs_raw_url_and_basic_forms(self) -> None:
        secret = "ghp_abc+123/xyz="
        basic = base64.b64encode(f"x-access-token:{secret}".encode()).decode()
        text = f"clone https://x-access-token:{secret}@github.com auth={basic} q=ghp_abc%2B123%2Fxyz%3D"
        masked = mask_tokens(text, [secret])
        assert secret not in masked
        assert basic not in masked
        assert "ghp_abc%2B123%2Fxyz%3D" not in masked
        assert "***REDACTED***" in masked

    def test_truncate_output_respects_max_bytes(self) -> None:
        text, truncated = truncate_output("a" * 500, 100)
        assert truncated is True
        assert len(text.encode("utf-8")) <= 100
        assert text.endswith("[truncated]")


class TestDockerRunnerAndSandboxService:
    def test_docker_args_enforce_hardening_and_hide_secret_from_argv(self) -> None:
        runner = DockerSandboxRunner()
        args = runner.build_docker_args(
            container_name="sa-sbx-123",
            image="python:3.12-slim",
            script="pytest -q",
            env_keys=["GITHUB_TOKEN", "SANDBOX_REPO_URL"],
            cpu_limit="1.0",
            memory_limit="512m",
            network="none",
        )
        joined = " ".join(args)
        assert "--rm" in args
        assert "--read-only" in args
        assert "--pids-limit" in args and "128" in args
        assert "/tmp:rw,noexec,nosuid" in args
        assert "--security-opt" in args and "no-new-privileges" in args
        assert "--network" in args and "none" in args
        assert "-e GITHUB_TOKEN" in joined
        assert "ghp_" not in joined

    def test_build_sandbox_script_uses_double_dash_before_repo_url(self) -> None:
        script = build_sandbox_script(["pytest -q"], has_repo=True, has_ref=True)
        assert '-- "$SANDBOX_REPO_URL" /workspace/repo' in script
        assert '--branch "$SANDBOX_REF"' in script

    async def test_runner_timeout_kills_process_and_runs_cleanup(self) -> None:
        runner = DockerSandboxRunner()
        mock_proc = MagicMock()
        mock_proc.kill = MagicMock()
        mock_proc.returncode = -9
        mock_proc.communicate = AsyncMock(
            side_effect=[TimeoutError(), (b"partial out", b"timed out")]
        )

        with (
            patch("app.services.sandbox_service.shutil.which", return_value="/usr/bin/docker"),
            patch(
                "app.services.sandbox_service.asyncio.create_subprocess_exec",
                AsyncMock(return_value=mock_proc),
            ),
            patch.object(runner, "cleanup", AsyncMock()) as cleanup_mock,
        ):
            res = await runner.run(
                container_name="sa-sbx-timeout",
                image="python:3.12-slim",
                script="sleep 999",
                env={},
                timeout_seconds=1,
                cpu_limit="1.0",
                memory_limit="512m",
                network="none",
            )
        assert res.timed_out is True
        assert res.exit_code is None
        mock_proc.kill.assert_called_once()
        cleanup_mock.assert_awaited_once_with("sa-sbx-timeout")

    async def test_runner_raises_503_error_when_docker_missing(self) -> None:
        runner = DockerSandboxRunner()
        with (
            patch("app.services.sandbox_service.shutil.which", return_value=None),
            pytest.raises(SandboxUnavailableError),
        ):
            await runner.run(
                container_name="sa-sbx-missing",
                image="python:3.12-slim",
                script="echo hi",
                env={},
                timeout_seconds=10,
                cpu_limit="1.0",
                memory_limit="512m",
                network="none",
            )

    async def test_service_raises_when_sandbox_disabled(self) -> None:
        session = _make_session()
        service = SandboxService(session, uuid.uuid4(), runner=_FakeRunner(
            SandboxExecutionResult(exit_code=0, stdout="ok", stderr="")
        ))
        with (
            patch("app.services.sandbox_service.settings.sandbox_enabled", False),
            pytest.raises(SandboxUnavailableError),
        ):
            await service.execute_in_sandbox(commands=["echo hi"])

    async def test_service_masks_tokens_records_audit_and_cleans_up_on_error(self) -> None:
        org_id = uuid.uuid4()
        actor_id = uuid.uuid4()
        session = _make_session()
        secret = "ghp_secret_leak_42"
        runner = _FakeRunner(
            SandboxExecutionResult(
                exit_code=0,
                stdout=f"ok token={secret}",
                stderr=f"warn {secret}",
                duration_ms=55,
            )
        )
        service = SandboxService(session, org_id, runner=runner)
        with patch.multiple(
            "app.services.sandbox_service.settings",
            sandbox_enabled=True,
            sandbox_max_output_bytes=65536,
        ):
            run = await service.execute_in_sandbox(
                org_id,
                repo_url="https://github.com/acme/repo.git",
                ref="main",
                commands=["pytest -q"],
                github_token=secret,
                actor_user_id=actor_id,
            )

        assert isinstance(run, SandboxRun)
        assert run.status == SandboxStatus.SUCCEEDED.value
        assert run.exit_code == 0
        assert secret not in run.stdout
        assert secret not in run.stderr
        assert "***REDACTED***" in run.stdout
        assert len(runner.cleanup_calls) == 1
        added_types = [type(call.args[0]) for call in session.add.call_args_list]
        assert SandboxRun in added_types
        assert AuditLog in added_types

        # Even if runner crashes, cleanup() in finally still executes and error is masked.
        broken_runner = _FakeRunner(RuntimeError(f"boom {secret}"))
        broken_service = SandboxService(session, org_id, runner=broken_runner)
        with (
            patch("app.services.sandbox_service.settings.sandbox_enabled", True),
            pytest.raises(SandboxError) as exc_info,
        ):
            await broken_service.execute_in_sandbox(
                commands=["pytest -q"],
                github_token=secret,
            )
        assert secret not in str(exc_info.value)
        assert len(broken_runner.cleanup_calls) == 1


class TestSandboxToolAndDagNode:
    def test_sandbox_run_tool_is_write_critical(self) -> None:
        spec = get_tool("sandbox_run")
        assert spec.risk_level == RiskLevel.WRITE_CRITICAL
        assert spec.requires_approval is True
        listed = {item["name"]: item for item in list_tools()}
        assert listed["sandbox_run"]["risk_level"] == RiskLevel.WRITE_CRITICAL.value

    async def test_org_tool_executor_runs_sandbox_with_oauth_token(self) -> None:
        org_id = uuid.uuid4()
        session = _make_session()
        envelope = encrypt_secret(
            str(org_id),
            json.dumps({"access_token": "gho_tool_secret_777", "token_type": "bearer"}),
        )
        gh_int = Integration(
            id=uuid.uuid4(),
            org_id=org_id,
            provider="github",
            name="GitHub OAuth",
            config={"auth_mode": "oauth2"},
            secret_envelope=envelope,
            status="connected",
        )
        result_mock = MagicMock()
        result_mock.scalars.return_value = [gh_int]
        session.execute = AsyncMock(return_value=result_mock)

        fake_run = SimpleNamespace(
            id=uuid.uuid4(),
            status=SandboxStatus.SUCCEEDED.value,
            exit_code=0,
            stdout="tests ok",
            stderr="",
            truncated=False,
        )
        executor = OrgToolExecutor(session, org_id)
        with patch("app.ai.tool_executor.SandboxService") as svc_cls:
            svc_inst = svc_cls.return_value
            svc_inst.execute_in_sandbox = AsyncMock(return_value=fake_run)
            out = await executor(
                get_tool("sandbox_run"),
                {
                    "repo_url": "https://github.com/acme/repo.git",
                    "ref": "main",
                    "commands": ["pytest -q"],
                },
            )

        assert out["ok"] is True
        assert out["exit_code"] == 0
        assert svc_inst.execute_in_sandbox.call_args.kwargs["github_token"] == "gho_tool_secret_777"

    async def test_node_sandbox_exec_resolves_refs_and_calls_service(self) -> None:
        org_id = str(uuid.uuid4())
        session = _make_session()
        empty_res = MagicMock()
        empty_res.scalar_one_or_none.return_value = None
        session.execute = AsyncMock(return_value=empty_res)

        services = WorkflowServices(org_id=org_id, extra={"session": session})
        registry = NodeExecutorRegistry(services)
        fake_run = SimpleNamespace(
            id=uuid.uuid4(),
            status=SandboxStatus.SUCCEEDED.value,
            exit_code=0,
            stdout="ruff ok",
            stderr="",
            truncated=False,
        )
        with patch("app.workflows.node_executors.SandboxService") as svc_cls:
            svc_inst = svc_cls.return_value
            svc_inst.execute_in_sandbox = AsyncMock(return_value=fake_run)
            res = await registry.execute(
                "sandbox_exec",
                {
                    "repo_url": "{{input.repo_url}}",
                    "ref": "{{input.ref}}",
                    "commands": ["{{input.cmd}}"],
                    "timeout_seconds": 45,
                },
                {
                    "input": {
                        "repo_url": "https://github.com/acme/app.git",
                        "ref": "main",
                        "cmd": "ruff check .",
                    },
                    "nodes": {},
                },
            )

        assert res["ok"] is True
        assert res["stdout"] == "ruff ok"
        kwargs = svc_inst.execute_in_sandbox.call_args.kwargs
        assert kwargs["repo_url"] == "https://github.com/acme/app.git"
        assert kwargs["ref"] == "main"
        assert kwargs["commands"] == ["ruff check ."]
        assert kwargs["timeout_seconds"] == 45
