"""Workflow schemas — visual DAG definition + runs."""

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.models import RUN_STATUSES, TRIGGER_TYPES, Workflow, WorkflowRun, WorkflowRunStep


class NodePosition(BaseModel):
    x: float = 0
    y: float = 0


class WorkflowNode(BaseModel):
    id: str = Field(min_length=1, max_length=120)
    type: str = Field(min_length=1, max_length=60)
    label: str = Field(default="", max_length=200)
    config: dict = Field(default_factory=dict)
    position: NodePosition = Field(default_factory=NodePosition)


class WorkflowEdge(BaseModel):
    source: str
    target: str
    branch: str | None = Field(default=None, max_length=60)  # e.g. "true"/"false"


class WorkflowDefinition(BaseModel):
    """React-Flow compatible definition with structural DAG validation."""

    nodes: list[WorkflowNode] = Field(min_length=1)
    edges: list[WorkflowEdge] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_structure(self) -> "WorkflowDefinition":
        node_ids = [node.id for node in self.nodes]
        if len(set(node_ids)) != len(node_ids):
            raise ValueError("Duplicated node ids in workflow definition")
        known = set(node_ids)
        for edge in self.edges:
            if edge.source not in known:
                raise ValueError(f"Edge source {edge.source!r} is not a node")
            if edge.target not in known:
                raise ValueError(f"Edge target {edge.target!r} is not a node")
            if edge.source == edge.target:
                raise ValueError(f"Self-loop edge on node {edge.source!r}")
        # Cycle detection (DFS, iterative)
        adjacency: dict[str, list[str]] = {node_id: [] for node_id in node_ids}
        for edge in self.edges:
            adjacency[edge.source].append(edge.target)
        state: dict[str, int] = {}  # 0=unvisited,1=in-stack,2=done
        for root in node_ids:
            if state.get(root, 0) != 0:
                continue
            stack: list[tuple[str, int]] = [(root, 0)]
            while stack:
                node, idx = stack[-1]
                if idx == 0:
                    if state.get(node, 0) == 1:
                        raise ValueError(f"Cycle detected at node {node!r}")
                    state[node] = 1
                if idx < len(adjacency[node]):
                    stack[-1] = (node, idx + 1)
                    nxt = adjacency[node][idx]
                    if state.get(nxt, 0) == 1:
                        raise ValueError(f"Cycle detected at node {nxt!r}")
                    if state.get(nxt, 0) == 0:
                        stack.append((nxt, 0))
                else:
                    state[node] = 2
                    stack.pop()
        return self

    @property
    def node_types(self) -> list[str]:
        return [node.type for node in self.nodes]


class WorkflowCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    definition: WorkflowDefinition
    trigger_type: str = "manual"


class WorkflowUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    definition: WorkflowDefinition | None = None
    trigger_type: str | None = None
    is_active: bool | None = None


class WorkflowRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    org_id: uuid.UUID
    name: str
    description: str | None
    definition: dict
    trigger_type: str
    is_active: bool
    version: int
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_workflow(cls, workflow: Workflow) -> "WorkflowRead":
        return cls.model_validate(workflow)


class WorkflowRunCreate(BaseModel):
    input: dict = Field(default_factory=dict)


class WorkflowRunStepRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    seq: int
    node_id: str
    node_type: str
    status: str
    input: dict
    output: dict
    error: str | None
    attempt: int
    started_at: datetime | None
    finished_at: datetime | None

    @classmethod
    def from_step(cls, step: WorkflowRunStep) -> "WorkflowRunStepRead":
        return cls.model_validate(step)


class WorkflowRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    workflow_id: uuid.UUID
    status: str
    input: dict
    output: dict
    error: str | None
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    steps: list[WorkflowRunStepRead] = Field(default_factory=list)

    @classmethod
    def from_run(
        cls, run: WorkflowRun, steps: list[WorkflowRunStep] | None = None
    ) -> "WorkflowRunRead":
        """Serialize a run; ``steps`` must be preloaded by the caller."""
        data = {column.name: getattr(run, column.name) for column in WorkflowRun.__table__.columns}
        data["steps"] = [WorkflowRunStepRead.model_validate(step) for step in (steps or [])]
        return cls.model_validate(data)


class WorkflowRunList(BaseModel):
    items: list[WorkflowRunRead]
    total: int


__all__ = [
    "RUN_STATUSES",
    "TRIGGER_TYPES",
    "NodePosition",
    "WorkflowCreate",
    "WorkflowDefinition",
    "WorkflowEdge",
    "WorkflowNode",
    "WorkflowRead",
    "WorkflowRunCreate",
    "WorkflowRunList",
    "WorkflowRunRead",
    "WorkflowRunStepRead",
    "WorkflowUpdate",
]
