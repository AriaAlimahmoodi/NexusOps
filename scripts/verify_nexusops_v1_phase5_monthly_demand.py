"""Read-only monthly metric parity check against direct Elasticsearch composite reads."""
import argparse
from datetime import date
from fractions import Fraction
import json

from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.analytical_access import AnalyticalAccess
from tools.computational_engine.monthly_demand import next_month, prepare_monthly_demand
from tools.computational_engine.service import read_monthly_demand
from tools.computational_engine.skill_ids import canonical
from tools.dataset_registry import get_operational_alias, get_operational_contract
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET


def _independent(client, skill_id, start, end):
    alias = get_operational_alias(MARKET)
    months = {}
    month = start
    while month <= end:
        months[month.isoformat()[:7]] = {"recorded": set(), "matching": set()}
        month = next_month(month)
    after = None
    window_documents = None
    population_documents = None
    grouped_documents = 0
    missing_dates = None
    missing_posting_ids = 0
    traces = 0
    for _ in range(59):
        composite = {
            "sources": [
                {"published_at": {"date_histogram": {
                    "field": "published_at", "calendar_interval": "month", "format": "yyyy-MM-dd",
                }}},
                {"posting_id": {"terms": {"field": "posting_id", "missing_bucket": True}}},
            ],
            "size": 500,
        }
        if after is not None:
            composite["after"] = {"published_at": after[0], "posting_id": after[1]}
        response = client.search(
            index=alias, size=0, track_total_hits=True, allow_partial_search_results=False,
            query={"term": {"data_classification": "synthetic"}},
            aggs={
                "missing_publication_date": {"filter": {"bool": {"must_not": [
                    {"exists": {"field": "published_at"}},
                ]}}},
                "month_window": {
                    "filter": {"range": {"published_at": {
                        "gte": start.isoformat(), "lt": next_month(end).isoformat(),
                    }}},
                    "aggs": {"groups": {"composite": composite, "aggs": {
                        "facets": {"filters": {"filters": {
                            "recorded": {"exists": {"field": "skills"}},
                            "matching": {"term": {"skills": skill_id}},
                        }}}
                    }}}
                },
            },
        )
        if (response.get("timed_out") or response.get("terminated_early") or
                response.get("_shards", {}).get("failed") or
                response.get("hits", {}).get("total", {}).get("relation") != "eq"):
            raise RuntimeError("Independent monthly query returned incomplete evidence.")
        aggs = response["aggregations"]
        current_population = response["hits"]["total"]["value"]
        current_missing = aggs["missing_publication_date"]["doc_count"]
        current_window = aggs["month_window"]["doc_count"]
        if missing_dates is None:
            missing_dates = current_missing
            window_documents = current_window
            population_documents = current_population
        elif (missing_dates != current_missing or window_documents != current_window or
              population_documents != current_population):
            raise RuntimeError("Independent population changed between composite pages.")
        groups = aggs["month_window"]["groups"]
        for bucket in groups["buckets"]:
            key = bucket["key"]
            month_name = key["published_at"][:7]
            posting_id = key["posting_id"]
            if month_name not in months:
                raise RuntimeError("A composite bucket escaped the requested month range.")
            if posting_id is None:
                missing_posting_ids += bucket["doc_count"]
                continue
            bucket_facets = bucket["facets"]["buckets"]
            if bucket_facets["recorded"]["doc_count"]:
                months[month_name]["recorded"].add(posting_id)
            if bucket_facets["matching"]["doc_count"]:
                months[month_name]["matching"].add(posting_id)
            grouped_documents += bucket["doc_count"]
        traces += 1
        next_after = groups.get("after_key")
        if next_after is None:
            break
        following = (next_after.get("published_at"), next_after.get("posting_id"))
        if (not all(isinstance(value, str) for value in following) or
                after is not None and following <= after):
            raise RuntimeError("Independent composite continuation did not advance.")
        after = following
    else:
        raise RuntimeError("Independent monthly composite exceeded the 59-page verifier bound.")

    if grouped_documents + missing_posting_ids != window_documents:
        raise RuntimeError("Independent buckets do not account for the complete monthly population.")
    rows = []
    scores = []
    frequency = set()
    for name, ids in months.items():
        recorded, matching = ids["recorded"], ids["matching"]
        if not matching <= recorded:
            raise RuntimeError("Independent matching IDs are not a subset of recorded IDs.")
        score = Fraction(100 * len(matching), len(recorded)) if recorded else None
        if score is not None:
            scores.append(score)
        frequency.update(matching)
        rows.append({"month": name, "numerator": len(matching), "denominator": len(recorded),
                     "demand_score": float(score) if score is not None else None})
    return {
        "months": rows, "computable_months": len(scores), "frequency": len(frequency),
        "average_demand_score": float(sum(scores) / len(scores)) if scores else None,
        "population_documents": population_documents,
        "window_documents": window_documents,
        "missing_publication_date_documents": missing_dates,
        "missing_posting_id_documents": missing_posting_ids,
        "composite_complete": True, "composite_pages": traces,
    }


