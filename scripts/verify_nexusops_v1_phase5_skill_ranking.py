"""Read-only exact ranking comparison against an independent terms aggregation."""
import argparse
import json

from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.analytical_access import AnalyticalAccess
from tools.computational_engine.service import read_skill_frequency_ranking
from tools.computational_engine.skill_ids import canonical
from tools.dataset_registry import get_operational_alias, get_operational_contract
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET


def verify(client, limit=10):
    alias = get_operational_alias(MARKET)
    field = get_operational_contract(MARKET)["fields"].get("skills", {})
    if field.get("type") != "keyword" or "group_by" not in field.get("roles", ()):
        raise RuntimeError("The registered skills field is not a keyword grouping field.")
    mapping_before = client.indices.get_mapping(index=alias)
    if len(mapping_before) != 1:
        raise RuntimeError("The operational alias did not resolve to exactly one mapping target.")
    target, mapping = next(iter(mapping_before.items()))
    properties = mapping.get("mappings", {}).get("properties", {})
    if properties.get("skills", {}).get("type") != "keyword":
        raise RuntimeError("The live skills mapping is not keyword typed.")

    independent = client.search(
        index=alias, size=0, track_total_hits=True, allow_partial_search_results=False,
        query={"term": {"data_classification": "synthetic"}},
        aggs={
            "missing_skills": {"filter": {"bool": {"must_not": [
                {"exists": {"field": "skills"}},
            ]}}},
            "skill_terms": {"terms": {
                "field": "skills", "size": 10000,
                "order": [{"_count": "desc"}, {"_key": "asc"}],
                "show_term_doc_count_error": True,
            }},
        },
    )
    if (independent.get("timed_out") or independent.get("terminated_early") or
            independent.get("_shards", {}).get("failed") or
            independent.get("hits", {}).get("total", {}).get("relation") != "eq"):
        raise RuntimeError("Independent Elasticsearch query returned incomplete evidence.")
    population = independent["hits"]["total"]["value"]
    aggs = independent["aggregations"]
    missing = aggs["missing_skills"]["doc_count"]
    terms = aggs["skill_terms"]
    buckets = terms.get("buckets", [])
    terms_complete = (
        terms.get("sum_other_doc_count") == 0
        and terms.get("doc_count_error_upper_bound") == 0
        and all(bucket.get("doc_count_error_upper_bound") == 0 for bucket in buckets)
    )
    canonical_values = all(isinstance(bucket.get("key"), str)
                           and canonical(bucket["key"]) == bucket["key"] for bucket in buckets)
    expected = [{"rank": rank, "skill_id": bucket["key"], "posting_count": bucket["doc_count"]}
                for rank, bucket in enumerate(
                    sorted(buckets, key=lambda bucket: (-bucket["doc_count"], bucket["key"]))[:limit], 1)]

    observed = read_skill_frequency_ranking(
        AnalyticalAccess(ElasticsearchAdapter(client)), limit=limit,
    )
    mapping_after = client.indices.get_mapping(index=alias)
    cases = {
        "live_mapping_is_keyword": properties.get("skills", {}).get("type") == "keyword",
        "typed_field_supports_grouping": "group_by" in field.get("roles", ()),
        "independent_terms_complete_and_exact": terms_complete,
        "indexed_skill_ids_are_canonical": canonical_values,
        "no_missing_skill_values": missing == 0,
        "typed_ranking_computed": observed.get("status") == "computed",
        "ranked_rows_match_independent_query": observed.get("result") == expected,
        "population_count_matches": observed.get("population_documents") == population,
        "missing_skill_count_matches": observed.get("missing_skill_documents") == missing,
        "mapping_stable_during_read": mapping_before == mapping_after,
    }
    return {
        "status": "passed" if all(cases.values()) else "failed", "cases": cases,
        "source": alias, "resolved_mapping_target": target, "classification": "synthetic",
        "requested_limit": limit, "population_documents": population,
        "missing_skill_documents": missing, "independent_bucket_count": len(buckets),
        "independent_terms": {"sum_other_doc_count": terms.get("sum_other_doc_count"),
                              "doc_count_error_upper_bound": terms.get("doc_count_error_upper_bound")},
        "expected": expected,
        "observed": {"status": observed.get("status"), "reason": observed.get("reason"),
                     "result": observed.get("result"), "trace_id": observed.get("trace_id")},
        "mapping_stable": mapping_before == mapping_after,
        "operations": "read-only mapping and search requests",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docker-reader", required=True, help="Existing NexusOps MCP container")
    parser.add_argument("--limit", type=int, default=10)
    args = parser.parse_args()
    with _reader(args.docker_reader) as es:
        report = verify(es, args.limit)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["status"] == "passed" else 1)
