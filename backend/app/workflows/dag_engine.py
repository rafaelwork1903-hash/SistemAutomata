"""DAG engine — executes workflow definitions node by node.

Execution model (Kahn-style sequential for the milestone; parallelism is a
drop-in upgrade of ``_ready_nodes``):

* each node receives ``context = {"input": run_input, "nodes": {node_id: output}}``;
* nodes without executable predecessors run first; a failed node marks the
  run failed unless the node type is ``condition`` (soft);
* conditional nodes (``condition``) produce ``{"branch": "true"|"false"}``;
  only matching outgoing edges continue (default edges always continue).
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Any

from app.db.models import RunStatus

logger = logging.getLogger(__name__)

MAX_STEPS = 500


class DAGValidationError(ValueError):
    pass


class NodeExecutionError(RuntimeError):
    def __init__(self, node_id: str, message: str):
        super().__init__(f"node {node_id}: {message}")
        self.node_id = node_id


@dataclass(slots=True)
class StepOutcome:
    node_id: str
    node_type: str
    status: str
    output: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None

    @property
    def duration_ms(self) -> int:
        if self.finished_at is None:
            return 0
        return int((self.finished_at - self.started_at) * 1000)

    def to_dict(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "node_type": self.node_type,
            "status": self.status,
            "output": self.output,
            "error": self.error,
            "duration_ms": self.duration_ms,
        }


NodeHandler = Any  # async (config: dict, context: dict) -> dict


class DAGEngine:
    def __init__(self, executor):
        # executor: NodeExecutorRegistry-like object with .execute(node_type, config, context)
        self.executor = executor

    def _parse(self, definition: dict[str, Any]) -> tuple[dict[str, dict], list[dict]]:
        nodes = {node["id"]: node for node in definition.get("nodes", [])}
        edges = list(definition.get("edges", []))
        if not nodes:
            raise DAGValidationError("Workflow has no nodes")
        for edge in edges:
            if edge.get("source") not in nodes or edge.get("target") not in nodes:
                raise DAGValidationError(f"Edge references unknown node: {edge}")
        return nodes, edges

    def _topology(self, nodes: dict[str, dict], edges: list[dict]) -> list[str]:
        """Kahn topological order over ALL edges (branch edges included, so a
        condition always precedes its branch-only successors)."""
        indegree = {node_id: 0 for node_id in nodes}
        adjacency: dict[str, list[str]] = {node_id: [] for node_id in nodes}
        for edge in edges:
            adjacency[edge["source"]].append(edge["target"])
            indegree[edge["target"]] += 1
        queue = sorted(node_id for node_id, degree in indegree.items() if degree == 0)
        order: list[str] = []
        while queue:
            node_id = queue.pop(0)
            order.append(node_id)
            for nxt in adjacency[node_id]:
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    queue.append(nxt)
        if len(order) != len(nodes):
            raise DAGValidationError("Workflow definition contains a cycle")
        return order

    def _outgoing(self, edges: list[dict], node_id: str) -> list[dict]:
        return [edge for edge in edges if edge.get("source") == node_id]

    async def execute(
        self,
        definition: dict[str, Any],
        run_input: dict[str, Any],
        *,
        on_step=None,  # async callback(StepOutcome) for persistence
    ) -> dict[str, Any]:
        nodes, edges = self._parse(definition)
        order = self._topology(nodes, edges)

        context: dict[str, Any] = {"input": dict(run_input or {}), "nodes": {}}
        outcomes: list[StepOutcome] = []
        failed = False

        # Live incoming paths per node: a node runs while at least one path
        # that reaches it is still alive. Failure/branch pruning kills paths
        # and transitively blocks downstream nodes via BFS. All edges count
        # (branch edges included) so branch-only successors are governed too.
        incoming: dict[str, int] = {node_id: 0 for node_id in nodes}
        for edge in edges:
            incoming[edge["target"]] += 1

        def prune(source: str, branch: str | None = None) -> None:
            """Kill outgoing paths from ``source``.

            ``branch=None`` (node failure) prunes every outgoing edge;
            a branch value prunes only edges labeled with a different,
            non-default branch (conditions keep their default edges).
            """
            queue: list[str] = []
            for edge in self._outgoing(edges, source):
                if branch is not None:
                    edge_branch = edge.get("branch")
                    if edge_branch in (None, "", "default") or edge_branch == branch:
                        continue
                incoming[edge["target"]] -= 1
                if incoming[edge["target"]] == 0 and edge["target"] not in outcomes_by_id:
                    queue.append(edge["target"])
            for victim in queue:
                if victim not in outcomes_by_id:
                    outcomes_by_id[victim] = StepOutcome(
                        node_id=victim,
                        node_type=str(nodes[victim].get("type", "unknown")),
                        status=RunStatus.CANCELLED.value,
                        error="pruned_by_upstream",
                    )
                    prune(victim)

        node_is_condition = {
            node_id: nodes[node_id].get("type") == "condition" for node_id in nodes
        }
        outcomes_by_id: dict[str, StepOutcome] = {}

        for node_id in order[:MAX_STEPS]:
            if node_id in outcomes_by_id:
                if outcomes_by_id[node_id].status == RunStatus.CANCELLED.value:
                    outcomes.append(outcomes_by_id[node_id])
                continue
            node = nodes[node_id]
            outcome = StepOutcome(
                node_id=node_id,
                node_type=str(node.get("type", "unknown")),
                status=RunStatus.RUNNING.value,
            )
            if on_step is not None:
                await on_step(outcome)
            try:
                output = await asyncio.wait_for(
                    self.executor.execute(node.get("type", "unknown"), dict(node.get("config", {})), context),
                    timeout=self.executor.timeout_for(node.get("config", {})),
                )
                outcome.output = output or {}
                outcome.status = RunStatus.SUCCEEDED.value
                context["nodes"][node_id] = output or {}
                if node_is_condition[node_id]:
                    prune(node_id, branch=str(outcome.output.get("branch", "true")).lower())
            except Exception as exc:  # noqa: BLE001 - node failures must not kill the loop
                outcome.status = RunStatus.FAILED.value
                outcome.error = str(exc)[:500]
                failed = True
                prune(node_id)
                logger.warning("Node %s failed: %s", node_id, exc)
            outcome.finished_at = time.time()
            outcomes.append(outcome)
            outcomes_by_id[node_id] = outcome
            if on_step is not None:
                await on_step(outcome)

        status = RunStatus.FAILED.value if failed else RunStatus.SUCCEEDED.value
        return {
            "status": status,
            "steps": [outcome.to_dict() for outcome in outcomes],
            "context": {"input": context["input"]},
        }


__all__ = [
    "MAX_STEPS",
    "DAGEngine",
    "DAGValidationError",
    "NodeExecutionError",
    "StepOutcome",
]
