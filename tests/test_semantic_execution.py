"""Contract-level tests for the V1 semantic planner and read controller."""
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from tools.agent.semantic_execution import SemanticExecution, compile_semantic_plan
from tools.analytical_access import ReadRequest
from tools.conversation_semantics import SemanticRequest, ValidatedGoal
from tools.conversation import Conversation
from tools.conversation_gateway import Classification
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.semantic_relationships import CATALOG
from tests.test_phase3_analytical_access import Client, catalog, read, term


def goal(dataset, classification, **kwargs):
    operation = kwargs.pop("operation", "count")
    return ValidatedGoal("count" if operation == "count" else "analysis", operation,
                         dataset, classification, read=ReadRequest(dataset, operation, **kwargs),
                         status="ready")


def semantic(*goals, status="ready", version="1.0"):
    return SemanticRequest(version, "conversation-A", "request-B", "fa",
                           tuple(dict.fromkeys(g.intent for g in goals)), status,
                           "operational", None, (), (), (), (), (), (),
                           resolved_goals=goals)


def data_client():
    return Client({CATALOG: [catalog("P", "C1"), catalog("P", "C2")],
                   MARKET: [{"data_classification": "synthetic", "skills": ["sql"]},
                            {"data_classification": "synthetic", "skills": ["python"]},
                            {"data_classification": "synthetic", "skills": ["python", "sql"]}]})


def test_planner_preserves_multiple_goals_and_does_not_pool_counts():
    client = data_client()
    request = semantic(goal(CATALOG, "real"), goal(MARKET, "synthetic", filters=(term("skills", "python"),)))
    plan = compile_semantic_plan(request)
    assert plan.status == "ready"
    assert client.calls == []
    outcome = SemanticExecution(read(client)).execute(request)
    assert outcome.status == "success" and outcome.complete
    assert outcome.request_id == "request-B" and outcome.conversation_id == "conversation-A"
    assert outcome.requests == 2
    assert [s.goal_position for s in outcome.steps] == [0, 1]
    assert [s.read.data["total_documents"] for s in outcome.steps] == [2, 2]
    assert [s.read.classification for s in outcome.steps] == ["real", "synthetic"]
    assert len({outcome.trace_id, *(s.read.trace_id for s in outcome.steps)}) == 3


def test_actual_conversation_handoff_integrates_with_controller():
    text = "Count national courses and count postings"
    class Gateway:
        def classify(self, _):
            return Classification("count", "fixture", 0, None, None, ("count",), goals=(
                dict(intent="count", operation="count", dataset=CATALOG, scope="operational",
                     goal_span="Count national courses", source="national courses"),
                dict(intent="count", operation="count", dataset=MARKET, scope="operational",
                     goal_span="count postings", source="postings"),
            ))
    client = data_client()
    access = read(client)
    turn = Conversation(Gateway(), access, clock=lambda: datetime.now(timezone.utc)).respond(text)
    assert turn.status == "ready" and client.calls == []
    result = SemanticExecution(access).execute(turn.semantic)
    assert result.complete
    assert [s.read.data["total_documents"] for s in result.steps] == [2, 3]


@pytest.mark.parametrize("status", ["needs_clarification", "deferred", "unauthorized", "infrastructure_failure", "unsupported"])
def test_nonready_turn_never_executes_even_with_ready_goal(status):
    client = data_client()
    outcome = SemanticExecution(read(client)).execute(semantic(goal(CATALOG, "real"), status=status))
    assert outcome.status == status and not outcome.complete
    assert not outcome.steps and not client.calls


@pytest.mark.parametrize("invalid_goal", [
    goal(MARKET, "real"),
    goal(MARKET, "synthetic", filters=(term("nonexistent", "x"),)),
    replace(goal(MARKET, "synthetic"), dataset=CATALOG),
    replace(goal(MARKET, "synthetic"), metrics=(("row_count", "1.0.0"),)),
    replace(goal(MARKET, "synthetic"), status="deferred"),
    replace(goal(MARKET, "synthetic"), issue="scope_unresolved"),
])
def test_preflight_rejects_whole_plan_before_first_read(invalid_goal):
    client = data_client()
    result = SemanticExecution(read(client)).execute(semantic(goal(CATALOG, "real"), invalid_goal))
    assert result.status == "invalid" and not result.complete
    assert result.requests == 0 and not client.calls


