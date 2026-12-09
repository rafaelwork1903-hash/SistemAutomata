"""Agent runtime — executes Linear-controlled AI agent tasks.

Safety model
------------
1. **Linear gate**: an agent may only work on a task whose
   ``assignee_type == "agent"`` AND ``agent_label_authorized`` is true —
   i.e. a human explicitly authorized automation on that issue in Linear.
2. **Tool surface**: agents can only call tools declared in
   ``tool_registry``; arguments are validated against the tool schema.
3. **Human-in-the-Loop**: tools flagged ``requires_approval`` pause the run
   (status ``waiting_approval`` + Approval row). ``resume_run`` continues
   the same plan after a human decision.
"""

import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.llm_router import LLMError, LLMResponse, LLMRouter
from app.ai.profiles import LLMProfile, resolve_profile
from app.ai.tool_registry import ToolSpec, get_tool
from app.api.v1.events import publish_event
from app.db.models import (
    AgentRun,
    AgentRunStatus,
    AgentRunStep,
    Approval,
    ApprovalStatus,
    StepKind,
    Task,
    TaskStatus,
)

logger = logging.getLogger(__name__)

ToolExecutor = Callable[[ToolSpec, dict[str, Any]], Awaitable[dict[str, Any]]]
RunNotifier = Callable[[str, dict[str, Any]], Awaitable[None]]

PLANNER_SYSTEM_PROMPT = """You are a meticulous operations agent. Given a goal and the list of
available tools, produce a MINIMAL step-by-step plan as JSON:
{"steps": [{"tool": "<tool_name>", "args": {...}, "reason": "<short>"}]}
Rules: only use listed tools; never invent tool names; keep steps as few as possible;
if no tool is needed, return {"steps": []} and answer directly."""

FINALIZER_SYSTEM_PROMPT = """You are an operations agent writing a concise final report of the
executed work for a human reviewer. Summarize what was done, key results, and anything pending."""


class AgentAuthorizationError(PermissionError):
    """The task is not authorized for agent execution (Linear gate)."""


class AgentRunNotFound(LookupError):
    pass


