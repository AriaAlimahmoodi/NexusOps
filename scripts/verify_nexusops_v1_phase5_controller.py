"""Verify Phase 5 metric controller results against independent live calculations."""
import argparse
from datetime import date

from scripts.verify_nexusops_v1_phase3 import _reader
from scripts.verify_nexusops_v1_phase5_market_curriculum import (
    _independent_calendar, _independent_skill_occurrences, _independent_top_pair, _snapshot,
    verify as verify_market_curriculum,
)
from scripts.verify_nexusops_v1_phase5_outcomes import verify as verify_outcomes
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.agent.semantic_execution import SemanticExecution
from tools.analytical_access import AnalyticalAccess, ReadRequest
from tools.analytics_engine.models import FilterCondition, FilterOperator as Op
from tools.conversation_semantics import GroundedEntity, Period, SemanticRequest, ValidatedGoal
from tools.dataset_registry import get_operational_alias, get_operational_contract
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.metric_registry import V1, get_metric
from tools.semantic_relationships import CATALOG, OUTCOMES


def metric_goal(name, dataset, filters=(), periods=(), entities=()):
    key = (name, V1)
    return ValidatedGoal(
        "analysis", "metric", dataset, get_operational_contract(dataset)["classification"],
        read=ReadRequest(dataset, "count", filters=filters, limit=25),
        entities=entities, metrics=(key,), periods=periods, status="deferred",
        metric_inputs=get_metric(*key).required_fields,
    )


def run(controller, goal, expected):
    request = SemanticRequest("1.0", "verification", goal.metrics[0][0], "en",
                              (goal.intent,), "deferred", "operational", None,
                              (), (), (), (), (), (), resolved_goals=(goal,))
    response = controller.execute(request)
    data = response.steps[0].read.data if response.steps else {}
    return {"passed": response.complete and data.get("result") == expected,
            "status": response.status, "requests": response.requests,
            "result": data.get("result"), "reason": data.get("reason")}


def verify(client):
    before = _snapshot(client)
    controller = SemanticExecution(AnalyticalAccess(ElasticsearchAdapter(client)))
    independent = verify_outcomes(client, "2024-12-31", "CSE-112", "2025")
    if not all(independent["cases"].values()):
        raise RuntimeError("Independent outcome checks failed.")
    observation_end = date(2025, 1, 1)
    cohort_start, cohort_end = date(2025, 1, 1), date(2026, 1, 1)
    course = independent["satisfaction"]
    course_filters = tuple(FilterCondition(field, Op.EQ, course[field])
                           for field in ("program_id", "course_id"))
    course_entities = tuple(GroundedEntity(condition.value, condition.value, OUTCOMES,
                                           condition.field, "independent-catalog-check")
                            for condition in course_filters)
    cases = {
        "distinct_people": run(controller, metric_goal(
            "distinct_people", OUTCOMES, (FilterCondition("observed_on", Op.LT, observation_end.isoformat()),),
            (Period(None, observation_end),)), independent["status"]["distinct_people"]),
        "mean_satisfaction_1_to_5": run(controller, metric_goal(
            "mean_satisfaction_1_to_5", OUTCOMES, course_filters, entities=course_entities),
            course["mean_satisfaction_1_to_5"]),
    }
    cohort = (FilterCondition("graduated_on", Op.GTE, cohort_start.isoformat()),
              FilterCondition("graduated_on", Op.LT, cohort_end.isoformat()))
    for name in ("employment", "employment_rate_pct_among_observed"):
        cases[name] = run(controller, metric_goal(name, OUTCOMES, cohort, (Period(cohort_start, cohort_end),)),
                          independent["employment"][name])
    alias = get_operational_alias(MARKET)
    _, pair = _independent_top_pair(client, alias)
    cases["top_pair"] = run(controller, metric_goal("top_pair", MARKET), pair)
    _, buckets, _, denominator = _independent_skill_occurrences(client, alias, "python")
    low = min(buckets, key=lambda bucket: (bucket["doc_count"], bucket["key"]))
    absent = next(f"acceptance-absent-{n}" for n in range(len(buckets) + 1)
                  if f"acceptance-absent-{n}" not in {bucket["key"] for bucket in buckets})
    for label, skill, count in (("low", low["key"], low["doc_count"]), ("absent", absent, 0)):
        cases[f"frequency_share:{label}"] = run(controller, metric_goal(
            "market_frequency_share", MARKET, (FilterCondition("skills", Op.EQ, skill),),
            entities=(GroundedEntity(skill, skill, MARKET, "skills", "independent-terms"),)),
            100 * (count / denominator))
        cases[f"frequency_share:{label}"]["skill"] = skill
    _, _, months = _independent_calendar(client, alias, "python", "2023-02", "2023-03")
    previous, current = (months[month]["share"] for month in ("2023-02", "2023-03"))
    expected_growth = 100 * ((current - previous) / previous)
    if expected_growth >= 0:
        raise RuntimeError("The live negative-growth scenario is no longer negative.")
    periods = (Period(date(2023, 2, 1), date(2023, 3, 1)), Period(date(2023, 3, 1), date(2023, 4, 1)))
    if any(period.start is None or period.end_exclusive is None for period in periods):
        raise RuntimeError("Expected bounded growth periods.")
    growth_filters = (FilterCondition("skills", Op.EQ, "python"), *(
        FilterCondition("published_at", op, day.isoformat())
        for period in periods for day, op in ((period.start, Op.GTE), (period.end_exclusive, Op.LT))
        if day is not None
    ))
    cases["negative_growth"] = run(controller, metric_goal(
        "demand_growth", MARKET, growth_filters, periods,
        (GroundedEntity("python", "python", MARKET, "skills", "independent-terms"),)),
        expected_growth)
    for label, course_id in (("partial", "NCE-MSC-ARTIFICIAL_INTELLIGENCE-P136"), ("complete", "CSE-104")):
        report = verify_market_curriculum(client, course_id=course_id)
        alignment = report["metric_results"]["documented_content_alignment"]
        expected = alignment["independent"]
        if report["status"] != "passed" or not (0 < expected < 100 if label == "partial" else expected == 100):
            raise RuntimeError(f"Independent {label} alignment scenario did not reconcile.")
        filters = tuple(FilterCondition(field, Op.EQ, alignment[field]) for field in ("program_id", "course_id"))
        entities = tuple(GroundedEntity(condition.value, condition.value, CATALOG,
                                        condition.field, "independent-catalog-check") for condition in filters)
        cases[f"alignment:{label}"] = run(controller, metric_goal(
            "documented_content_alignment", CATALOG, filters, entities=entities), expected)
    after = _snapshot(client)
    for dataset, snapshot in before.items():
        cases[f"baseline:{dataset}"] = {"passed": snapshot == after[dataset]
                                       and snapshot["matches_accepted_baseline"]}
    return cases


if __name__ == "__main__":
    import json

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docker-reader", required=True)
    args = parser.parse_args()
    with _reader(args.docker_reader) as client:
        cases = verify(client)
    print(json.dumps(cases, indent=2))
    raise SystemExit(0 if all(case["passed"] for case in cases.values()) else 1)
