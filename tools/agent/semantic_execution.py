"""V1 typed planning and bounded read execution, without language heuristics.

Only consumes the validated semantic handoff. No production routing, writes,
model calls, or fallback to the legacy free-text query planner.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from time import monotonic
from uuid import uuid4

from tools.analytical_access import MAX_PAGE, ReadService, ReadBudget, ReadRequest, ReadResult, validate_read_request
from tools.conversation_semantics import PROTECTED_IDENTITY_FIELDS, Ranking, SemanticRequest, ValidatedGoal
from tools.analytics_engine.models import FilterCondition, FilterGroup, FilterOperator
from tools.dataset_registry import get_operational_contract, resolve_scope
from tools.relationship_access import RelationshipAccess, RelationshipRequest
from tools.semantic_relationships import get_relationship
from tools.agent.phase5_metrics import MetricStep, compile_metric, execute_metric
from tools.metric_registry import get_metric


@dataclass(frozen=True)
class PlanStep:
    goal_position: int
    request: ReadRequest | RelationshipRequest | MetricStep
    output_format: str | None = None
    ranking: Ranking | None = None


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
    grouping_keys: tuple[str, ...] = ()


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


class DeferredCapability(ValueError):
    """Valid semantic goal, but no compatible execution contract yet."""


def _validate_anchor(goal: ValidatedGoal) -> ReadRequest:
    if not isinstance(goal, ValidatedGoal) or not goal.planner_ready:
        raise ValueError("goal_not_ready")
    request = goal.read
    if not isinstance(request, ReadRequest):
        raise ValueError("missing_read")
    if goal.dataset != request.dataset or goal.scope != request.scope:
        raise ValueError("inconsistent_goal_read")
    if goal.output_format not in (None, "table", "list", "summary"):
        raise ValueError("invalid_output_format")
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


def _course_witness(goal, read, relationship):
    # The existing service supports the catalog endpoint as anchor. Do not
    # silently switch endpoint, dates, grouping, or projections.
    if (goal.dataset != relationship.left.dataset or read.keys or read.sort
            or read.metrics or goal.periods or read.offset or read.after is not None):
        raise DeferredCapability()
    anchor = relationship.left
    validate_read_request(ReadRequest(anchor.dataset, "select", record_type=anchor.record_type,
                                      fields=tuple(dict.fromkeys((*anchor.fields, *read.fields))),
                                      filters=read.filters, limit=read.limit))
    return RelationshipRequest(goal.relationship, filters=read.filters,
                               fields=read.fields, limit=read.limit)


def _witness_market_skill(goal, read, relationship):
    # One explicitly grounded equality is unambiguous. Other filter logic
    # requires a richer relationship contract; never drop its constraints.
    if (goal.dataset != relationship.left.dataset or read.fields or read.keys
            or read.sort or read.metrics or goal.periods or read.offset or read.after is not None
            or read.limit != 25 or len(read.filters) != 1):
        raise DeferredCapability()
    condition = read.filters[0]
    if (not isinstance(condition, FilterCondition) or condition.operator != FilterOperator.EQ
            or condition.field != relationship.left.fields[0]
            or not any(entity.field == condition.field and entity.dataset == goal.dataset
                       and entity.canonical == condition.value for entity in goal.entities)):
        raise DeferredCapability()
    # The relation's 100 is its fixed service limit, not a user-requested row cap.
    return RelationshipRequest(goal.relationship, skills=(condition.value,))


_PUBLIC_RELATIONSHIP_COMPILERS = {
    "course_witness": _course_witness,
    "witness_market_skill": _witness_market_skill,
}


def _validate_goal(goal: ValidatedGoal) -> ReadRequest | RelationshipRequest | MetricStep:
    if isinstance(goal, ValidatedGoal) and goal.reference_sources and goal.operation != "metric":
        raise ValueError("unexpected_reference_pool")
    if isinstance(goal, ValidatedGoal) and goal.status == "deferred":
        if goal.operation != "metric" and (
            goal.operation != "relationship" or goal.relationship not in _PUBLIC_RELATIONSHIP_COMPILERS
        ):
            raise DeferredCapability()
    request = _validate_anchor(goal)
    if goal.status == "deferred" and goal.operation == "metric":
        metric = compile_metric(goal, request)
        if metric is None:
            raise DeferredCapability()
        return metric
    if goal.status == "deferred":
        if (goal.operation != "relationship" or goal.relationship is None or goal.metrics or goal.ranking
                or goal.scope != "operational" or request.operation not in {"count", "select"}
                or request.record_type is not None or request.facets or request.calendar is not None):
            raise DeferredCapability()
        compiler = _PUBLIC_RELATIONSHIP_COMPILERS.get(goal.relationship)
        if compiler is None:
            raise DeferredCapability()
        relationship = get_relationship(goal.relationship)
        expected_keys = tuple((endpoint.dataset, endpoint.fields)
                              for endpoint in (relationship.left, relationship.right))
        if goal.relationship_keys != expected_keys:
            raise ValueError("inconsistent_relationship_keys")
        return compiler(goal, request, relationship)
    if goal.operation == "rank":
        ranking = goal.ranking
        if (goal.status != "ready" or goal.intent != "rank" or request.operation != "group"
                or not isinstance(ranking, Ranking) or ranking.measure != "document_count"
                or ranking.direction not in {"asc", "desc"} or type(ranking.limit) is not int
                or ranking.limit != request.limit or request.after is not None or request.metrics
                or goal.metrics or goal.relationship or goal.relationship_keys):
            raise ValueError("invalid_rank_contract")
        return request
    if goal.status != "ready" or goal.operation != request.operation:
        raise ValueError("inconsistent_goal_read")
    if goal.metrics or goal.relationship or goal.ranking or request.metrics:
        raise ValueError("deferred_operation")
    if request.operation not in {"count", "select", "group"}:
        raise ValueError("unsupported_goal_operation")
    return request


def compile_semantic_plan(semantic: SemanticRequest) -> SemanticPlan:
    """Build a complete plan before executing any read; never guess missing goals."""
    if not isinstance(semantic, SemanticRequest):
        raise TypeError("Expected a validated SemanticRequest.")
    base = SemanticPlan(semantic.request_id, semantic.conversation_id, "invalid")
    if semantic.version != "1.0":
        return replace(base, status="invalid", issues=("unsupported_semantic_version",))
    if semantic.status not in {"ready", "deferred"}:
        return replace(base, status=semantic.status, issues=("semantic_not_ready",))
    if semantic.status == "deferred" and not any(
        isinstance(g, ValidatedGoal) and g.status == "deferred" for g in semantic.resolved_goals
    ):
        return replace(base, status="deferred", issues=("semantic_not_ready",))
    if not semantic.resolved_goals or len(semantic.resolved_goals) > 4:
        return replace(base, status="invalid", issues=("invalid_goal_count",))
    try:
        if semantic.status == "ready" and any(g.status != "ready" for g in semantic.resolved_goals):
            raise ValueError("inconsistent_goal_status")
        if {g.intent for g in semantic.resolved_goals} != set(semantic.analytical_goals):
            raise ValueError("inconsistent_intents")
        steps = tuple(PlanStep(i, _validate_goal(goal), goal.output_format, goal.ranking)
                      for i, goal in enumerate(semantic.resolved_goals))
    except DeferredCapability:
        return replace(base,
                            status="deferred" if semantic.status == "deferred" else "invalid",
                            issues=("capability_not_implemented",))
    except (ValueError, TypeError, KeyError, AttributeError):
        return replace(base, status="invalid", issues=("invalid_goal_contract",))
    return replace(base, status="ready", steps=steps)


def _read_ranked_groups(access, request, ranking, budget):
    """Rank one complete bounded composite read without changing its population."""
    evidence = access.execute(replace(request, limit=MAX_PAGE), budget=budget)
    if evidence.status != "success":
        return replace(evidence, operation="rank", data={}, complete=False)

    def unavailable(reason):
        return replace(evidence, operation="rank", status="unavailable", complete=False,
                       data={}, error={"code": reason, "message": "Exact ranking unavailable."})

    alias, = resolve_scope(request.scope, dataset_id=request.dataset, classification=request.classification)
    classification = (get_operational_contract(request.dataset)["classification"]
                      if request.scope == "operational" else request.classification)
    if ((evidence.operation, evidence.dataset, evidence.scope, evidence.classification, evidence.source)
            != ("group", request.dataset, request.scope, classification, alias)):
        return unavailable("ranking_source_mismatch")
    if not evidence.complete or evidence.data.get("next") is not None or evidence.warnings or any(
        entry.get("approximate") or entry.get("doc_count_error_upper_bound") or entry.get("sum_other_doc_count")
        for entry in (evidence.data, evidence.diagnostics)
    ):
        return unavailable("incomplete_rank_buckets")
    buckets = evidence.data.get("buckets")
    total = evidence.data.get("total_documents")
    if not isinstance(buckets, list) or type(total) is not int or total < 0:
        return unavailable("invalid_rank_buckets")
    if len(buckets) >= MAX_PAGE:
        return unavailable("rank_bucket_limit")
    keys = set()
    for bucket in buckets:
        if not isinstance(bucket, dict):
            return unavailable("invalid_rank_buckets")
        key, count = bucket.get("key"), bucket.get("documents")
        if (not isinstance(key, tuple) or len(key) != len(request.keys)
                or any(part is not None and type(part) not in {str, int, float, bool} for part in key)
                or key in keys or type(count) is not int or not 1 <= count <= total):
            return unavailable("invalid_rank_buckets")
        keys.add(key)
    if bool(total) != bool(buckets) or sum(bucket["documents"] for bucket in buckets) < total:
        return unavailable("invalid_rank_buckets")
    # Python's stable sort retains the typed composite key order on ties.
    ordered = sorted(buckets, key=lambda bucket: bucket["documents"], reverse=ranking.direction == "desc")
    data = {"total_documents": total, "total_group_buckets": len(ordered),
            "buckets": ordered[:ranking.limit], "ranking": {
                "measure": ranking.measure, "direction": ranking.direction, "limit": ranking.limit}}
    return replace(evidence, operation="rank", data=data)


class SemanticExecution:
    """A request-scoped controller; each plan shares a single Phase 3 read budget."""

    def __init__(self, access: ReadService):
        self.access = access
        self.relationships = RelationshipAccess(access)

    def execute(self, semantic: SemanticRequest, *, budget=None) -> ExecutionOutcome:
        plan = compile_semantic_plan(semantic)
        trace_id = uuid4().hex
        base = ExecutionOutcome(plan.request_id, plan.conversation_id, trace_id, plan.status)
        if plan.status != "ready":
            return replace(base, status=plan.status, issues=plan.issues)
        budget = budget if budget is not None else ReadBudget()
        outcomes = []
        for step in plan.steps:
            # Each child retains its own trace; the parent trace ties them to one turn.
            if isinstance(step.request, RelationshipRequest):
                result = self.relationships.execute(step.request, budget=budget)
            elif (isinstance(step.request, MetricStep)
                  and get_metric(*step.request.key).scope == "operational"
                  and callable(getattr(self.access, "execute_registered_metric", None))):
                goal = semantic.resolved_goals[step.goal_position]
                controller = getattr(self.access, "execute_registered_metric")
                result = controller(step.request.key, goal.read, goal.periods, budget)
            elif isinstance(step.request, MetricStep):
                request = step.request
                contract = get_metric(*request.key)
                started = monotonic()
                try:
                    data = execute_metric(request, self.access, self.relationships, budget)
                except (ValueError, OverflowError):
                    data = {"status": "invalid", "result": None, "reason": "invalid_metric_parameters"}
                data = {"computation_id": request.key[0], "metric_version": request.key[1],
                        "formula": contract.definition.formula, "unit": contract.definition.unit,
                        "scope_limitation": contract.limitation, **data}
                status = data["status"]
                complete = status in {"computed", "not_computable"}
                aliases = data.get("reference_aliases", contract.source_aliases)
                from tools.dataset_registry import get_operational_alias
                source = (get_operational_alias(request.dataset) if contract.scope == "operational"
                          else aliases[0] if len(aliases) == 1 else None)
                classification = (get_operational_contract(request.dataset)["classification"]
                                  if contract.scope == "operational" else None)
                result = ReadResult(
                    "success" if complete else status, "metric", request.dataset, source,
                    contract.scope, classification,
                    {}, contract.definition.unit, data, (), complete,
                    {"aliases": aliases}, (monotonic() - started) * 1000,
                    uuid4().hex, budget.requests, limitations=(contract.limitation,),
                )
            elif step.ranking is not None:
                result = _read_ranked_groups(self.access, step.request, step.ranking, budget)
            else:
                result = self.access.execute(step.request, budget=budget)
            grouping_keys = step.request.keys if isinstance(step.request, ReadRequest) else ()
            outcomes.append(StepOutcome(step.goal_position, result, step.output_format, grouping_keys))
            if result.status != "success":
                return replace(base, status="partial" if len(outcomes) > 1 or result.status == "success" else result.status,
                                        steps=tuple(outcomes), issues=("incomplete_step",),
                                        requests=budget.requests)
        complete = all(step.read.complete for step in outcomes)
        return replace(base, status="success" if complete else "partial", steps=tuple(outcomes),
                                issues=() if complete else ("bounded_result",),
                                complete=complete, requests=budget.requests)
