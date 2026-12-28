"""Read-only Package 2.3 parity through the existing development reader."""
import argparse
from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.agent.llm_settings import LLMSettings
from tools.agent.semantic_execution import SemanticExecution
from tools.analytical_access import AnalyticalAccess
from tools.conversation import Conversation
from tools.conversation_gateway import ModelGateway
from tools.dataset_registry import get_operational_alias, get_operational_contract
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET


class CountingReader:
    def __init__(self, client, calls):
        self.client, self.calls = client, calls

    def options(self, **kwargs):
        return CountingReader(self.client.options(**kwargs), self.calls)

    def search(self, **kwargs):
        self.calls["typed_search"] += 1
        return self.client.search(**kwargs)


class CapturedProposal(ModelGateway):
    """Use production proposal decoding without a provider request."""

    def __init__(self, body):
        super().__init__(LLMSettings("ollama", "http://offline.invalid/v1", "qwen3:8b", "", 1))
        self.body = body

    def _send(self, url, payload):
        return json.dumps({"model": "qwen3:8b", "message": {"content": json.dumps(self.body)}}).encode()


def run_case(access, text, operation, **slots):
    goal = dict(operation=operation, dataset=MARKET, scope="operational", goal_span=text, **slots)
    gateway = CapturedProposal(dict(dialogue_acts=[], goals=[goal], reply=None))
    turn = Conversation(gateway, access).respond(text)
    semantic = turn.semantic
    if semantic is None:
        raise RuntimeError("Expected a semantic result for this evaluation.")
    assert semantic.resolved_goals[0].operation == operation
    outcome = SemanticExecution(access).execute(semantic)
    if outcome.status != "success" or not outcome.complete or len(outcome.steps) != 1:
        step = outcome.steps[0].read if outcome.steps else None
        return {"complete": False, "status": outcome.status, "issues": list(outcome.issues),
                "backend_code": (step.error or {}).get("code") if step else None,
                "requests": outcome.requests}
    read = outcome.steps[0].read
    return {"complete": True, "status": outcome.status, "operation": read.operation, "source": read.source,
            "classification": read.classification, "scope": read.scope, "requests": outcome.requests,
            "trace_id": read.trace_id, "provenance": read.provenance, "data": read.data}


def search(client, calls, alias, filters, **aggs):
    calls["independent_search"] += 1
    body = client.search(index=alias, size=0, track_total_hits=True, allow_partial_search_results=False,
                         query={"bool": {"filter": filters}}, **({"aggs": aggs} if aggs else {}))
    if hasattr(body, "body"):
        body = body.body
    if body.get("timed_out") or body.get("terminated_early") or body["_shards"]["failed"]:
        raise RuntimeError("Independent read incomplete")
    assert body["hits"]["total"]["relation"] == "eq"
    return body


def independent_groups(client, calls, alias, filters):
    raw = search(client, calls, alias, filters,
                 by_field={"terms": {"field": "job_field", "size": 500, "order": {"_key": "asc"},
                                     "show_term_doc_count_error": True}},
                 missing={"missing": {"field": "job_field"}})
    agg = raw["aggregations"]["by_field"]
    assert agg["sum_other_doc_count"] == 0 and agg["doc_count_error_upper_bound"] == 0
    assert all(bucket["doc_count_error_upper_bound"] == 0 for bucket in agg["buckets"])
    groups = [(b["key"], b["doc_count"]) for b in agg["buckets"]]
    missing = raw["aggregations"]["missing"]["doc_count"]
    if missing:
        groups.insert(0, (None, missing))
    total = raw["hits"]["total"]["value"]
    assert total > 0 and sum(count for _, count in groups) == total
    return groups, total


def alias_backings(client, calls, name):
    calls["alias_metadata"] += 1
    result = client.indices.get_alias(name=name)
    return sorted(result.body if hasattr(result, "body") else result)


def verify(client):
    calls = Counter()
    access = AnalyticalAccess(ElasticsearchAdapter(CountingReader(client, calls)))
    alias = get_operational_alias(MARKET)
    backings = alias_backings(client, calls, alias)
    assert len(backings) == 1
    base = [{"term": {"data_classification": "synthetic"}}]
    dates = base + [{"range": {"published_at": {"gte": "2024-01-01", "lt": "2025-01-01"}}}]
    ranking = dict(keys=["job_field"], rank_by="document_count", limit=3, order="desc")
    cases = {}
    groups, total = independent_groups(client, calls, alias, base)
    by_year, year_total = independent_groups(client, calls, alias, dates)
    for name, text, operation, slots, expected, population in (
        ("rank", "Rank the top 3 job fields by posting count.", "rank",
         ranking, sorted(groups, key=lambda bucket: -bucket[1])[:3], total),
        ("dated_rank", "Rank the top 3 job fields by posting count in 2024.", "rank",
         ranking | {"date_field": "published_at", "date_span": "2024"},
         sorted(by_year, key=lambda bucket: -bucket[1])[:3], year_total),
        ("dated_group", "Group up to 25 job fields by posting count in 2024.", "group",
         {"keys": ["job_field"], "limit": 25, "date_field": "published_at", "date_span": "2024"},
         by_year[:25], year_total),
    ):
        result = run_case(access, text, operation, **slots)
        data = result.pop("data", {})
        rows = [(bucket["key"][0], bucket["documents"]) for bucket in data.get("buckets", [])]
        cases[name] = {**result, "observed": rows, "independent": expected,
                       "population": data.get("total_documents"), "independent_population": population,
                       "matched": (result["complete"] and rows == expected and
                                   data.get("total_documents") == population)}
    contract = get_operational_contract(MARKET)
    skill = "python"
    filters = base + [{"term": {"skills": skill}}]
    if contract["physical_record_type_field"]:
        filters.append({"term": {contract["physical_record_type_field"]: "posting"}})
    expected_skill = search(client, calls, alias, filters)["hits"]["total"]["value"]
    metric = run_case(access, "Count synthetic postings mentioning Python.", "metric", metric="demand_count",
                      filters=[{"field": "skills", "operator": "eq", "value": "Python", "evidence": "Python"}])
    data = metric.pop("data", {})
    cases["demand_count"] = {**metric, "observed": data.get("result"), "independent": expected_skill,
                             "computation_id": data.get("computation_id"),
                             "metric_version": data.get("metric_version"),
                             "matched": metric["complete"] and data.get("result") == expected_skill}
    unchanged = alias_backings(client, calls, alias) == backings
    matched = unchanged and all(item["matched"] and
                                (item.get("source"), item.get("scope"), item.get("classification"))
                                == (alias, "operational", "synthetic") for item in cases.values())
    return {"passed": matched, "alias": alias, "backings": backings,
            "alias_unchanged": unchanged, "calls": dict(calls), "cases": cases, "model_calls": 0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", required=True, help="Existing authorized development reader container")
    args = parser.parse_args()
    with _reader(args.container) as client:
        report = verify(client)
    path = ROOT / "reports/phase4r-h1/package23-live.json"
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "cases"}, indent=2))
    raise SystemExit(0 if report["passed"] else 1)
