import json
from datetime import date, datetime, timezone

import pytest

from tools.agent.llm_settings import LLMSettings
from tools.agent.semantic_execution import SemanticExecution, compile_semantic_plan
from tools.analytical_access import MAX_PAGE, AnalyticalAccess
from tools.conversation import Conversation
from tools.conversation_constraint_evidence import normalize_proposal_evidence
from tools.conversation_gateway import ModelGateway, OPERATION_CONTRACTS
from tools.conversation_semantics import Ranking, resolve_goal
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.semantic_relationships import CATALOG

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)
RANK = {"keys": ["job_field"], "rank_by": "document_count", "limit": 2, "order": "desc"}


class CapturedGateway(ModelGateway):
    def __init__(self, proposals):
        super().__init__(LLMSettings("ollama", "http://offline.invalid/v1", "qwen3:8b", "", 1),
                         include_dynamic_catalog=False)
        self.proposals = proposals
        self.requests = []

    def _send(self, url, payload):
        self.requests.append(payload)
        obj = {"dialogue_acts": [], "goals": self.proposals, "reply": None}
        return json.dumps({"model": self.settings.model, "message": {"content": json.dumps(obj)}}).encode()


class GroupFixture:
    def __init__(self, *, partial=False, malformed=False, capped=False, ties=False):
        self.plans = []
        self.partial = partial
        self.malformed = malformed
        self.capped = capped
        self.ties = ties

    def execute_read(self, plan, budget):
        self.plans.append(plan)
        budget.next_timeout()
        if plan["operation"] == "counts":
            return {"total_documents": 23, "counts": {key: 1 for key in plan["facets"]}}
        assert plan["operation"] == "group"
        buckets = [{"key": (key,), "documents": n, "metrics": {}}
                   for key, n in (("analysis", 2), ("data", 10), ("software", 11))]
        result = {"total_documents": 23, "buckets": buckets}
        if self.ties:
            buckets[0]["documents"] = 10
            result["total_documents"] = 31
        if self.capped:
            result = {"total_documents": MAX_PAGE, "buckets": [
                {"key": (f"key-{i:03d}",), "documents": 1, "metrics": {}} for i in range(MAX_PAGE)
            ]}
        if self.partial:
            result["next"] = ("software",)
        if self.malformed:
            buckets.pop()
        return result


def proposal(text, operation, *, dataset=MARKET, **slots):
    return {"operation": operation, "scope": "operational", "dataset": dataset,
            "goal_span": text, **slots}


def build(text, proposals, access=None):
    gateway = CapturedGateway(proposals)
    conversation = Conversation(gateway, access, clock=lambda: NOW)
    return conversation.respond(text), gateway


MATRIX = {
    "count": ("Count postings.", MARKET, {}, "ready", "ready", "ReadRequest"),
    "select": ("List 2 posting identifiers.", MARKET, {"fields": ["posting_id"], "limit": 2},
               "ready", "ready", "ReadRequest"),
    "retrieve": ("Find curriculum descriptions about algorithms.", CATALOG, {},
                 "ready", "invalid", "retrieval_request"),
    "group": ("Group postings by job field.", MARKET, {"keys": ["job_field"]},
              "ready", "ready", "ReadRequest"),
    "rank": ("Rank the top 2 job fields by posting count.", MARKET, RANK, "ready", "ready", "ReadRequest"),
    "metric": ("Find the peak publication year from 2023 through 2025.", MARKET,
               {"metric": "peak_year", "date_field": "published_at", "date_span": "2023 through 2025"},
               "deferred", "ready", "MetricStep"),
    "relationship": ("How are catalog courses connected to documented course evidence?", CATALOG,
                     {"relationship": "course_witness"}, "deferred", "ready", "RelationshipRequest"),
    "compare": ("Compare catalog courses with documented course evidence.", CATALOG,
                 {"relationship": "course_witness"}, "needs_clarification", "needs_clarification", None),
    "forecast": ("Forecast postings next year.", MARKET, {}, "deferred", "deferred", None),
}


