"""Run frozen revised V1 semantic cases against the existing hybrid runtime."""
import argparse
import json
from pathlib import Path

from scripts.phase4a_model_evaluation import RuntimeGateway
from scripts.phase4a_stabilization_evaluation import project
from scripts.resume_phase4a import exclusive_run
from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.agent.conversation_session import ConversationSession
from tools.agent.llm_settings import LLMSettings, load_v1_fallback_settings
from tools.agent.model_failover import HybridModelGateway
from tools.agent.model_quota import QuotaSchedule
from tools.analytical_access import AnalyticalAccess
from tools.analytics_engine.models import FilterCondition
from tools.conversation import Conversation
from tools.conversation_gateway import ModelGateway
from tools.dataset_registry import get_operational_alias
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.semantic_relationships import CATALOG

CATALOG_COUNT = (CATALOG, "count", (), (), (), 25, 336)
CASES = (
    ("How many course records are in the national curriculum catalog?", (CATALOG_COUNT,)),
    ("Count synthetic job postings that list Python.", ((MARKET, "count", (), (), (("skills", "eq", "python"),), 25, 22029),)),
    ("دوره‌های فهرست ملی را بر اساس specialization گروه‌بندی کن.", ((CATALOG, "group", (), ("specialization",), (), 25, None),)),
    ("از national curriculum catalog حداکثر ۳ نام انگلیسی دوره نشان بده.", ((CATALOG, "select", ("course_name_en",), (), (), 3, None),)),
    ("Count synthetic job postings without SQL.", ((MARKET, "count", (), (), (("skills", "neq", "sql"),), 25, None),)),
    ("Count the national course catalog records, then count all synthetic job postings.",
     (CATALOG_COUNT, (MARKET, "count", (), (), (), 25, 100000))),
)


def classification(dataset):
    return "synthetic" if dataset == MARKET else "real"


def goal_matches(goal, expected):
    dataset, operation, fields, keys, filters, limit, _ = expected
    request = goal.read
    if not request or not all(isinstance(item, FilterCondition) for item in request.filters):
        return False
    actual_filters = tuple((item.field, item.operator.value, item.value) for item in request.filters)
    return (
        (request.dataset, request.operation, request.fields, request.keys, actual_filters, request.limit)
        == (dataset, operation, fields, keys, filters, limit)
        and goal.scope == "operational" and goal.classification == classification(dataset)
        and not (request.sort or goal.output_format or goal.metrics or goal.relationship or goal.periods)
    )


def verify_evidence(reader, result, expected):
    dataset, operation, fields, keys, _, limit, total = expected
    alias = get_operational_alias(dataset)
    if (result.status, result.dataset, result.operation, result.scope, result.classification, result.source) != (
        "success", dataset, operation, "operational", classification(dataset), alias
    ) or not result.trace_id:
        return False
    if operation == "count":
        if total is None:
            response = reader.search(index=alias, size=0, track_total_hits=True,
                                     query={"bool": {"must_not": [{"term": {"skills": "sql"}}]}})
            total = response["hits"]["total"]["value"]
        return result.complete and result.data.get("total_documents") == total
    if operation == "group":
        response = reader.search(index=alias, size=0, aggs={"groups": {"terms": {"field": keys[0], "size": 100}}})
        counts = {row["key"]: row["doc_count"] for row in response["aggregations"]["groups"]["buckets"]}
        return result.complete and {row["key"][0]: row["documents"] for row in result.data["buckets"]} == counts
    response = reader.search(index=alias, size=500, source=list(fields))
    values = {row["_source"].get(fields[0]) for row in response["hits"]["hits"]}
    records = result.data.get("records", [])
    return len(records) == limit and not result.complete and all(
        set(row) == set(fields) and row[fields[0]] in values for row in records
    )


def main(output, case_numbers):
    root = Path("reports/phase4-hybrid")
    primary = RuntimeGateway(LLMSettings("groq", "https://api.groq.com/openai/v1", "qwen/qwen3.8-27b", "", 40),
                             quota=QuotaSchedule(root / "groq-phase4-quota.json"))
    model = HybridModelGateway(primary, ModelGateway(load_v1_fallback_settings()))
    rows = []
    with exclusive_run(root / "groq-phase4.lock"), _reader("nexusops-local-mcp-1") as transport:
        access = AnalyticalAccess(ElasticsearchAdapter(transport))
        with output.open("x", encoding="utf-8") as evidence:
            for index, (question, expected) in enumerate(CASES, 1):
                if case_numbers and index not in case_numbers:
                    continue
                reply = ConversationSession(Conversation(model, access)).respond(question)
                turn = reply.turn
                semantic = turn.semantic
                if semantic is None:
                    raise RuntimeError("Expected a semantic result for this evaluation.")
                goals = semantic.resolved_goals
                expected_intents = sorted({"count" if item[1] == "count" else "analysis" for item in expected})
                actual_intents = sorted(semantic.intents)
                checks = [goal_matches(goal, want) for goal, want in zip(goals, expected)]
                evidence_checks = [verify_evidence(transport, step.read, want) for step, want in
                                   zip(reply.execution.steps if reply.execution else (), expected)]
                exact = len(goals) == len(expected) and all(checks) and expected_intents == actual_intents
                if turn.status in {"infrastructure_failure", "backend_failure"}:
                    result = "INFRASTRUCTURE_BLOCKED"
                elif exact and len(evidence_checks) == len(expected) and all(evidence_checks):
                    result = "PASS"
                else:
                    result = "FAIL"
                row = dict(id=f"S{index}", question=question, expected=expected, observed=[project(g) for g in goals],
                           intent_expected=expected_intents, intent_actual=actual_intents, exact_semantic=exact,
                           goal_matches=checks, evidence_checks=evidence_checks, turn_status=turn.status,
                           result=result, routing=list(model.last_attempts))
                rows.append(row)
                evidence.write(json.dumps(row, ensure_ascii=False) + "\n")
                evidence.flush()
                print(row["id"], result, turn.status, flush=True)
    return all(row["result"] == "PASS" for row in rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--case", type=int, action="append", choices=range(1, len(CASES) + 1))
    args = parser.parse_args()
    raise SystemExit(0 if main(args.output, args.case) else 1)