@dataclass(slots=True)
class RuntimeDeps:
    llm: LLMRouter = field(default_factory=LLMRouter)
    tool_executor: ToolExecutor | None = None
    profile: LLMProfile | None = None
    # Extra dynamic tools (e.g. per-org MCP tools discovered at runtime).
    extra_tools: dict[str, ToolSpec] = field(default_factory=dict)
    # Initiating user id (used for HITL & completion notifications).
    requested_by: str | None = None
    # Emits lifecycle events ("approval_requested", "run_finished") for the
    # notification router; the runtime itself never touches Notification rows.
    notifier: RunNotifier | None = None

    async def emit(self, event: str, payload: dict[str, Any]) -> None:
        if self.notifier is None:
            return
        try:
            await self.notifier(event, payload)
        except Exception:
            logger.warning("Agent notifier failed for event %s", event, exc_info=True)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class AgentRuntime:
    def __init__(self, session: AsyncSession, deps: RuntimeDeps | None = None):
        self.session = session
        self.deps = deps or RuntimeDeps()

    def _resolve_tool(self, name: str) -> ToolSpec:
        if name in self.deps.extra_tools:
            return self.deps.extra_tools[name]
        return get_tool(name)

    async def _target_user_id(self, run: AgentRun) -> str | None:
        if self.deps.requested_by:
            return str(self.deps.requested_by)
        plan_user = (run.plan or {}).get("requested_by") if isinstance(run.plan, dict) else None
        if plan_user:
            return str(plan_user)
        if run.task_id is not None:
            task = await self.session.get(Task, run.task_id)
            if task is not None and task.created_by is not None:
                return str(task.created_by)
        return None

    # ------------------------------------------------------------------ start

    async def start_run(
        self,
        *,
        org_id: str,
        task_id: str,
        requested_by: str | None = None,
        profile_name: str | None = None,
        goal_override: str | None = None,
    ) -> AgentRun:
        """Validate the Linear gate and create a queued run."""
        task = await self.session.get(Task, uuid.UUID(task_id))
        if task is None or str(task.org_id) != str(org_id):
            raise AgentRunNotFound(f"Task {task_id} not found in organization")
        if task.assignee_type != "agent" or not task.agent_label_authorized:
            raise AgentAuthorizationError(
                "Task is not authorized for agent execution: assignee_type must be 'agent' "
                "and the authorizing Linear label must be present"
            )

        profile = self.deps.profile or resolve_profile(profile_name)
        goal = goal_override or task.description or f"Complete task: {task.title}"
        initial_plan: dict[str, Any] = {}
        initiator = requested_by or self.deps.requested_by or (str(task.created_by) if task.created_by else None)
        if initiator:
            initial_plan["requested_by"] = str(initiator)

        run = AgentRun(
            org_id=task.org_id,
            task_id=task.id,
            status=AgentRunStatus.QUEUED.value,
            provider=profile.provider,
            model=profile.model,
            system_prompt=PLANNER_SYSTEM_PROMPT,
            goal=goal,
            plan=initial_plan,
            linear_issue_id=task.linear_issue_id,
            started_at=_utcnow(),
        )
        self.session.add(run)
        await self.session.flush()
        return run

    # ---------------------------------------------------------------- execute

    async def execute_run(self, run_id: str) -> AgentRun:
        """Plan and execute the run; pauses on approval-required tools."""
        run = await self.session.get(AgentRun, uuid.UUID(run_id))
        if run is None:
            raise AgentRunNotFound(f"AgentRun {run_id} not found")

        await publish_event(
            run.org_id,
            "agent.started",
            {"agent_run_id": str(run.id), "task_id": str(run.task_id) if run.task_id else None},
        )
        run.status = AgentRunStatus.PLANNING.value
        plan = await self._plan(run)
        run.plan = plan
        run.status = AgentRunStatus.EXECUTING.value
        await self._record_step(
            run,
            kind=StepKind.THOUGHT.value,
            name="planning",
            output={"plan": plan},
        )

        results, paused = await self._execute_steps(run)
        if paused:
            return run

        await self._finalize(run, results)
        return run

    async def resume_run(
        self,
        run_id: str,
        *,
        approved: bool,
        decision_note: str | None = None,
    ) -> AgentRun:
        """Continue a paused run after the HITL decision."""
        run = await self.session.get(AgentRun, uuid.UUID(run_id))
        if run is None:
            raise AgentRunNotFound(f"AgentRun {run_id} not found")
        pending = (run.plan or {}).get("pending_action")
        if not pending or run.status != AgentRunStatus.WAITING_APPROVAL.value:
            raise LLMError("Run is not waiting for approval")

        if approved and run.task_id is not None:
            task = await self.session.get(Task, run.task_id)
            if (
                task is None
                or task.assignee_type != "agent"
                or not task.agent_label_authorized
            ):
                raise AgentAuthorizationError(
                    "Task authorization was revoked while waiting for approval"
                )

        tool_name = pending["tool"]
        spec = self._resolve_tool(tool_name)
        await publish_event(
            run.org_id,
            "agent.resumed",
            {"agent_run_id": str(run.id), "approved": approved, "tool": tool_name},
        )
        if approved:
            observation = await self._invoke_tool(run, spec, pending.get("args", {}))
        else:
            observation = {
                "ok": False,
                "error": "rejected_by_reviewer",
                "note": decision_note or "",
            }
            await self._record_step(
                run,
                kind=StepKind.OBSERVATION.value,
                name=f"{tool_name}:rejected",
                output=observation,
            )

        plan = dict(run.plan or {})
        plan.pop("pending_action", None)
        plan.setdefault("decisions", []).append(
            {"tool": tool_name, "approved": approved, "note": decision_note or ""}
        )
        # Continue AFTER the decision point: re-running prior steps would
        # re-trigger the same approval loop.
        resume_index = int(pending.get("index", 0))
        plan["steps"] = list(plan.get("steps") or [])[resume_index + 1 :]
        run.plan = plan
        run.status = AgentRunStatus.EXECUTING.value

        results = list(pending.get("prior_results", []))
        if approved:
            results.append({"tool": tool_name, "result": observation})
        remaining_results, paused = await self._execute_steps(run, results=results)
        if paused:
            return run
        await self._finalize(run, remaining_results)
        return run

    # ------------------------------------------------------------ internals

    async def _plan(self, run: AgentRun) -> dict[str, Any]:
        profile = resolve_profile(provider=run.provider, model=run.model) if run.model else resolve_profile()
        tools = get_available_tools()
        for spec in self.deps.extra_tools.values():
            tools.append(
                {
                    "name": spec.name,
                    "description": spec.description,
                    "parameters": spec.parameters,
                    "requires_approval": spec.requires_approval,
                    "risk_level": spec.risk_level.value,
                }
            )
        existing_requested_by = (run.plan or {}).get("requested_by") if isinstance(run.plan, dict) else None
        base_plan: dict[str, Any] = {}
        if existing_requested_by:
            base_plan["requested_by"] = existing_requested_by
        try:
            response: LLMResponse = await self.deps.llm.complete(
                profile,
                system=PLANNER_SYSTEM_PROMPT,
                messages=[
                    {"role": "user", "content": f"Goal: {run.goal}\n\nAvailable tools:\n{json.dumps(tools, indent=2)}"}
                ],
                json_mode=True,
            )
        except LLMError:
            logger.warning("Planner LLM unavailable for run %s; executing with empty plan", run.id)
            return {**base_plan, "steps": [], "planner_error": "llm_unavailable"}
        usage = dict(run.token_usage or {})
        usage["input_tokens"] = usage.get("input_tokens", 0) + response.usage.get("input_tokens", 0)
        usage["output_tokens"] = usage.get("output_tokens", 0) + response.usage.get("output_tokens", 0)
        run.token_usage = usage
        parsed = response.try_parse_json() or {}
        steps = parsed.get("steps") if isinstance(parsed, dict) else None
        if not isinstance(steps, list):
            steps = []
        return {**base_plan, "steps": steps, "profile": profile.name}

    async def _execute_steps(
        self,
        run: AgentRun,
        *,
        results: list[dict[str, Any]] | None = None,
    ) -> tuple[list[dict[str, Any]], bool]:
        """Execute plan steps; returns (results, paused_for_approval)."""
        accumulated = list(results or [])
        plan = dict(run.plan or {})
        steps: list[dict[str, Any]] = plan.get("steps", []) or []
        for index, step in enumerate(steps):
            tool_name = str(step.get("tool", ""))
            try:
                spec = self._resolve_tool(tool_name)
            except KeyError:
                accumulated.append({"tool": tool_name, "error": "unknown_tool"})
                await self._record_step(
                    run, kind=StepKind.OBSERVATION.value, name=tool_name or "?",
                    output={"error": "unknown_tool"}, status=AgentRunStatus.FAILED.value,
                )
                continue

            args = dict(step.get("args") or {})
            validation_errors = spec.validate_args(args)
            if validation_errors:
                accumulated.append({"tool": tool_name, "error": "invalid_args", "detail": validation_errors})
                await self._record_step(
                    run, kind=StepKind.OBSERVATION.value, name=tool_name,
                    output={"error": "invalid_args", "detail": validation_errors},
                    status=AgentRunStatus.FAILED.value,
                )
                continue

            if spec.requires_approval:
                await self._pause_for_approval(run, spec, args, index, accumulated)
                return accumulated, True

            observation = await self._invoke_tool(run, spec, args)
            accumulated.append({"tool": tool_name, "result": observation})

        return accumulated, False

    async def _invoke_tool(self, run: AgentRun, spec: ToolSpec, args: dict[str, Any]) -> dict[str, Any]:
        """Execute a tool call and persist action+observation steps."""
        await self._record_step(
            run, kind=StepKind.ACTION.value, name=spec.name, input=args,
        )
        try:
            if self.deps.tool_executor is None:
                raise RuntimeError("No tool executor configured")
            output = await self.deps.tool_executor(spec, args)
        except Exception as exc:  # noqa: BLE001 - tool failures must not kill the run
            logger.warning("Tool %s failed on run %s: %s", spec.name, run.id, exc)
            output = {"ok": False, "error": str(exc)}
        await self._record_step(
            run,
            kind=StepKind.OBSERVATION.value,
            name=spec.name,
            output=output,
            status=AgentRunStatus.SUCCEEDED.value if output.get("ok") else AgentRunStatus.FAILED.value,
        )
        return output

    async def _pause_for_approval(
        self,
        run: AgentRun,
        spec: ToolSpec,
        args: dict[str, Any],
        index: int,
        accumulated: list[dict[str, Any]],
    ) -> None:
        """Persist the pending action, an Approval row and a notification."""
        plan = dict(run.plan or {})
        plan["pending_action"] = {
            "index": index,
            "tool": spec.name,
            "args": args,
            "prior_results": accumulated,
        }
        run.plan = plan
        run.status = AgentRunStatus.WAITING_APPROVAL.value

        approval = Approval(
            org_id=run.org_id,
            task_id=run.task_id,
            agent_run_id=run.id,
            title=f"Agent solicita aprobación: {spec.name}",
            description=spec.description,
            payload={"tool": spec.name, "args": args, "risk_level": spec.risk_level.value},
            status=ApprovalStatus.PENDING.value,
            requested_at=_utcnow(),
        )
        self.session.add(approval)
        await self.session.flush()
        target_user_id = await self._target_user_id(run)
        await self.deps.emit(
            "approval_requested",
            {
                "org_id": str(run.org_id),
                "user_id": target_user_id,
                "approval_id": str(approval.id),
                "agent_run_id": str(run.id),
                "task_id": str(run.task_id) if run.task_id else None,
                "approval_title": approval.title,
                "tool": spec.name,
                "risk_level": spec.risk_level.value,
            },
        )
        await publish_event(
            run.org_id,
            "agent.waiting_approval",
            {"agent_run_id": str(run.id), "approval_id": str(approval.id), "tool": spec.name},
        )
        await publish_event(
            run.org_id,
            "approval.created",
            {"approval_id": str(approval.id), "agent_run_id": str(run.id), "tool": spec.name},
        )
        await self._record_step(
            run, kind=StepKind.THOUGHT.value, name="hitl_pause",
            output={"tool": spec.name, "reason": "requires_approval", "approval_id": str(approval.id)},
        )

    async def _finalize(self, run: AgentRun, results: list[dict[str, Any]]) -> None:
        profile = resolve_profile(provider=run.provider, model=run.model) if run.model else resolve_profile()
        summary = ""
        try:
            response = await self.deps.llm.complete(
                profile,
                system=FINALIZER_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": f"Goal: {run.goal}\n\nResults: {json.dumps(results, default=str)}"}],
            )
            summary = response.text
            usage = dict(run.token_usage or {})
            usage["input_tokens"] = usage.get("input_tokens", 0) + response.usage.get("input_tokens", 0)
            usage["output_tokens"] = usage.get("output_tokens", 0) + response.usage.get("output_tokens", 0)
            run.token_usage = usage
        except LLMError:
            summary = "Ejecución finalizada. (Resumen no disponible: LLM no accesible)"

        run.output = {"summary": summary, "results": results}
        run.status = AgentRunStatus.SUCCEEDED.value
        run.finished_at = _utcnow()

        if run.task_id is not None:
            await self.session.execute(
                update(Task)
                .where(Task.id == run.task_id)
                .values(status=TaskStatus.REVIEW.value)
            )
        target_user_id = await self._target_user_id(run)
        await self.deps.emit(
            "run_finished",
            {
                "org_id": str(run.org_id),
                "user_id": target_user_id,
                "agent_run_id": str(run.id),
                "task_id": str(run.task_id) if run.task_id else None,
                "status": run.status,
                "summary": summary[:300],
            },
        )
        await publish_event(
            run.org_id,
            "agent.finished",
            {
                "agent_run_id": str(run.id),
                "task_id": str(run.task_id) if run.task_id else None,
                "status": run.status,
            },
        )
        await self._record_step(
            run, kind=StepKind.OUTPUT.value, name="final_report", output={"summary": summary}
        )

    async def _record_step(
        self,
        run: AgentRun,
        *,
        kind: str,
        name: str,
        input: dict[str, Any] | None = None,
        output: dict[str, Any] | None = None,
        status: str = AgentRunStatus.SUCCEEDED.value,
    ) -> AgentRunStep:
        step = AgentRunStep(
            org_id=run.org_id,
            run_id=run.id,
            seq=await self._next_seq(run.id),
            kind=kind,
            name=name,
            input=input or {},
            output=output or {},
            status=status,
        )
        self.session.add(step)
        await self.session.flush()
        await publish_event(
            run.org_id,
            "agent.step",
            {
                "agent_run_id": str(run.id),
                "seq": step.seq,
                "kind": step.kind,
                "name": step.name,
                "status": step.status,
            },
        )
        return step

    async def _next_seq(self, run_id: uuid.UUID) -> int:
        result = await self.session.execute(
            select(AgentRunStep.seq).where(AgentRunStep.run_id == run_id).order_by(AgentRunStep.seq.desc()).limit(1)
        )
        current = result.scalar_one_or_none()
        return (current or 0) + 1


def get_available_tools() -> list[dict[str, Any]]:
    from app.ai.tool_registry import list_tools

    return list_tools()


__all__ = [
    "AgentAuthorizationError",
    "AgentRunNotFound",
    "AgentRuntime",
    "RuntimeDeps",
    "ToolExecutor",
    "get_available_tools",
]