@pytest.mark.parametrize("operation", OPERATION_CONTRACTS)
def test_authoritative_operation_passes_gateway_resolver_and_compiler(operation):
    assert set(MATRIX) == set(OPERATION_CONTRACTS)
    text, dataset, slots, expected, plan_status, step = MATRIX[operation]
    p = proposal(text, operation, dataset=dataset, **slots)
    turn, gateway = build(text, [p])
    contract = OPERATION_CONTRACTS[operation]
    assert turn.semantic.status == expected
    g, = turn.semantic.resolved_goals
    assert (g.intent, g.operation) == (contract.intent, operation)
    if operation == "compare":
        assert g.issue == "missing_comparison_endpoints"
    else:
        assert g.issue is None
    wire = gateway.requests[0]["format"]["properties"]["goals"]["items"]
    assert wire["additionalProperties"] is False
    assert {"operation", "dataset", "scope", "goal_span"} <= set(wire["required"])
    assert set(contract.slots) - {"continuation"} <= set(wire["properties"])
    plan = compile_semantic_plan(turn.semantic)
    assert plan.status == plan_status
    if step == "retrieval_request":
        assert g.retrieval_request is not None
    elif step:
        assert type(plan.steps[0].request).__name__ == step

    for other in {"analysis", "count", "rank", "compare", "forecast"}:
        resolved = resolve_goal(p | {"intent": other}, text, NOW, None)
        assert (resolved.issue != "incompatible_intent_operation") == contract.accepts_intent(other)


@pytest.mark.parametrize(("window", "period", "direction", "expected"), [
    ("", None, "desc", [11, 10]),
    (" in 2024", ("2024-01-01", "2025-01-01"), "desc", [11, 10]),
    (" from March through May 2024", ("2024-03-01", "2024-06-01"), "asc", [2, 10]),
])
def test_rank_keeps_semantic_operation_and_uses_complete_group_evidence(window, period, direction, expected):
    text = "Rank 2 job fields by posting count" + window + "."
    slots = RANK | {"order": direction}
    if period:
        slots |= {"date_field": "published_at", "date_span": window.strip().removeprefix("in ")}
    backend = GroupFixture()
    access = AnalyticalAccess(backend)
    turn, _ = build(text, [proposal(text, "rank", **slots)], access)
    goal, = turn.semantic.resolved_goals
    assert (goal.operation, goal.read.operation, goal.read.limit) == ("rank", "group", 2)
    assert goal.ranking == Ranking("document_count", direction, 2)
    if period:
        start, end = map(date.fromisoformat, period)
        assert (goal.periods[0].start, goal.periods[0].end_exclusive) == (start, end)
        assert [(f.field, f.operator.value, f.value) for f in goal.read.filters] == [
            ("published_at", "gte", start.isoformat()), ("published_at", "lt", end.isoformat())]
    else:
        assert not goal.periods and not goal.read.filters
    outcome = SemanticExecution(access).execute(turn.semantic)
    read = outcome.steps[0].read
    assert outcome.complete and outcome.requests == 1
    assert (read.operation, read.scope, read.classification) == ("rank", "operational", "synthetic")
    assert [row["documents"] for row in read.data["buckets"]] == expected
    assert backend.plans[0]["limit"] == MAX_PAGE


def test_top_n_number_is_not_reinterpreted_as_a_skill_filter():
    text = "Rank the top 2 job fields by posting count."
    backend = GroupFixture()
    access = AnalyticalAccess(backend)
    p = proposal(text, "rank", **(RANK | {"filters": [
        {"field": "skills", "operator": "eq", "value": "2", "evidence": "2"}
    ]}))

    turn, _ = build(text, [p], access)

    goal, = turn.semantic.resolved_goals
    assert goal.issue is None
    assert all(item.field != "skills" for item in goal.read.filters)
    assert SemanticExecution(access).execute(turn.semantic).complete
    assert not any(
        child.get("field", {}).get("name") == "skills"
        for child in backend.plans[0]["filters"]["children"]
    )