def verify(client, skill, start, end):
    skill_id, _, _ = prepare_monthly_demand(skill, start, end)
    alias = get_operational_alias(MARKET)
    fields = get_operational_contract(MARKET)["fields"]
    mapping_before = client.indices.get_mapping(index=alias)
    if len(mapping_before) != 1:
        raise RuntimeError("The operational alias did not resolve to exactly one mapping target.")
    target, mapping = next(iter(mapping_before.items()))
    properties = mapping.get("mappings", {}).get("properties", {})
    mapping_check = {
        "posting_id": properties.get("posting_id", {}).get("type") == "keyword",
        "published_at": properties.get("published_at", {}).get("type") == "date",
        "skills": properties.get("skills", {}).get("type") == "keyword",
    }
    if not all(mapping_check.values()):
        raise RuntimeError("Live posting_id, published_at, or skills mapping differs from the metric contract.")
    if (fields.get("posting_id", {}).get("type") != "keyword" or
            fields.get("published_at", {}).get("type") != "date" or
            fields.get("skills", {}).get("type") != "keyword"):
        raise RuntimeError("Registered monthly source fields differ from the live mapping.")

    expected = _independent(client, skill_id, start, end)
    observed = read_monthly_demand(AnalyticalAccess(ElasticsearchAdapter(client)),
                                   skill_id, start, end)
    mapping_after = client.indices.get_mapping(index=alias)
    expected_months = expected["months"]
    observed_months = observed.get("months")
    cases = {
        "registered_fields_match_live_mapping": all(mapping_check.values()),
        "no_missing_publication_dates": expected["missing_publication_date_documents"] == 0,
        "no_missing_posting_id_values": expected["missing_posting_id_documents"] == 0,
        "independent_composite_complete": expected["composite_complete"],
        "typed_monthly_result_computed": observed.get("status") == "computed",
        "monthly_counts_and_scores_match": observed_months == expected_months,
        "average_matches_unrounded_monthly_mean": (
            observed.get("average_demand_score") == expected["average_demand_score"]
        ),
        "distinct_matching_frequency_matches": observed.get("frequency") == expected["frequency"],
        "window_population_matches": observed.get("window_documents") == expected["window_documents"],
        "mapping_stable_during_read": mapping_before == mapping_after,
    }
    return {
        "status": "passed" if all(cases.values()) else "failed", "cases": cases,
        "source": alias, "resolved_mapping_target": target, "classification": "synthetic",
        "skill_id": skill_id, "start_month": start.isoformat()[:7], "end_month": end.isoformat()[:7],
        "independent": expected,
        "observed": {"status": observed.get("status"), "reason": observed.get("reason"),
                     "months": observed_months,
                     "average_demand_score": observed.get("average_demand_score"),
                     "frequency": observed.get("frequency"),
                     "window_documents": observed.get("window_documents"),
                     "read_requests": observed.get("evidence", {}).get("read_requests")},
        "mapping_stable": mapping_before == mapping_after,
        "operations": "read-only mapping and search requests",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docker-reader", required=True, help="Existing NexusOps MCP container")
    parser.add_argument("--skill", default="python")
    parser.add_argument("--start-month", default="2025-01")
    parser.add_argument("--end-month", default="2025-02", help="Inclusive final month")
    args = parser.parse_args()
    try:
        start = date.fromisoformat(args.start_month + "-01")
        end = date.fromisoformat(args.end_month + "-01")
    except ValueError:
        parser.error("Months must use YYYY-MM format.")
    with _reader(args.docker_reader) as es:
        report = verify(es, args.skill, start, end)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["status"] == "passed" else 1)
