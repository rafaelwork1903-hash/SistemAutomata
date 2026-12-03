"""Unit tests for the DAG engine (ordering, branching, failure propagation)."""

import asyncio

import pytest

from app.workflows.dag_engine import DAGEngine, DAGValidationError, StepOutcome


class FakeExecutor:
    def __init__(self, fail_tags: set[str] | None = None):
        self.fail_tags = fail_tags or set()

    def timeout_for(self, config: dict) -> float:
        return 5

    async def execute(self, node_type: str, config: dict, context: dict) -> dict:
        if config.get("tag") in self.fail_tags:
            raise RuntimeError("boom")
        if node_type == "condition":
            return {"branch": "true" if config.get("left") == config.get("right") else "false"}
        return {"echo": config.get("tag", node_type)}


async def run(nodes: list[dict], edges: list[dict], fail: set[str] | None = None) -> dict:
    return await DAGEngine(FakeExecutor(fail)).execute({"nodes": nodes, "edges": edges}, {})


def ran(result: dict) -> list[str]:
    return [step["node_id"] for step in result["steps"] if step["status"] == "succeeded"]


def cancelled(result: dict) -> list[str]:
    return [step["node_id"] for step in result["steps"] if step["status"] == "cancelled"]


def test_linear_order() -> None:
    nodes = [{"id": n, "type": "noop", "config": {"tag": n}} for n in "abc"]
    edges = [{"source": "a", "target": "b"}, {"source": "b", "target": "c"}]
    result = asyncio.run(run(nodes, edges))
    assert result["status"] == "succeeded"
    assert ran(result) == ["a", "b", "c"]


def test_condition_branch_prunes_other_side() -> None:
    nodes = [
        {"id": "c", "type": "condition", "config": {"left": "critical", "right": "critical"}},
        {"id": "yes", "type": "noop", "config": {"tag": "yes"}},
        {"id": "no", "type": "noop", "config": {"tag": "no"}},
    ]
    edges = [
        {"source": "c", "target": "yes", "branch": "true"},
        {"source": "c", "target": "no", "branch": "false"},
    ]
    result = asyncio.run(run(nodes, edges))
    assert ran(result) == ["c", "yes"]
    assert cancelled(result) == ["no"]


def test_failure_prunes_transitive_successors() -> None:
    nodes = [{"id": n, "type": "noop", "config": {"tag": n}} for n in "abc"]
    edges = [{"source": "a", "target": "b"}, {"source": "b", "target": "c"}]
    result = asyncio.run(run(nodes, edges, fail={"a"}))
    assert result["status"] == "failed"
    assert ran(result) == []
    assert cancelled(result) == ["b", "c"]


def test_diamond_survives_single_branch_failure() -> None:
    nodes = [{"id": n, "type": "noop", "config": {"tag": n}} for n in "abcd"]
    edges = [
        {"source": "a", "target": "b"},
        {"source": "a", "target": "c"},
        {"source": "b", "target": "d"},
        {"source": "c", "target": "d"},
    ]
    result = asyncio.run(run(nodes, edges, fail={"b"}))
    assert ran(result) == ["a", "c", "d"]
    assert result["status"] == "failed"  # b failed but d still ran via c


def test_context_passing_between_nodes() -> None:
    class ProducerConsumer(FakeExecutor):
        async def execute(self, node_type: str, config: dict, context: dict) -> dict:
            if node_type == "producer":
                return {"echo": "A"}
            return {"got": context["nodes"]["p"]["echo"]}

    result = asyncio.run(
        DAGEngine(ProducerConsumer()).execute(
            {
                "nodes": [{"id": "p", "type": "producer"}, {"id": "c", "type": "consumer"}],
                "edges": [{"source": "p", "target": "c"}],
            },
            {},
        )
    )
    assert result["steps"][1]["output"]["got"] == "A"


def test_cycle_rejected() -> None:
    with pytest.raises(DAGValidationError):
        asyncio.run(
            run(
                [{"id": "a", "type": "noop"}, {"id": "b", "type": "noop"}],
                [{"source": "a", "target": "b"}, {"source": "b", "target": "a"}],
            )
        )


def test_dangling_edge_rejected() -> None:
    with pytest.raises(DAGValidationError):
        asyncio.run(
            run(
                [{"id": "a", "type": "noop"}],
                [{"source": "a", "target": "ghost"}],
            )
        )


def test_step_outcome_duration() -> None:
    outcome = StepOutcome(node_id="x", node_type="noop", status="succeeded")
    outcome.started_at = 1000.0
    outcome.finished_at = 1000.05
    assert 49 <= outcome.duration_ms <= 51
