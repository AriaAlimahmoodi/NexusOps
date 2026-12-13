"""Read-only validation of retained skill-demand indicators against live Elasticsearch."""
import argparse
import json
import math

from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.analytical_access import AnalyticalAccess, ReadBudget
from tools.computational_engine.service import read_skill_metric
from tools.computational_engine.skill_ids import canonical
from tools.dataset_registry import get_operational_alias
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET


def verify(client, skill):
    label = canonical(skill)

    def count(*clauses):
        response = client.search(
            index=get_operational_alias(MARKET), size=0, track_total_hits=True,
            query={"bool": {"filter": [{"term": {"data_classification": "synthetic"}}, *clauses]}},
            timeout="6s", allow_partial_search_results=False,
        )
        if (response.get("timed_out") or response["_shards"]["failed"]
                or response["hits"]["total"]["relation"] != "eq"):
            raise RuntimeError("Independent read incomplete.")
        return response["hits"]["total"]["value"]

    total = count()
    recorded = count({"exists": {"field": "skills"}})
    matching = count({"term": {"skills": label}})
    expected = {
        "demand_count": matching,
        "demand_share": 100 * matching / total if total else None,
        "recorded_share": 100 * matching / recorded if recorded else None,
    }
    budget = ReadBudget()
    access = AnalyticalAccess(ElasticsearchAdapter(client))
    cases = []
    for name, value in expected.items():
        result = read_skill_metric(access, name, skill, budget=budget)
        observed = result["result"]
        exact = (observed is None if value is None else
                 observed is not None and math.isclose(observed, value, rel_tol=1e-12))
        passed = (exact and result["status"] == ("not_computable" if value is None else "computed")
                  and result.get("population_documents") == total
                  and result.get("recorded_documents") == recorded
                  and result.get("numerator") == matching)
        cases.append(dict(metric=name, expected=value, observed=observed, passed=passed,
                          status=result["status"], trace_id=result["evidence"].trace_id))
    return dict(status="passed" if all(case["passed"] for case in cases) else "failed",
                skill=label, classification="synthetic", source=get_operational_alias(MARKET),
                population=total, recorded=recorded, matching=matching,
                independent_requests=3, backend_requests=budget.requests, cases=cases)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docker-reader", help="Existing NexusOps MCP container")
    parser.add_argument("--skill", default="python")
    args = parser.parse_args()
    with _reader(args.docker_reader) as client:
        report = verify(client, args.skill)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["status"] == "passed" else 1)