def test_list_size_is_preserved_and_not_recovered_as_a_posting_skill():
    text = "List 2 posting identifiers."
    p = proposal(text, "select", fields=["posting_id"], limit=2, filters=[
        {"field": "skills", "operator": "eq", "value": "2", "evidence": "2"}
    ])

    normalized, repairs = normalize_proposal_evidence(text, [p])

    assert normalized[0]["limit"] == 2
    assert normalized[0].get("filters", []) == []
    assert "result_limit_echo_removed_from_skill_filter" in repairs
    turn, _ = build(text, [p])
    goal, = turn.semantic.resolved_goals
    assert goal.issue is None
    assert goal.read.operation == "select"
    assert goal.read.limit == 2
    assert goal.read.fields == ("posting_id",)
    assert not goal.read.filters


def test_group_verb_before_postings_is_not_recovered_as_a_skill():
    text = "Group postings by job_field."
    p = proposal(text, "group", keys=["job_field"])

    normalized, repairs = normalize_proposal_evidence(text, [p])
    turn, _ = build(text, normalized)
    goal, = turn.semantic.resolved_goals

    assert goal.issue is None
    assert goal.read.operation == "group"
    assert not goal.read.filters
    assert "bare_posting_skill_recovered_from_model_field_error" not in repairs


def test_explicit_numeric_skill_filter_is_preserved_alongside_top_n():
    text = "Rank the top 2 job fields by posting count for postings mentioning skill 2."
    p = proposal(text, "rank", **(RANK | {"filters": [
        {"field": "skills", "operator": "eq", "value": "2", "evidence": "2"}
    ]}))

    normalized, repairs = normalize_proposal_evidence(text, [p])

    assert normalized[0]["filters"] == p["filters"]
    assert "rank_limit_echo_removed_from_skill_filter" not in repairs


@pytest.mark.parametrize(("edit", "issue"), [
    ({"date_field": "unregistered_date", "date_span": "2024"}, "unrequested_model_slot"),
    ({"date_span": "2024"}, "unrequested_model_slot"),
    ({"date_field": "published_at"}, "unrequested_model_slot"),
    ({"sort": "published_at"}, "unsupported_sort_field"),
    ({"limit": None}, "missing_ranking_parameters"),
    ({"keys": []}, "parser"),
])
def test_invalid_rank_stops_before_execution(edit, issue):
    slots = {key: value for key, value in (RANK | edit).items() if value is not None}
    text = "Rank the top 2 job fields by posting count."
    backend = GroupFixture()
    access = AnalyticalAccess(backend)
    turn, _ = build(text, [proposal(text, "rank", **slots)], access)
    if issue == "parser":
        assert not turn.semantic.resolved_goals
        assert compile_semantic_plan(turn.semantic).status != "ready"
        assert not SemanticExecution(access).execute(turn.semantic).steps
        assert not backend.plans
    else:
        goal = turn.semantic.resolved_goals[0]
    if issue == "unrequested_model_slot":
        # Model-added temporal metadata has no authority to narrow a rank the
        # user requested without a period. Remove it and execute that request.
        assert turn.model_call is not None
        assert goal.issue is None
        assert goal.read is not None and goal.read.filters == ()
        outcome = SemanticExecution(access).execute(turn.semantic)
        assert outcome.complete
        assert len(backend.plans) == 1
        assert not any("published_at" in repr(item) for item in backend.plans[0]["filters"]["children"])
    elif issue != "parser":
        assert goal.issue == issue
        assert compile_semantic_plan(turn.semantic).status != "ready"
        assert not SemanticExecution(access).execute(turn.semantic).steps
        assert not backend.plans


@pytest.mark.parametrize("mode", ["partial", "malformed", "capped"])
def test_rank_does_not_publish_partial_labels(mode):
    text = "Rank the top 2 job fields by posting count."
    backend = GroupFixture(**{mode: True})
    access = AnalyticalAccess(backend)
    turn, _ = build(text, [proposal(text, "rank", **RANK)], access)
    outcome = SemanticExecution(access).execute(turn.semantic)
    assert outcome.status == "unavailable"
    assert not outcome.complete and not outcome.steps[0].read.data


