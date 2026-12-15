"""Ephemeral Docker sandbox service for AI programmer & workflow execution.

Runs untrusted repository tests/linters inside hardened, single-use Docker
containers (``--rm --read-only --pids-limit 128 --security-opt no-new-privileges``)
via ``asyncio.create_subprocess_exec`` without ``shell=True`` on the host.
Tokens are masked before output truncation/persistence and containers are
always cleaned up in ``finally``.
"""

from __future__ import annotations

import asyncio
import base64
import ipaddress
import logging
import re
import shutil
import time
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol
from urllib.parse import quote, urlparse

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.db.models import ActorType, SandboxRun, SandboxStatus
from app.services.audit_service import record_audit

logger = logging.getLogger(__name__)

_REF_RE = re.compile(r"^[A-Za-z0-9._/\-]+$")
_MAX_COMMANDS = 20
_MAX_COMMAND_LEN = 4000
_REDACTED = "***REDACTED***"


class SandboxError(Exception):
    """Base error for sandbox failures."""


class SandboxValidationError(SandboxError):
    """Invalid repository URL, git ref, or command payload (HTTP 400)."""


class SandboxUnavailableError(SandboxError):
    """Sandbox disabled by configuration or Docker daemon unavailable (HTTP 503)."""


class SandboxRunNotFound(SandboxError):
    """Sandbox run does not exist in the caller's organization (HTTP 404)."""


@dataclass(slots=True)
class SandboxExecutionResult:
    """Raw execution outcome returned by a :class:`SandboxRunner`."""

    exit_code: int | None
    stdout: str
    stderr: str
    timed_out: bool = False
    duration_ms: int = 0


class SandboxRunner(Protocol):
    """Injectable container runner protocol (real Docker CLI or test fake)."""

    async def run(
        self,
        *,
        container_name: str,
        image: str,
        script: str,
        env: dict[str, str],
        timeout_seconds: int,
        cpu_limit: str,
        memory_limit: str,
        network: str,
    ) -> SandboxExecutionResult: ...

    async def cleanup(self, container_name: str) -> None: ...