def test_empty_unknown_version_and_over_limit_plans_rejected():
    client = data_client()
    controller = SemanticExecution(read(client))
    for request in (semantic(), semantic(goal(CATALOG, "real"), version="999"),
                    semantic(*(goal(CATALOG, "real") for _ in range(5)))):
        assert controller.execute(request).status == "invalid"
    assert not client.calls


def test_read_budget_shared_across_steps(monkeypatch):
    import tools.analytical_access as phase3
    monkeypatch.setattr(phase3, "MAX_REQUESTS", 1)
    client = data_client()
    outcome = SemanticExecution(read(client)).execute(
        semantic(goal(CATALOG, "real"), goal(MARKET, "synthetic"), goal(CATALOG, "real")))
    assert outcome.status == "partial" and not outcome.complete
    assert outcome.requests == 1 and len(client.calls) == 1
    assert len(outcome.steps) == 2 and outcome.steps[1].read.error["code"] == "budget"


def test_truncated_result_preserves_evidence_and_executes_independent_goal():
    client = data_client()
    outcome = SemanticExecution(read(client)).execute(
        semantic(goal(CATALOG, "real", operation="select", fields=("course_id",), limit=1),
                 goal(MARKET, "synthetic")))
    assert outcome.status == "partial" and not outcome.complete
    assert len(outcome.steps) == 2 and outcome.steps[0].read.data["next"] == 1
    assert outcome.steps[1].read.data["total_documents"] == 3
    assert len(client.calls) == 2


def test_low_level_operations_and_protected_nested_filters_are_not_chat_plan():
    from tools.analytics_engine.models import FilterGroup, FilterLogic
    from tools.semantic_relationships import OUTCOMES
    client = data_client()
    controller = SemanticExecution(read(client))
    for request in (
        goal(CATALOG, "real", operation="discover"),
        goal(OUTCOMES, "synthetic", operation="select", fields=("person_id",)),
        goal(OUTCOMES, "synthetic", filters=(
            FilterGroup(FilterLogic.AND, (term("person_id", "test-id"),)),
        )),
    ):
        result = controller.execute(semantic(request))
        assert result.status == "invalid"
        assert not result.complete and result.requests == 0
    assert not client.calls


def test_reference_and_operational_goals_keep_scope_and_format():
    from tests.test_phase3_analytical_access import _reference_mapping
    client = data_client()
    client.datasets["job_postings_real"] = [{"posting_id": "j1", "data_classification": "real"}]
    client.pending.append(_reference_mapping())
    ref_read = ReadRequest("job_postings", "count", scope="reference", classification="real")
    ref = ValidatedGoal("count", "count", "job_postings", "real", scope="reference",
                        read=ref_read, output_format="table", status="ready")
    outcome = SemanticExecution(read(client)).execute(semantic(ref, goal(MARKET, "synthetic")))
    assert outcome.complete and outcome.requests == 3
    assert outcome.steps[0].output_format == "table"
    assert [(s.read.scope, s.read.classification, s.read.data["total_documents"]) for s in outcome.steps] == [
        ("reference", "real", 1), ("operational", "synthetic", 3)]


def test_grouping_and_count_keep_distinct_units():
    client = data_client()
    grouped = goal(CATALOG, "real", operation="group", keys=("program_id",))
    outcome = SemanticExecution(read(client)).execute(semantic(grouped, goal(MARKET, "synthetic")))
    assert outcome.complete
    assert outcome.steps[0].read.count_unit == "group buckets"
    assert outcome.steps[1].read.count_unit == "documents"
    assert outcome.steps[1].read.data["total_documents"] == 3


def test_live_smoke_harness_compares_independent_reads():
    from scripts.verify_nexusops_v1_semantic_execution import verify
    client = data_client()
    report = verify(client)
    assert report["status"] == "passed"
    assert report["backend_requests"] == report["independent_requests"] == 2
    assert [case["observed"] for case in report["cases"]] == [2, 1]
    assert len(client.calls) == 4


# Existing Phase 3 fixture exercises the exact join translator, not a new data store.
from tests.test_phase3_analytical_access import relationship_client