@pytest.mark.parametrize("logic", ["and", "or"])
def test_multi_goal_rank_keeps_filters_and_date_group(logic):
    connector = "and" if logic == "and" else "or"
    rank_text = f"Rank 2 job fields by posting count mentioning Rust {connector} Ruby"
    group_text = "Group postings by job field in 2025"
    text = rank_text + ". " + group_text + "."
    filters = [{"field": "skills", "operator": "eq", "value": skill, "evidence": skill}
               for skill in ("Rust", "Ruby")]
    backend = GroupFixture()
    access = AnalyticalAccess(backend)
    turn, _ = build(text, [
        proposal(rank_text, "rank", **RANK, filters=filters, logic=logic),
        proposal(group_text, "group", keys=["job_field"], date_field="published_at", date_span="2025"),
    ], access)
    ranked, grouped = turn.semantic.resolved_goals
    assert (ranked.operation, grouped.operation) == ("rank", "group")
    assert ranked.read.filters[0].logic.value == logic
    assert grouped.periods[0].start == date(2025, 1, 1)
    outcome = SemanticExecution(access).execute(turn.semantic)
    assert outcome.complete
    assert [step.read.operation for step in outcome.steps] == ["rank", "group"]
    assert outcome.requests == 2


def test_rank_exclusion_preserved_and_protected_field_blocked():
    text = "Rank 2 job fields by posting count excluding Rust."
    backend = GroupFixture()
    access = AnalyticalAccess(backend)
    turn, _ = build(text, [proposal(text, "rank", **RANK, filters=[
        {"field": "skills", "operator": "neq", "value": "Rust", "evidence": "Rust"},
    ])], access)
    assert turn.semantic.resolved_goals[0].read.filters[0].operator.value == "neq"
    assert SemanticExecution(access).execute(turn.semantic).complete
    reads = len(backend.plans)
    protected, _ = build("Rank 2 requested fields by record count.", [
        proposal("Rank 2 requested fields by record count.", "rank", **(RANK | {"keys": ["person_id"]})),
    ], access)
    assert protected.status == "unauthorized"
    assert not SemanticExecution(access).execute(protected.semantic).steps
    assert len(backend.plans) == reads


def test_reference_rank_preserves_real_scope_or_clarifies_without_evidence():
    text = "Rank the top 2 course categories in real reference university_courses."
    p = proposal(text, "rank", dataset="university_courses", **(RANK | {"keys": ["course_category"]}))
    p.update(scope="reference", classification="real", source="university_courses",
             scope_span="reference", classification_span="real")
    turn, _ = build(text, [p])
    assert (turn.semantic.scope, turn.semantic.classification) == ("reference", "real")
    assert compile_semantic_plan(turn.semantic).status == "ready"
    del p["classification_span"]
    invalid, _ = build(text, [p])
    assert compile_semantic_plan(invalid.semantic).status != "ready"


@pytest.mark.parametrize(("operation", "dataset", "slots"), [
    ("count", MARKET, {"fields": ["posting_id"]}),
    ("select", MARKET, {}),
    ("retrieve", MARKET, {}),
    ("group", MARKET, {}),
    ("rank", MARKET, {"keys": ["job_field"], "limit": 2}),
    ("metric", MARKET, {}),
    ("relationship", CATALOG, {}),
    ("compare", CATALOG, {"relationship": "unknown"}),
    ("forecast", MARKET, {"filters": []}),
])
def test_operation_specific_invalid_form_never_plans_a_read(operation, dataset, slots):
    text = "Process 2 requested records."
    backend = GroupFixture()
    access = AnalyticalAccess(backend)
    turn, _ = build(text, [proposal(text, operation, dataset=dataset, **slots)], access)
    outcome = SemanticExecution(access).execute(turn.semantic)
    assert not outcome.steps and not backend.plans


def test_rank_retains_composite_order_for_tied_counts():
    text = "Rank 2 job fields by lowest posting count."
    backend = GroupFixture(ties=True)
    access = AnalyticalAccess(backend)
    turn, _ = build(text, [proposal(text, "rank", **(RANK | {"order": "asc"}))], access)
    outcome = SemanticExecution(access).execute(turn.semantic)
    assert outcome.complete
    assert [row["key"][0] for row in outcome.steps[0].read.data["buckets"]] == ["analysis", "data"]
