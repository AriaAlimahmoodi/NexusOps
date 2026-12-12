"""V1 typed planning and bounded read execution, without language heuristics.

Only consumes the validated semantic handoff. No production routing, writes,
model calls, or fallback to the legacy free-text query planner.
"""
from __future__ import annotations

from dataclasses import dataclass
from uuid import uuid4

from tools.analytical_access import AnalyticalAccess, ReadBudget, ReadRequest, ReadResult, validate_read_request
from tools.conversation_semantics import PROTECTED_IDENTITY_FIELDS, SemanticRequest, ValidatedGoal
from tools.analytics_engine.models import FilterGroup
from tools.dataset_registry import get_operational_contract, resolve_scope


@dataclass(frozen=True)
class PlanStep:
    goal_position: int
    request: ReadRequest
    output_format: str | None = None


@dataclass(frozen=True)
class SemanticPlan:
    request_id: str
    conversation_id: str
    status: str
    steps: tuple[PlanStep, ...] = ()
    issues: tuple[str, ...] = ()
    version: str = "1.0"


@dataclass(frozen=True)
class StepOutcome:
    goal_position: int
    read: ReadResult
    output_format: str | None = None


@dataclass(frozen=True)
class ExecutionOutcome:
    request_id: str
    conversation_id: str
    trace_id: str
    status: str
    steps: tuple[StepOutcome, ...] = ()
    issues: tuple[str, ...] = ()
    complete: bool = False
    requests: int = 0
    version: str = "1.0"


def _filter_fields(nodes):
    for node in nodes:
        if isinstance(node, FilterGroup):
            yield from _filter_fields(node.conditions)
        else:
            yield node.field


def _validate_goal(goal: ValidatedGoal) -> ReadRequest:
    if not isinstance(goal, ValidatedGoal) or not goal.planner_ready or goal.status != "ready":
        raise ValueError("goal_not_ready")
    request = goal.read
    if not isinstance(request, ReadRequest):
        raise ValueError("missing_read")
    if (goal.operation != request.operation or goal.dataset != request.dataset
            or goal.scope != request.scope):
        raise ValueError("inconsistent_goal_read")
    if goal.metrics or goal.relationship or goal.ranking or request.metrics:
        raise ValueError("deferred_operation")
    if goal.output_format not in (None, "table", "list", "summary"):
        raise ValueError("invalid_output_format")
    # No low-level or discovery operation can be smuggled into a conversational
    # read. The phase 4A handoff currently authorizes these three plan types.
    if request.operation not in {"count", "select", "group"}:
        raise ValueError("unsupported_goal_operation")
    validate_read_request(request)
    referenced_fields = set(request.fields) | set(request.keys)
    referenced_fields.update(item.field for item in request.sort)
    referenced_fields.update(_filter_fields(request.filters))
    if referenced_fields & PROTECTED_IDENTITY_FIELDS:
        raise ValueError("protected_identity")
    if goal.scope == "operational":
        classification = get_operational_contract(request.dataset)["classification"]
    else:
        resolve_scope(request.scope, dataset_id=request.dataset, classification=request.classification)
        classification = request.classification
    if goal.classification != classification:
        raise ValueError("inconsistent_classification")
    return request


def compile_semantic_plan(semantic: SemanticRequest) -> SemanticPlan:
    """Build a complete plan before executing any read; never guess missing goals."""
    if not isinstance(semantic, SemanticRequest):
        raise TypeError("Expected a validated SemanticRequest.")
    base = dict(request_id=semantic.request_id, conversation_id=semantic.conversation_id)
    if semantic.version != "1.0":
        return SemanticPlan(**base, status="invalid", issues=("unsupported_semantic_version",))
    if semantic.status != "ready":
        return SemanticPlan(**base, status=semantic.status, issues=("semantic_not_ready",))
    if not semantic.resolved_goals or len(semantic.resolved_goals) > 4:
        return SemanticPlan(**base, status="invalid", issues=("invalid_goal_count",))
    try:
        if {g.intent for g in semantic.resolved_goals} != set(semantic.analytical_goals):
            raise ValueError("inconsistent_intents")
        steps = tuple(PlanStep(i, _validate_goal(goal), goal.output_format)
                      for i, goal in enumerate(semantic.resolved_goals))
    except (ValueError, TypeError, KeyError, AttributeError):
        return SemanticPlan(**base, status="invalid", issues=("invalid_goal_contract",))
    return SemanticPlan(**base, status="ready", steps=steps)


class SemanticExecution:
    """A request-scoped controller; each plan shares a single Phase 3 read budget."""

    def __init__(self, access: AnalyticalAccess):
        self.access = access

    def execute(self, semantic: SemanticRequest) -> ExecutionOutcome:
        plan = compile_semantic_plan(semantic)
        trace_id = uuid4().hex
        base = dict(request_id=plan.request_id, conversation_id=plan.conversation_id,
                    trace_id=trace_id)
        if plan.status != "ready":
            return ExecutionOutcome(**base, status=plan.status, issues=plan.issues)
        budget = ReadBudget()
        outcomes = []
        for step in plan.steps:
            # Each child retains its own trace; the parent trace ties them to one turn.
            result = self.access.execute(step.request, budget=budget)
            outcomes.append(StepOutcome(step.goal_position, result, step.output_format))
            if result.status != "success":
                return ExecutionOutcome(**base, status="partial" if len(outcomes) > 1 or result.status == "success" else result.status,
                                        steps=tuple(outcomes), issues=("incomplete_step",),
                                        requests=budget.requests)
        complete = all(step.read.complete for step in outcomes)
        return ExecutionOutcome(**base, status="success" if complete else "partial", steps=tuple(outcomes),
                                issues=() if complete else ("bounded_result",),
                                complete=complete, requests=budget.requests)