def relation_goal(name, dataset, classification, **kwargs):
    from tools.semantic_relationships import get_relationship
    definition = get_relationship(name)
    entities = kwargs.pop("entities", ())
    request = ReadRequest(dataset, kwargs.pop("operation", "count"), limit=25, **kwargs)
    return ValidatedGoal("analysis", "relationship", dataset, classification,
                         read=request, entities=entities, relationship=name, status="deferred",
                         relationship_keys=tuple((e.dataset, e.fields) for e in (definition.left, definition.right)))


def test_course_witness_compiles_existing_join_and_shares_budget(relationship_client):
    req = semantic(goal(MARKET, "synthetic"),
                   relation_goal("course_witness", CATALOG, "real", filters=(term("program_id", "A"),)),
                   status="deferred")
    plan = compile_semantic_plan(req)
    assert plan.status == "ready"
    assert not relationship_client.calls
    result = SemanticExecution(read(relationship_client)).execute(req)
    assert result.complete and result.requests == 4
    assert result.steps[0].read.data["total_documents"] == 2
    witness = result.steps[1].read
    assert witness.relationship == "course_witness"
    assert witness.data["rows"][0]["documented_skills"] == ["python"]
    assert witness.diagnostics["unmatched"] == 1


def test_skill_relationship_uses_existing_crosswalk_without_pooling(relationship_client):
    from tools.conversation_semantics import GroundedEntity
    from tools.semantic_relationships import EVIDENCE
    grounded = GroundedEntity("Python", "python", EVIDENCE, "skill_id", "fixture")
    req = semantic(relation_goal("witness_market_skill", EVIDENCE, "real",
                                 filters=(term("skill_id", "python"),), entities=(grounded,)), status="deferred")
    result = SemanticExecution(read(relationship_client)).execute(req)
    assert result.complete and result.requests == 3
    actual = result.steps[0].read
    assert actual.data["rows"][0]["documented_courses"] == actual.data["rows"][0]["matching_postings"] == 1
    assert actual.provenance["left"]["classification"] == "real"
    assert actual.provenance["right"]["classification"] == "synthetic"


def test_unsupported_relationship_or_unverified_skill_never_executes(relationship_client):
    from tools.semantic_relationships import EVIDENCE, OUTCOMES
    cases = [
        relation_goal("episode_prior_path", OUTCOMES, "synthetic"),
        relation_goal("course_witness", EVIDENCE, "real"),
        relation_goal("witness_market_skill", EVIDENCE, "real",
                      filters=(term("skill_id", "python"),)),
    ]
    controller = SemanticExecution(read(relationship_client))
    for unsupported in cases:
        result = controller.execute(semantic(goal(CATALOG, "real"), unsupported, status="deferred"))
        assert result.status == "deferred" and not result.complete and result.requests == 0
    assert not relationship_client.calls


def test_relationship_mismatched_keys_rejected_before_any_read(relationship_client):
    invalid = replace(relation_goal("course_witness", CATALOG, "real"), relationship_keys=())
    result = SemanticExecution(read(relationship_client)).execute(semantic(invalid, status="deferred"))
    assert result.status == "invalid" and not relationship_client.calls


def test_join_dependencies_stop_when_shared_budget_exhausted(relationship_client, monkeypatch):
    import tools.analytical_access as phase3
    monkeypatch.setattr(phase3, "MAX_REQUESTS", 2)
    request = semantic(goal(MARKET, "synthetic"),
                       relation_goal("course_witness", CATALOG, "real"), status="deferred")
    result = SemanticExecution(read(relationship_client)).execute(request)
    assert result.status == "partial" and not result.complete
    assert result.requests == 2 and len(relationship_client.calls) == 2
    assert result.steps[1].read.error["code"] == "budget"


def test_course_witness_from_conversation_deferred_handoff_is_executable(relationship_client):
    text = "Show documented evidence for national catalog courses."
    class Gateway:
        def classify(self, _):
            return Classification("analysis", "fixture", 0, None, None, ("analysis",),
                                  goals=(dict(intent="analysis", operation="relationship", dataset=CATALOG,
                                              scope="operational", goal_span=text, source="national catalog",
                                              relationship="course_witness"),))
    access = read(relationship_client)
    turn = Conversation(Gateway(), access).respond(text)
    assert turn.status == "deferred" and not relationship_client.calls
    outcome = SemanticExecution(access).execute(turn.semantic)
    assert outcome.complete and outcome.steps[0].read.relationship == "course_witness"
    assert len(outcome.steps[0].read.data["rows"]) == 4


