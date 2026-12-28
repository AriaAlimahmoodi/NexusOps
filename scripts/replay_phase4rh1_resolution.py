"""Offline continuation of the Package 1.4 replay at the resolver boundary."""
from dataclasses import asdict, replace
from datetime import datetime, timezone
from enum import Enum
import json

from replay_phase4rh1_resolver import CASES, OUT, INTENTS
from scripts.phase4r_b_semantic_compare import FixtureAccess
from tools.agent.semantic_execution import SemanticExecution, compile_semantic_plan
from tools.analytical_access import validate_read_request
from tools.conversation import Conversation
from tools.conversation_gateway import Classification

NOW = datetime(2026, 12, 13, tzinfo=timezone.utc)
POSTINGS = "job_postings_synthetic_iran_ce"
CATALOG = "national_curriculum_catalog"


class GroundingFixture(FixtureAccess):
    """Supply explicit fixture counts after the real typed read validation."""

    def __init__(self):
        self.requests = []

    def execute(self, request, *, budget=None):
        validate_read_request(request)
        self.requests.append(asdict(request))
        if request.operation != "counts":
            raise AssertionError("Only grounding facet reads are enabled")
        result = super().execute(request, budget=budget)
        counts = {
            key: 2 if condition.field in {"course_name_en", "course_name"} else
            int(condition.value in {"python", "java", "matlab"})
            for key, condition in request.facets
        }
        return replace(result, data={"counts": counts}, trace_id="fixture-facets")


def classification(goals, model, provider, envelope):
    acts = envelope.get("dialogue_acts", [])
    reply = envelope.get("reply")
    if goals and reply is None:
        acts = [act for act in acts if act != "general"]
    intents = tuple(dict.fromkeys([*(g["intent"] for g in goals), *acts])) or ("unknown",)
    filters = [item for goal in goals for item in goal.get("filters", [])]
    periods = tuple(dict.fromkeys(g["date_span"] for g in goals if g.get("date_span")))
    return Classification(
        intents[0], model, 0, None, None, intents=intents, goals=tuple(goals), reply=reply,
        entities=tuple(dict.fromkeys(f["value"] for f in filters)),
        constraints=tuple(dict.fromkeys([*(f["evidence"] for f in filters), *periods])),
        periods=periods, metrics=tuple(g["metric"] for g in goals if g.get("metric")),
        relationships=tuple(g["relationship"] for g in goals if g.get("relationship")),
        provider=provider,
    )


class CapturedGateway:
    def __init__(self, value):
        self.value = value
        self.calls = 0

    def classify(self, text):
        self.calls += 1
        return self.value


def replay(text, value, access=None):
    gateway = CapturedGateway(value)
    turn = Conversation(gateway, access=access, clock=lambda: NOW).respond(text)
    semantic = turn.semantic
    if semantic is None:
        raise RuntimeError("Expected a semantic result for this evaluation.")
    plan = compile_semantic_plan(semantic)
    return dict(conversation_status=turn.status, semantic_status=semantic.status,
                input_proposals=list(value.goals), goal_results=[asdict(g) | {
                    "planner_ready": g.planner_ready, "runtime_capability": g.runtime_capability,
                } for g in semantic.resolved_goals],
                semantic_periods=[asdict(p) for p in semantic.periods],
                semantic_unresolved_periods=list(semantic.unresolved_periods),
                plan_status=plan.status, plan_issues=list(plan.issues),
                plan_step_types=[type(step.request).__name__ for step in plan.steps],
                gateway_replay_calls=gateway.calls,
                grounding_requests=access.requests if access is not None else [])


def captures(previous):
    fresh = {row["case_id"]: json.loads(row["responses"][0]["content"])
             for row in map(json.loads, (OUT / "package13-fresh.jsonl")
                            .read_text(encoding="utf-8-sig").splitlines())}
    rows = []
    for row in previous["captures"]:
        arm, case = row["arm"], row["case_id"]
        item = {k: row[k] for k in ("arm", "case_id", "model", "model_evidence",
                                  "raw_semantics", "parser", "category")}
        item["text"] = CASES[case]["text"]
        if row["parser"] != "accepted":
            item["eligibility"] = "parser_rejected"
        elif not row["normalized_goals"] and arm != "fresh":
            item["eligibility"] = "historical_dialogue_unobservable"
        else:
            envelope = fresh[case] if arm == "fresh" else {}
            value = classification(row["normalized_goals"], row["model"],
                                   "groq" if arm == "fresh" else "ollama", envelope)
            item["eligibility"] = ("analytical" if value.goals else "observable_no_goals")
            item.update(replay(item["text"], value))
            if arm == "baseline" and case == "include_exclude":
                item["fixture_diagnostic"] = replay(item["text"], value, GroundingFixture())
        rows.append(item)
    return rows


