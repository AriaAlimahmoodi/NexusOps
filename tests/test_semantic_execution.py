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