def test_forecast_without_read_remains_deferred(relationship_client):
    forecast = ValidatedGoal("forecast", "forecast", status="deferred")
    req = semantic(forecast, status="deferred")
    result = SemanticExecution(read(relationship_client)).execute(req)
    assert result.status == "deferred" and not relationship_client.calls


def test_join_live_verifier_uses_independent_expected_evidence(relationship_client):
    from scripts.verify_nexusops_v1_semantic_relationships import verify
    report = verify(relationship_client)
    assert report["status"] == "passed"
    assert report["backend_requests"] == 6
    assert report["cases"][1]["expected"] == {"documented_courses": 1, "matching_postings": 1}

@pytest.mark.parametrize(("name", "expected"), [("demand_count", 1), ("demand_share", 50),
                                                ("recorded_share", 50)])
def test_metric_dispatch_preserves_filtered_population(name, expected):
    from tools.conversation_semantics import GroundedEntity
    from tools.metric_registry import get_metric
    client = Client({MARKET: [
        {"data_classification": "synthetic", "skills": skills, "job_field": field}
        for skills, field in [(["python"], "a"), (["sql"], "a"), (["python"], "b")]
    ], CATALOG: [catalog("P", "C")]})
    key = (name, "1.0.0")
    metric = ValidatedGoal(
        "analysis", "metric", MARKET, "synthetic",
        read=ReadRequest(MARKET, "count", filters=(term("skills", "python"), term("job_field", "a")), limit=25),
        entities=(GroundedEntity("Python", "python", MARKET, "skills", "grounding"),),
        metrics=(key,), status="deferred", metric_inputs=get_metric(*key).required_fields,
    )
    result = SemanticExecution(read(client)).execute(semantic(goal(CATALOG, "real"), metric, status="deferred"))
    assert result.complete and result.requests == 2
    measured = result.steps[1].read
    assert measured.data["result"] == expected
    assert measured.data["metric_version"] == "1.0.0"
    assert measured.classification == "synthetic"
    assert measured.data["evidence"].trace_id
    conflicting = replace(metric, read=replace(metric.read, filters=(
        *metric.read.filters, term("skills", "sql"),
    )))
    client.calls.clear()
    result = SemanticExecution(read(client)).execute(semantic(goal(CATALOG, "real"), conflicting, status="deferred"))
    assert result.status == "deferred" and not client.calls

@pytest.mark.parametrize(("span", "ready"), [
    ("February 2023 to March 2023", True),
    ("February 2023", False),
    ("March 2023 to February 2023", False),
])
def test_growth_resolver_preserves_two_ordered_publication_months(span, ready, monkeypatch):
    from tools.conversation_semantics import GroundedEntity, resolve_goal
    monkeypatch.setattr("tools.conversation_semantics.ground_entities", lambda *args, **kwargs: (
        GroundedEntity("Python", "python", MARKET, "skills", "fixture"),
    ))
    proposal = {
        "intent": "analysis", "operation": "metric", "dataset": MARKET,
        "scope": "operational", "source": "job postings", "metric": "demand_growth",
        "date_field": "published_at", "date_span": span,
        "filters": [{"field": "skills", "operator": "eq", "value": "Python", "evidence": "Python"}],
    }
    resolved = resolve_goal(proposal, f"Growth for Python in job postings from {span}",
                            datetime(2026, 1, 1, tzinfo=timezone.utc), None)
    if ready:
        plan = compile_semantic_plan(semantic(resolved, status="deferred"))
        assert plan.status == "ready", resolved.issue
        assert plan.steps[0].request.args == ("python", "2023-02", "2023-03")
    else:
        assert not resolved.planner_ready


def test_metric_scroll_refuses_to_publish_partial_budget_result():
    from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
    from tools.analytical_access import AnalyticalAccess, MAX_REQUESTS, ReadBudget
    from tools.computational_engine.metric_scroll import read_legacy_metric
    from tools.metric_registry import get_metric
    client = data_client()
    outcome = read_legacy_metric(AnalyticalAccess(ElasticsearchAdapter(client)), "top_pair", (),
                                 aliases=get_metric("top_pair", "1.0.0").source_aliases,
                                 budget=ReadBudget(requests=MAX_REQUESTS))
    assert outcome == {"status": "unavailable", "result": None, "reason": "budget"}
    assert not client.calls