def validate_repo_url(repo_url: str) -> str:
    """Allow only safe ``https://`` repository URLs (anti-SSRF & anti-flag injection)."""
    if not isinstance(repo_url, str):
        raise SandboxValidationError("repo_url must be a string")
    cleaned = repo_url.strip()
    if not cleaned:
        raise SandboxValidationError("repo_url cannot be empty")
    if cleaned.startswith("-"):
        raise SandboxValidationError("repo_url must not start with '-' (flag injection blocked)")
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise SandboxValidationError("repo_url must not contain whitespace or control characters")
    if "--upload-pack" in cleaned.lower():
        raise SandboxValidationError("repo_url contains forbidden git option")

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https":
        raise SandboxValidationError("Only https:// repository URLs are allowed")
    if parsed.username is not None or parsed.password is not None:
        raise SandboxValidationError("Embedded credentials in repo_url are not allowed")

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname:
        raise SandboxValidationError("repo_url must include a valid hostname")
    if hostname in ("localhost", "localhost.localdomain") or hostname.endswith(
        (".local", ".internal", ".localhost")
    ):
        raise SandboxValidationError("Repository host is blocked (internal/local host)")

    try:
        ip = ipaddress.ip_address(hostname)
    except ValueError:
        return cleaned

    if (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        raise SandboxValidationError("Repository IP address is blocked (private/internal range)")
    return cleaned


def validate_ref(ref: str) -> str:
    """Validate git branch/tag/commit ref against flag and path-traversal injection."""
    if not isinstance(ref, str):
        raise SandboxValidationError("ref must be a string")
    cleaned = ref.strip()
    if not cleaned:
        raise SandboxValidationError("ref cannot be empty")
    if cleaned.startswith("-") or ".." in cleaned or not _REF_RE.match(cleaned):
        raise SandboxValidationError("ref contains invalid characters or forbidden prefix")
    return cleaned


def validate_commands(commands: Sequence[str]) -> list[str]:
    """Validate the list of sequential shell commands executed in the sandbox."""
    if not isinstance(commands, (list, tuple)) or not commands:
        raise SandboxValidationError("commands must be a non-empty list")
    if len(commands) > _MAX_COMMANDS:
        raise SandboxValidationError(f"Too many commands (max {_MAX_COMMANDS})")
    validated: list[str] = []
    for raw in commands:
        if not isinstance(raw, str):
            raise SandboxValidationError("Each command must be a string")
        cmd = raw.strip()
        if not cmd:
            raise SandboxValidationError("Commands cannot be blank")
        if "\x00" in cmd:
            raise SandboxValidationError("Commands cannot contain NUL bytes")
        if len(cmd) > _MAX_COMMAND_LEN:
            raise SandboxValidationError(f"Command exceeds {_MAX_COMMAND_LEN} characters")
        validated.append(cmd)
    return validated


def mask_tokens(text: str, secrets: Sequence[str | None]) -> str:
    """Scrub secret tokens (and encoded forms) from logs and error strings."""
    if not text:
        return ""
    masked = text
    for raw in secrets:
        if not raw:
            continue
        variants = {
            raw,
            quote(raw, safe=""),
            base64.b64encode(f"x-access-token:{raw}".encode()).decode(),
        }
        for variant in variants:
            if variant:
                masked = masked.replace(variant, _REDACTED)
    return masked


def truncate_output(raw: str | bytes, max_bytes: int) -> tuple[str, bool]:
    """Truncate output safely to ``max_bytes`` UTF-8 bytes."""
    if max_bytes <= 0:
        return "", bool(raw)
    data = raw.encode("utf-8", errors="replace") if isinstance(raw, str) else raw
    if len(data) <= max_bytes:
        return data.decode("utf-8", errors="replace"), False
    suffix = "\n...[truncated]"
    suffix_bytes = len(suffix.encode("utf-8"))
    keep = max(max_bytes - suffix_bytes, 0)
    clipped = data[:keep].decode("utf-8", errors="ignore")
    return f"{clipped}{suffix}", True


def build_sandbox_script(commands: Sequence[str], *, has_repo: bool, has_ref: bool) -> str:
    """Build the POSIX ``sh`` script executed inside the ephemeral container."""
    lines = ["set -e"]
    if has_repo:
        lines.append("export GIT_TERMINAL_PROMPT=0")
        clone_flags = ["--depth", "1"]
        if has_ref:
            clone_flags.extend(["--branch", '"$SANDBOX_REF"'])
        clone_args = " ".join(clone_flags)
        lines.extend(
            [
                'if [ -n "${GITHUB_TOKEN:-}" ]; then',
                (
                    '  git -c "url.https://x-access-token:${GITHUB_TOKEN}@${SANDBOX_REPO_HOST}/.insteadOf=https://${SANDBOX_REPO_HOST}/" '
                    f'clone {clone_args} -- "$SANDBOX_REPO_URL" /workspace/repo'
                ),
                "else",
                f'  git clone {clone_args} -- "$SANDBOX_REPO_URL" /workspace/repo',
                "fi",
                "cd /workspace/repo",
            ]
        )
    lines.extend(commands)
    return "\n".join(lines)


class DockerSandboxRunner:
    """Hardened Docker CLI runner using ``asyncio.create_subprocess_exec``."""

    def __init__(self, docker_bin: str = "docker") -> None:
        self.docker_bin = docker_bin

    def build_docker_args(
        self,
        *,
        container_name: str,
        image: str,
        script: str,
        env_keys: Sequence[str],
        cpu_limit: str,
        memory_limit: str,
        network: str,
    ) -> list[str]:
        args = [
            self.docker_bin,
            "run",
            "--rm",
            "--name",
            container_name,
            "--cpus",
            str(cpu_limit),
            "--memory",
            str(memory_limit),
            "--pids-limit",
            "128",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid",
            "--tmpfs",
            "/workspace:rw,nosuid,nodev",
            "--security-opt",
            "no-new-privileges",
            "--network",
            str(network),
            "-w",
            "/workspace",
        ]
        # Forward env var names only (`-e KEY`), keeping secret values out of argv.
        for key in env_keys:
            args.extend(["-e", key])
        args.extend([image, "sh", "-c", script])
        return args

    async def run(
        self,
        *,
        container_name: str,
        image: str,
        script: str,
        env: dict[str, str],
        timeout_seconds: int,
        cpu_limit: str,
        memory_limit: str,
        network: str,
    ) -> SandboxExecutionResult:
        if shutil.which(self.docker_bin) is None:
            raise SandboxUnavailableError("Docker CLI is not available on this host")

        cmd = self.build_docker_args(
            container_name=container_name,
            image=image,
            script=script,
            env_keys=sorted(env.keys()),
            cpu_limit=cpu_limit,
            memory_limit=memory_limit,
            network=network,
        )
        proc_env = {"PATH": "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin", **env}
        started = time.monotonic()
        proc: asyncio.subprocess.Process | None = None
        try:
            try:
                proc = await asyncio.create_subprocess_exec(
                    *cmd,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                    env=proc_env,
                )
            except FileNotFoundError as exc:
                raise SandboxUnavailableError("Docker CLI binary not found") from exc

            try:
                stdout_bytes, stderr_bytes = await asyncio.wait_for(
                    proc.communicate(),
                    timeout=float(timeout_seconds),
                )
                timed_out = False
            except TimeoutError:
                timed_out = True
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
                stdout_bytes, stderr_bytes = await proc.communicate()

            duration_ms = int((time.monotonic() - started) * 1000)
            stdout = stdout_bytes.decode("utf-8", errors="replace")
            stderr = stderr_bytes.decode("utf-8", errors="replace")

            if (
                not timed_out
                and proc.returncode in (125, 126)
                and any(
                    marker in stderr.lower()
                    for marker in (
                        "cannot connect to the docker daemon",
                        "is the docker daemon running",
                        "docker.sock",
                    )
                )
            ):
                raise SandboxUnavailableError("Docker daemon is unavailable")

            return SandboxExecutionResult(
                exit_code=None if timed_out else proc.returncode,
                stdout=stdout,
                stderr=stderr,
                timed_out=timed_out,
                duration_ms=duration_ms,
            )
        finally:
            await self.cleanup(container_name)

    async def cleanup(self, container_name: str) -> None:
        if shutil.which(self.docker_bin) is None:
            return
        try:
            proc = await asyncio.create_subprocess_exec(
                self.docker_bin,
                "rm",
                "-f",
                container_name,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await asyncio.wait_for(proc.wait(), timeout=10.0)
        except Exception:  # noqa: BLE001 - best-effort cleanup
            logger.debug("Ignoring docker cleanup error for %s", container_name)


class SandboxService:
    """Tenant-scoped orchestrator for ephemeral Docker sandbox runs."""

    def __init__(
        self,
        session: AsyncSession,
        org_id: str | uuid.UUID,
        runner: SandboxRunner | None = None,
    ) -> None:
        self.session = session
        self.org_id = uuid.UUID(str(org_id))
        self.runner: SandboxRunner = runner or DockerSandboxRunner()

    async def execute_in_sandbox(
        self,
        org_id: str | uuid.UUID | None = None,
        *,
        repo_url: str | None = None,
        ref: str | None = None,
        commands: Sequence[str],
        github_token: str | None = None,
        timeout_seconds: int | None = None,
        actor_user_id: str | uuid.UUID | None = None,
        task_id: str | uuid.UUID | None = None,
        agent_run_id: str | uuid.UUID | None = None,
    ) -> SandboxRun:
        """Clone an optional HTTPS repo and run sequential commands inside a sandbox."""
        if org_id is not None and uuid.UUID(str(org_id)) != self.org_id:
            raise SandboxValidationError("Organization mismatch for sandbox execution")

        if not settings.sandbox_enabled:
            raise SandboxUnavailableError(
                "Sandbox execution is disabled (set SANDBOX_ENABLED=true to enable)"
            )

        clean_commands = validate_commands(commands)
        clean_repo_url = validate_repo_url(repo_url) if repo_url else None
        clean_ref = validate_ref(ref) if (ref and clean_repo_url) else None

        eff_timeout = (
            int(timeout_seconds)
            if timeout_seconds is not None
            else int(settings.sandbox_timeout_seconds)
        )
        eff_timeout = min(max(eff_timeout, 1), 600)

        actor_uuid = uuid.UUID(str(actor_user_id)) if actor_user_id else None
        task_uuid = uuid.UUID(str(task_id)) if task_id else None
        agent_run_uuid = uuid.UUID(str(agent_run_id)) if agent_run_id else None

        container_name = f"sa-sbx-{uuid.uuid4().hex[:16]}"
        secrets_to_mask = [github_token] if github_token else []
        now = datetime.now(UTC)

        run = SandboxRun(
            org_id=self.org_id,
            requested_by=actor_uuid,
            task_id=task_uuid,
            agent_run_id=agent_run_uuid,
            image=settings.sandbox_image,
            repo_url=clean_repo_url,
            ref=clean_ref,
            commands=clean_commands,
            status=SandboxStatus.RUNNING.value,
            container_name=container_name,
            timeout_seconds=eff_timeout,
            started_at=now,
        )
        self.session.add(run)
        await self.session.flush()

        env: dict[str, str] = {}
        if clean_repo_url:
            parsed = urlparse(clean_repo_url)
            env["SANDBOX_REPO_URL"] = clean_repo_url
            env["SANDBOX_REPO_HOST"] = parsed.netloc
            if clean_ref:
                env["SANDBOX_REF"] = clean_ref
            if github_token:
                env["GITHUB_TOKEN"] = github_token

        script = build_sandbox_script(
            clean_commands,
            has_repo=bool(clean_repo_url),
            has_ref=bool(clean_ref),
        )

        # If cloning a remote repository while global sandbox_network is "none",
        # keep the configured network explicit (caller/env controls network mode).
        network = settings.sandbox_network
        max_bytes = max(int(settings.sandbox_max_output_bytes), 256)

        try:
            result = await self.runner.run(
                container_name=container_name,
                image=settings.sandbox_image,
                script=script,
                env=env,
                timeout_seconds=eff_timeout,
                cpu_limit=settings.sandbox_cpu_limit,
                memory_limit=settings.sandbox_memory_limit,
                network=network,
            )
        except SandboxUnavailableError:
            run.status = SandboxStatus.FAILED.value
            run.stderr = "Sandbox runner unavailable"
            run.finished_at = datetime.now(UTC)
            await self.session.flush()
            raise
        except Exception as exc:
            safe_err = mask_tokens(str(exc), secrets_to_mask)
            run.status = SandboxStatus.FAILED.value
            run.stderr, run.truncated = truncate_output(safe_err, max_bytes)
            run.finished_at = datetime.now(UTC)
            await record_audit(
                self.session,
                org_id=self.org_id,
                actor_user_id=actor_uuid,
                actor_type=ActorType.USER.value if actor_uuid else ActorType.AGENT.value,
                action="sandbox.executed",
                resource_type="sandbox_run",
                resource_id=run.id,
                data={"status": run.status, "error": run.stderr[:200]},
            )
            await self.session.flush()
            raise SandboxError(safe_err) from exc
        finally:
            await self.runner.cleanup(container_name)

        safe_stdout = mask_tokens(result.stdout, secrets_to_mask)
        safe_stderr = mask_tokens(result.stderr, secrets_to_mask)
        out_text, out_trunc = truncate_output(safe_stdout, max_bytes)
        err_text, err_trunc = truncate_output(safe_stderr, max_bytes)

        run.stdout = out_text
        run.stderr = err_text
        run.truncated = out_trunc or err_trunc
        run.exit_code = result.exit_code
        run.duration_ms = result.duration_ms
        run.finished_at = datetime.now(UTC)
        if result.timed_out:
            run.status = SandboxStatus.TIMED_OUT.value
        elif result.exit_code == 0:
            run.status = SandboxStatus.SUCCEEDED.value
        else:
            run.status = SandboxStatus.FAILED.value

        await record_audit(
            self.session,
            org_id=self.org_id,
            actor_user_id=actor_uuid,
            actor_type=ActorType.USER.value if actor_uuid else ActorType.AGENT.value,
            action="sandbox.executed",
            resource_type="sandbox_run",
            resource_id=run.id,
            data={
                "status": run.status,
                "exit_code": run.exit_code,
                "command_count": len(clean_commands),
                "has_repo": bool(clean_repo_url),
            },
        )
        await self.session.flush()
        return run

    async def list_runs(
        self,
        *,
        status: str | None = None,
        offset: int = 0,
        limit: int = 50,
    ) -> tuple[list[SandboxRun], int]:
        """List sandbox runs belonging to this organization (newest first)."""
        conditions: list[Any] = [SandboxRun.org_id == self.org_id]
        if status:
            conditions.append(SandboxRun.status == status)

        total_stmt = select(func.count()).select_from(SandboxRun).where(*conditions)
        total = int((await self.session.execute(total_stmt)).scalar_one() or 0)

        stmt = (
            select(SandboxRun)
            .where(*conditions)
            .order_by(SandboxRun.created_at.desc())
            .offset(offset)
            .limit(limit)
        )
        items = list((await self.session.execute(stmt)).scalars())
        return items, total

    async def get_run(self, run_id: str | uuid.UUID) -> SandboxRun:
        """Fetch one sandbox run scoped strictly to this organization."""
        run_uuid = uuid.UUID(str(run_id))
        stmt = select(SandboxRun).where(
            SandboxRun.id == run_uuid,
            SandboxRun.org_id == self.org_id,
        )
        run = (await self.session.execute(stmt)).scalar_one_or_none()
        if run is None:
            raise SandboxRunNotFound(f"Sandbox run {run_id} not found")
        return run

    async def delete_run(
        self,
        run_id: str | uuid.UUID,
        *,
        actor_user_id: str | uuid.UUID | None = None,
    ) -> None:
        """Cancel any active container and delete the sandbox run record."""
        run = await self.get_run(run_id)
        if run.status == SandboxStatus.RUNNING.value and run.container_name:
            await self.runner.cleanup(run.container_name)

        actor_uuid = uuid.UUID(str(actor_user_id)) if actor_user_id else None
        await record_audit(
            self.session,
            org_id=self.org_id,
            actor_user_id=actor_uuid,
            actor_type=ActorType.USER.value if actor_uuid else ActorType.SYSTEM.value,
            action="sandbox.deleted",
            resource_type="sandbox_run",
            resource_id=run.id,
            data={"previous_status": run.status},
        )
        await self.session.delete(run)
        await self.session.flush()


__all__ = [
    "DockerSandboxRunner",
    "SandboxError",
    "SandboxExecutionResult",
    "SandboxRunNotFound",
    "SandboxRunner",
    "SandboxService",
    "SandboxUnavailableError",
    "SandboxValidationError",
    "build_sandbox_script",
    "mask_tokens",
    "truncate_output",
    "validate_commands",
    "validate_ref",
    "validate_repo_url",
]
