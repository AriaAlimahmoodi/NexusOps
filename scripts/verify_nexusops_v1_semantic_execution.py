"""Read-only planner/executor smoke check; no provider calls or data mutations."""
import argparse
import json
from pathlib import Path
from uuid import uuid4

from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.agent.semantic_execution import SemanticExecution
from tools.analytical_access import AnalyticalAccess, ReadRequest
from tools.analytics_engine.models import FilterCondition, FilterOperator
from tools.conversation_semantics import SemanticRequest, ValidatedGoal
from tools.dataset_registry import get_operational_alias
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
from tools.semantic_relationships import CATALOG


def verify(client):
    # Controlled typed inputs, not an LLM benchmark or a production prompt rule.
    catalog = ReadRequest(CATALOG, "count")
    postings = ReadRequest(IRAN_CE_POSTINGS_ID, "count",
                           filters=(FilterCondition("skills", FilterOperator.NEQ, "sql"),))
    goals = (ValidatedGoal("count", "count", CATALOG, "real", read=catalog, status="ready"),
             ValidatedGoal("count", "count", IRAN_CE_POSTINGS_ID, "synthetic", read=postings, status="ready"))
    semantic = SemanticRequest("1.0", uuid4().hex, uuid4().hex, "en", ("count",),
                               "ready", "operational", None, (), (), (), (), (), (),
                               resolved_goals=goals)
    result = SemanticExecution(AnalyticalAccess(ElasticsearchAdapter(client))).execute(semantic)
    if result.status != "success" or not result.complete or len(result.steps) != 2:
        raise RuntimeError(f"Semantic execution not complete: {result.status}, {result.issues}")

    results = []
    independent_filters = (
        {"bool": {"filter": [{"term": {"data_classification": "real"}}]}},
        {"bool": {"filter": [{"term": {"data_classification": "synthetic"}}],
                  "must_not": [{"term": {"skills": "sql"}}]}},
    )
    for step, goal, query in zip(result.steps, goals, independent_filters, strict=True):
        if goal.dataset is None:
            raise RuntimeError("Independent count requires a resolved dataset.")
        alias = get_operational_alias(goal.dataset)
        response = client.search(index=alias, query=query, size=0, track_total_hits=True,
                                 timeout="6s", allow_partial_search_results=False)
        if (response.get("timed_out") or response["_shards"]["failed"]
                or response["hits"]["total"]["relation"] != "eq"):
            raise RuntimeError("Independent count incomplete.")
        expected = response["hits"]["total"]["value"]
        observed = step.read.data["total_documents"]
        results.append(dict(dataset=goal.dataset, scope=step.read.scope,
                            classification=step.read.classification, source=step.read.source,
                            expected=expected, observed=observed, exact=(
                                expected == observed and step.read.source == alias
                                and step.read.classification == goal.classification),
                            trace_id=step.read.trace_id))
    return dict(status="passed" if all(r["exact"] for r in results) else "failed",
                execution_trace=result.trace_id, backend_requests=result.requests,
                independent_requests=len(results), cases=results)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docker-reader", help="Existing NexusOps MCP container")
    parser.add_argument("--output", type=Path, help="Optional new diagnostic JSON")
    args = parser.parse_args()
    if args.output and args.output.exists():
        parser.error("Output already exists; select a new path to preserve prior evidence.")
    with _reader(args.docker_reader) as client:
        report = verify(client)
    serialized = json.dumps(report, ensure_ascii=False, indent=2)
    print(serialized)
    if args.output:
        with args.output.open("x", encoding="utf-8") as out:
            out.write(serialized + "\n")
    raise SystemExit(0 if report["status"] == "passed" else 1)
