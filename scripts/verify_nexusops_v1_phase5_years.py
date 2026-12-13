"""Read-only parity check for publication-year counts against Elasticsearch."""
import argparse
import json

from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.analytical_access import AnalyticalAccess
from tools.computational_engine.service import read_publication_years
from tools.dataset_registry import get_operational_alias, get_operational_contract
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET


def verify(client, start, end):
    alias = get_operational_alias(MARKET)
    field_contract = get_operational_contract(MARKET)["fields"].get("published_at", {})
    if field_contract.get("type") != "date" or "filter" not in field_contract.get("roles", ()):
        raise RuntimeError("The registered published_at field is not a date filter.")
    mapping_before = client.indices.get_mapping(index=alias)
    if len(mapping_before) != 1:
        raise RuntimeError("The operational alias did not resolve to exactly one mapping target.")
    target, mapping = next(iter(mapping_before.items()))
    properties = mapping.get("mappings", {}).get("properties", {})
    if properties.get("published_at", {}).get("type") != "date":
        raise RuntimeError("The live published_at mapping is not date typed.")

    independent = client.search(
        index=alias, size=0, track_total_hits=True, allow_partial_search_results=False,
        query={"term": {"data_classification": "synthetic"}},
        aggs={
            "missing_publication_date": {"filter": {"bool": {"must_not": [
                {"exists": {"field": "published_at"}},
            ]}}},
            "requested_window": {"filter": {"range": {"published_at": {"gte": start, "lt": end}}},
                                 "aggs": {"years": {"date_histogram": {
                                     "field": "published_at", "calendar_interval": "year",
                                     "format": "yyyy-MM-dd", "min_doc_count": 0,
                                 }}}},
        },
    )
    if (independent.get("timed_out") or independent.get("terminated_early") or
            independent.get("_shards", {}).get("failed") or
            independent.get("hits", {}).get("total", {}).get("relation") != "eq"):
        raise RuntimeError("Independent Elasticsearch query returned incomplete evidence.")
    total = independent["hits"]["total"]["value"]
    aggs = independent["aggregations"]
    missing = aggs["missing_publication_date"]["doc_count"]
    window = aggs["requested_window"]
    expected = {bucket["key_as_string"][:4]: bucket["doc_count"]
                for bucket in window["years"]["buckets"]}
    window_total = window["doc_count"]

    observed = read_publication_years(AnalyticalAccess(ElasticsearchAdapter(client)), start, end)
    mapping_after = client.indices.get_mapping(index=alias)
    cases = {
        "live_mapping_is_date": properties.get("published_at", {}).get("type") == "date",
        "no_missing_publication_dates": missing == 0,
        "metric_computed": observed.get("status") == "computed",
        "year_counts_equal_independent_query": observed.get("result") == expected,
        "window_total_equal": observed.get("window_documents") == window_total,
        "all_population_total_equal": observed.get("population_documents") == total,
        "missing_count_equal": observed.get("missing_publication_date_documents") == missing,
        "mapping_stable_during_read": mapping_before == mapping_after,
    }
    return {
        "status": "passed" if all(cases.values()) else "failed", "cases": cases,
        "source": alias, "resolved_mapping_target": target, "classification": "synthetic",
        "window": {"start": start, "end_exclusive": end},
        "independent": {"population_documents": total, "missing_publication_date_documents": missing,
                        "window_documents": window_total, "year_counts": expected},
        "observed": {"status": observed.get("status"), "reason": observed.get("reason"),
                     "result": observed.get("result"),
                     "window_documents": observed.get("window_documents"),
                     "population_documents": observed.get("population_documents"),
                     "missing_publication_date_documents": observed.get("missing_publication_date_documents")},
        "mapping_stable": mapping_before == mapping_after,
        "operations": "read-only mapping and search requests",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docker-reader", required=True, help="Existing NexusOps MCP container")
    parser.add_argument("--start", required=True, help="Inclusive ISO date, YYYY-MM-DD")
    parser.add_argument("--end", required=True, help="Exclusive ISO date, YYYY-MM-DD")
    args = parser.parse_args()
    with _reader(args.docker_reader) as es:
        report = verify(es, args.start, args.end)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["status"] == "passed" else 1)