def controls(previous):
    lookup = {row["id"]: row for row in previous["controls"]}
    results = []

    def run(name, text, goals, expected, issue=None, expected_plan=None, fixture=False, check=None):
        goals = [dict(scope="operational", dataset=POSTINGS, goal_span=text,
                      operation="count") | g for g in goals]
        goals = [g | {"intent": INTENTS[g["operation"]]} for g in goals]
        result = replay(text, classification(goals, "offline-control", "offline", {}),
                        GroundingFixture() if fixture else None)
        assert result["semantic_status"] == expected, (name, result)
        if issue:
            goal_results = result["goal_results"]
            assert isinstance(goal_results, list), (name, result)
            assert issue in [g["issue"] for g in goal_results if isinstance(g, dict)], (name, result)
        if expected_plan:
            assert result["plan_status"] == expected_plan, (name, result)
        if check:
            assert check(result), (name, result)
        results.append(dict(id=name, expected_status=expected, expected_issue=issue,
                            expected_plan=expected_plan, text=text, fixture=fixture, **result))

    def window(start, end):
        return lambda result: len(result["semantic_periods"]) == 1 and tuple(
            str(result["semantic_periods"][0][k]) if result["semantic_periods"][0][k] is not None else None
            for k in ("start", "end_exclusive")) == (start, end)

    def prior(name, text, expected, issue=None, expected_plan=None, check=None):
        run(name, text, lookup[name]["input"]["goals"], expected, issue, expected_plan, check=check)

    expected_year = window("2024-01-01", "2025-01-01")
    prior("group_period_pair", "Group postings by job field in 2024.", "ready", expected_plan="ready",
          check=expected_year)
    prior("rank_period_pair", "Group postings by job field in 2024.", "semantic_failure",
          "incompatible_intent_operation")
    run("complete_rank", "Rank top 5 job fields in 2024.", [
        {"operation": "rank", "keys": ["job_field"], "rank_by": "document_count",
         "limit": 5, "limit_span": "top 5", "date_field": "published_at", "date_span": "2024"}],
        "semantic_failure", "incompatible_intent_operation")
    prior("group_half_period", "Group postings by job field in 2024.", "needs_clarification", "date_unresolved")
    prior("reference_evidence", CASES["reference"]["text"], "ready", expected_plan="ready")
    prior("reference_missing_evidence", CASES["reference"]["text"], "semantic_failure", "invalid_source_scope")
    prior("select_unquoted_limit", "Count postings.", "semantic_failure", "unverified_limit")
    prior("two_goals", "Count postings and group by job field.", "ready", expected_plan="ready",
          check=lambda r: len(r["plan_step_types"]) == 2)
    for name, span, start, end in (
        ("year_count", "2024", "2024-01-01", "2025-01-01"),
        ("bilingual_month", "ژانویه ۲۰۲۴", "2024-01-01", "2024-02-01"),
        ("range", "March through May 2024", "2024-03-01", "2024-06-01"),
        ("open_interval", "after 2024", "2025-01-01", None),
    ):
        run(name, "Count postings " + span, [{"date_field": "published_at", "date_span": span}],
            "ready", expected_plan="ready", check=window(start, end))
    run("missing_period", "Count postings 2024.", [{"date_field": "published_at"}],
        "needs_clarification", "date_unresolved")
    run("protected_projection", "Select the protected identity column.", [
        {"operation": "select", "dataset": "student_outcomes_synthetic_iran_ce", "fields": ["person_id"]}],
        "unauthorized", "protected_identity")
    run("comparison_without_relationship", "Compare job postings.", [{"operation": "compare"}],
        "deferred", expected_plan="deferred")
    run("forecast", "Forecast job postings.", [{"operation": "forecast"}], "deferred", expected_plan="deferred")
    run("retrieve", "Find curriculum descriptions about algorithms.", [{"operation": "retrieve", "dataset": CATALOG}],
        "ready", check=lambda r: r["goal_results"][0]["retrieval_request"] is not None)
    run("select_limit", "Select 5 posting identifiers.", [
        {"operation": "select", "fields": ["posting_id"], "limit": 5, "limit_span": "5"}],
        "ready", expected_plan="ready", check=lambda r: r["goal_results"][0]["read"]["limit"] == 5)

    def skill(value, op="eq", evidence=None):
        return dict(field="skills", operator=op, value=value, evidence=evidence or value)

    for logic, text in (("and", "Count Python postings without Java."),
                        ("or", "Count Python postings or postings without Java.")):
        run("skill_" + logic, text,
            [{"logic": logic, "filters": [skill("Python"), skill("Java", "neq", "without Java")]}],
            "ready", fixture=True, expected_plan="ready",
            check=lambda r: r["goal_results"][0]["read"]["filters"][0]["logic"].value == logic
            and [condition["operator"].value for condition in
                 r["goal_results"][0]["read"]["filters"][0]["conditions"]] == ["eq", "neq"])
    run("bilingual_skill", "تعداد آگهی‌های پایتون", [{"filters": [skill("پایتون")]}],
        "ready", fixture=True, expected_plan="ready",
        check=lambda r: r["goal_results"][0]["entities"][0]["canonical"] == "python")
    run("unknown_skill", "Count postings with zzfixtureunknown.", [{"filters": [skill("zzfixtureunknown")]}],
        "needs_clarification", "entity_unresolved", fixture=True)
    run("ambiguous_course", "Count courses named Algorithms.", [
        {"dataset": CATALOG, "filters": [dict(field="course_name_en", operator="eq",
                                              value="Algorithms", evidence="Algorithms")]}],
        "needs_clarification", "entity_unresolved", fixture=True)
    run("wrong_relationship_endpoint", "Connect postings to course evidence.", [
        {"operation": "relationship", "relationship": "course_witness"}],
        "invalid_request", "relationship_not_applicable")
    run("wrong_classification", "Count real postings.", [{"classification": "real"}],
        "semantic_failure", "invalid_source_scope")
    run("missing_exclusion_without", "Count postings without Java.", [{}],
        "needs_clarification")
    run("missing_exclusion_exclude", "Count postings but exclude Java.", [{}],
        "ready", expected_plan="ready")
    for label, span, outcome, issue in (
        ("growth_ordered", "January 2024 and February 2024", "deferred", None),
        ("growth_reversed", "February 2024 and January 2024", "needs_clarification", "missing_metric_period"),
    ):
        run(label, "Compare Python demand growth in " + span, [
            {"operation": "metric", "metric": "demand_growth", "date_field": "published_at",
             "date_span": span, "filters": [skill("Python")]}], outcome, issue, fixture=True,
            expected_plan="ready" if not issue else None,
            check=(lambda r: len(r["semantic_periods"]) == 2) if not issue else None)
    run("course_relationship", CASES["relationship"]["text"], [
        {"operation": "relationship", "dataset": CATALOG, "relationship": "course_witness"}],
        "deferred", expected_plan="ready",
        check=lambda r: len(r["goal_results"][0]["relationship_keys"]) == 2)
    count = classification([dict(operation="count", intent="count", scope="operational",
                                 dataset=POSTINGS, goal_span="Count postings.")],
                           "offline-control", "offline", {})
    executor = SemanticExecution(FixtureAccess())
    turn = Conversation(CapturedGateway(count), clock=lambda: NOW).respond("Count postings.")
    if turn.semantic is None:
        raise RuntimeError("Expected a semantic result for this evaluation.")
    outcome = executor.execute(turn.semantic)
    assert outcome.status == "success" and outcome.complete and len(outcome.steps) == 1
    assert outcome.steps[0].read.data["total_documents"] == 1
    blocked = replace(turn.semantic, status="unauthorized")
    denied = SemanticExecution(GroundingFixture()).execute(blocked)
    assert denied.status == "unauthorized" and not denied.steps
    return results, {"positive": outcome.status, "blocked": denied.status, "fixture_only": True}


def encode(obj):
    return obj.value if isinstance(obj, Enum) else obj.isoformat()


if __name__ == "__main__":
    prior = json.loads((OUT / "package14-replay.json").read_text(encoding="utf-8"))
    rows = captures(prior)
    checked, execution = controls(prior)
    assert len(rows) == 48
    (OUT / "package15-replay.json").write_text(json.dumps(
        dict(model_calls=0, captures=rows, controls=checked, control_execution=execution),
        default=encode, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
