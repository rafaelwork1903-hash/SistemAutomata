"""Unit tests for workflow definition validation and templates."""

import pytest

from app.schemas import WorkflowDefinition, WorkflowEdge, WorkflowNode
from app.workflows.templates import TEMPLATES, get_template, list_templates


def _wf(edges: list[WorkflowEdge], node_ids: tuple[str, ...] = ("a", "b")) -> dict:
    return WorkflowDefinition(
        nodes=[WorkflowNode(id=node_id, type="http") for node_id in node_ids],
        edges=edges,
    )


class TestWorkflowDefinition:
    def test_valid_dag(self) -> None:
        wf = _wf([WorkflowEdge(source="a", target="b")])
        assert wf.node_types == ["http", "http"]

    def test_cycle_rejected(self) -> None:
        with pytest.raises(ValueError, match="Cycle"):
            _wf([WorkflowEdge(source="a", target="b"), WorkflowEdge(source="b", target="a")])

    def test_dangling_edge_rejected(self) -> None:
        with pytest.raises(ValueError, match="not a node"):
            _wf([WorkflowEdge(source="a", target="zzz")])

    def test_self_loop_rejected(self) -> None:
        with pytest.raises(ValueError, match="Self-loop"):
            _wf([WorkflowEdge(source="a", target="a")])

    def test_duplicate_node_ids_rejected(self) -> None:
        with pytest.raises(ValueError, match="Duplicated"):
            _wf([], node_ids=("a", "a"))


class TestTemplates:
    def test_four_templates_available(self) -> None:
        keys = {tpl["key"] for tpl in list_templates()}
        assert keys == set(TEMPLATES)
        assert {"incident_to_linear", "daily_standup_notify", "webhook_to_slack", "pr_review_agent"} <= keys

    def test_every_template_is_a_valid_dag(self) -> None:
        for template in TEMPLATES.values():
            WorkflowDefinition.model_validate(template["definition"])

    def test_get_template_unknown(self) -> None:
        assert get_template("nope") is None
