"""Read-only Phase 5 parity checks for remaining market/curriculum metrics."""
import argparse
import hashlib
import json

from elasticsearch.helpers import scan

from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.analytical_access import AnalyticalAccess, ReadBudget
from tools.computational_engine.course_alignment import TITLE_PATTERNS
from tools.computational_engine.service import (
    read_demand_growth, read_documented_course_coverage,
    read_documented_market_curriculum_gap, read_market_frequency_share,
    read_peak_year,
)
from tools.computational_engine.skill_ids import canonical
from tools.dataset_registry import get_operational_alias
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.metric_registry import V1, get_metric
from tools.operational_chat_metrics import operational_report
from tools.persian_ui.market_chat import answer_scenario
from tools.relationship_access import RelationshipAccess
from tools.semantic_relationships import CATALOG, EVIDENCE, OUTCOMES, RULES


BASELINES = {
    CATALOG: ("curriculum_catalog_national_real",
              "nexusops_migration_c444b86baf04_a94a5a7f__idx__curriculum_catalog_national_real",
              "7767174561001c119f6b98d58c4c04819d4ed11619d5fc07df6eb76b764efc0f", 336),
    RULES: ("curriculum_program_rules_national_real",
            "nexusops_migration_c444b86baf04_a94a5a7f__idx__curriculum_program_rules_national_real",
            "8e929b7b462c636c9cb824baabc35518c8e1966413955d2c67eda4c948ef1c42", 2),
    EVIDENCE: ("course_skill_evidence_real", "course_skill_evidence_real__v_39d6d9e3f24d4589",
               "5fe886faf9045ec7df1c435c1ea05c4a6f3c509a2ab0d40a068be58a219528a3", 854),
    MARKET: ("job_postings_synthetic_iran_ce", "job_postings_synthetic_iran_ce__v_bde694fcf05847c4",
             "7510eb1a89c6cb2d41e5df8d610d9c6932ec489ed5e67fc689a0b225448d4ff6", 100000),
    OUTCOMES: ("student_outcomes_synthetic_iran_ce", "student_outcomes_synthetic_iran_ce__v_academic2_5ea3b438fc0a1fc8",
               "c4035481aa764e31975960423bbf67f896c07d110088e9a86aa4a6f7493b4a85", 629272),
}


def _exact(response):
    if (response.get("timed_out") or response.get("terminated_early") or
            response.get("_shards", {}).get("failed") or
            response.get("hits", {}).get("total", {}).get("relation") != "eq"):
        raise RuntimeError("An independent Elasticsearch read was incomplete.")
    return response["hits"]["total"]["value"]


def _snapshot(client):
    snapshot = {}
    for dataset, (alias, target, expected_hash, expected_count) in BASELINES.items():
        mapping = client.indices.get_mapping(index=alias)
        if len(mapping) != 1:
            raise RuntimeError(f"Alias {alias} did not resolve to exactly one target.")
        actual_target, body = next(iter(mapping.items()))
        properties = body.get("mappings", {}).get("properties", {})
        digest = hashlib.sha256(json.dumps(properties, sort_keys=True).encode()).hexdigest()
        count_response = client.search(index=alias, size=0, track_total_hits=True,
                                       allow_partial_search_results=False, query={"match_all": {}})
        count = _exact(count_response)
        snapshot[dataset] = {
            "alias": alias, "target": actual_target, "mapping_sha256": digest,
            "document_count": count,
            "matches_accepted_baseline": (actual_target == target and digest == expected_hash and
                                          count == expected_count),
            "baseline": {"target": target, "mapping_sha256": expected_hash,
                         "document_count": expected_count},
        }
    return snapshot


def _independent_calendar(client, alias, skill, previous_month, current_month):
    start = previous_month + "-01"
    year, month = map(int, current_month.split("-"))
    end = f"{year + (month == 12):04d}-{1 if month == 12 else month + 1:02d}-01"
    response = client.search(
        index=alias, size=0, track_total_hits=True, allow_partial_search_results=False,
        query={"term": {"data_classification": "synthetic"}},
        aggs={
            "missing_dates": {"filter": {"bool": {"must_not": [{"exists": {"field": "published_at"}}]}}},
            "months": {"filter": {"range": {"published_at": {"gte": start, "lt": end}}}, "aggs": {
                "by_month": {"date_histogram": {"field": "published_at", "calendar_interval": "month",
                                                 "format": "yyyy-MM-dd"}, "aggs": {
                    "matching": {"filter": {"term": {"skills": skill}}},
                }}
            }},
        },
    )
    population = _exact(response)
    aggs = response["aggregations"]
    missing = aggs["missing_dates"]["doc_count"]
    window = aggs["months"]
    buckets = window["by_month"]["buckets"]
    observed = {row["key_as_string"][:7]: (row["doc_count"], row["matching"]["doc_count"])
                for row in buckets}
    if sum(value[0] for value in observed.values()) != window["doc_count"]:
        raise RuntimeError("Independent month histogram did not reconcile to its window count.")
    shares = {}
    for month in (previous_month, current_month):
        total, matching = observed.get(month, (0, 0))
        shares[month] = {"all_postings": total, "matching_postings": matching,
                         "share": 100 * matching / total if total else None}
    if missing:
        raise RuntimeError(f"Operational postings have {missing} missing publication dates.")
    return population, window["doc_count"], shares


def _independent_skill_occurrences(client, alias, skill):
    response = client.search(
        index=alias, size=0, track_total_hits=True, allow_partial_search_results=False,
        query={"term": {"data_classification": "synthetic"}},
        aggs={"missing_skills": {"filter": {"bool": {"must_not": [{"exists": {"field": "skills"}}]}}},
              "skills": {"terms": {"field": "skills", "size": 10000,
                                      "order": [{"_key": "asc"}],
                                      "show_term_doc_count_error": True}}},
    )
    population = _exact(response)
    agg = response["aggregations"]["skills"]
    if response["aggregations"]["missing_skills"]["doc_count"]:
        raise RuntimeError("Operational postings have missing indexed skill values.")
    buckets = agg["buckets"]
    complete = (agg.get("sum_other_doc_count") == 0 and agg.get("doc_count_error_upper_bound") == 0 and
                all(bucket.get("doc_count_error_upper_bound", 0) == 0 for bucket in buckets))
    if not complete or any(canonical(row["key"]) != row["key"] for row in buckets):
        raise RuntimeError("Independent skill terms were incomplete or contained noncanonical keys.")
    denominator = sum(row["doc_count"] for row in buckets)
    numerator = next((row["doc_count"] for row in buckets if row["key"] == skill), 0)
    return population, buckets, numerator, denominator


def _independent_course_coverage(client, catalog_alias, evidence_alias, skill):
    catalog = client.search(
        index=catalog_alias, size=1000, track_total_hits=True, allow_partial_search_results=False,
        query={"term": {"record_type": "course_membership"}},
        _source=["program_id", "course_id"],
    )
    total = _exact(catalog)
    rows = catalog["hits"]["hits"]
    keys = [(row["_source"].get("program_id"), row["_source"].get("course_id")) for row in rows]
    if len(rows) != total or any(not all(key) for key in keys) or len(set(keys)) != len(keys):
        raise RuntimeError("National course membership keys were missing, duplicated, or truncated.")
    witnesses = client.search(
        index=evidence_alias, size=5000, track_total_hits=True, allow_partial_search_results=False,
        query={"bool": {"filter": [
            {"term": {"skill_id": skill}},
            {"term": {"review_status": "approved"}},
            {"term": {"term_status": "explicit_textual_mention"}},
        ]}},
        _source=["program_id", "course_id"],
    )
    witness_total = _exact(witnesses)
    evidence_keys = {(row["_source"].get("program_id"), row["_source"].get("course_id"))
                     for row in witnesses["hits"]["hits"]}
    if len(witnesses["hits"]["hits"]) != witness_total:
        raise RuntimeError("Approved skill witnesses exceeded the independent verification window.")
    matches = len(set(keys) & evidence_keys)
    return total, matches, witness_total


def _independent_top_pair(client, alias):
    response = client.search(
        index=alias, size=0, track_total_hits=True, allow_partial_search_results=False,
        query={"term": {"data_classification": "synthetic"}},
        aggs={"skills": {"terms": {"field": "skills", "size": 10000,
                                      "show_term_doc_count_error": True},
                       "aggs": {"cooccurring": {"terms": {"field": "skills", "size": 10000,
                                                               "show_term_doc_count_error": True}}}}},
    )
    population = _exact(response)
    skills = response["aggregations"]["skills"]
    if (skills.get("sum_other_doc_count") != 0 or skills.get("doc_count_error_upper_bound") != 0 or
            any(bucket.get("doc_count_error_upper_bound", 0) != 0 for bucket in skills["buckets"])):
        raise RuntimeError("Independent pair aggregation omitted or approximated skill buckets.")
    pairs = {}
    for left in skills["buckets"]:
        co = left["cooccurring"]
        if (co.get("sum_other_doc_count") != 0 or co.get("doc_count_error_upper_bound") != 0 or
                any(bucket.get("doc_count_error_upper_bound", 0) != 0 for bucket in co["buckets"])):
            raise RuntimeError("Independent co-occurrence buckets were incomplete or approximate.")
        for right in co["buckets"]:
            if left["key"] == right["key"]:
                continue
            pair = tuple(sorted((left["key"], right["key"])))
            previous = pairs.setdefault(pair, right["doc_count"])
            if previous != right["doc_count"]:
                raise RuntimeError("Nested skill co-occurrence counts disagree by direction.")
    if not pairs:
        return population, None
    pair, count = min(pairs.items(), key=lambda item: (-item[1], item[0]))
    return population, {"skills": list(pair), "posting_count": count}


def verify(client, previous_month="2025-01", current_month="2025-02", skill="python", course_id="CSE-101"):
    aliases_before = _snapshot(client)
    expected_aliases = {dataset: get_operational_alias(dataset) for dataset in BASELINES}
    for dataset, alias in expected_aliases.items():
        if aliases_before[dataset]["alias"] != alias:
            raise RuntimeError("The runtime alias differs from the semantic registry.")
    access = AnalyticalAccess(ElasticsearchAdapter(client))
    relations = RelationshipAccess(access)
    skill = canonical(skill)
    alias = expected_aliases[MARKET]

    independent_population, window_documents, shares = _independent_calendar(
        client, alias, skill, previous_month, current_month,
    )
    growth = read_demand_growth(access, skill, previous_month, current_month,
                                budget=ReadBudget())
    expected_growth = (100 * (shares[current_month]["share"] - shares[previous_month]["share"])
                       / shares[previous_month]["share"]
                       if shares[previous_month]["share"] not in (None, 0) and
                       shares[current_month]["share"] is not None else None)

    terms_population, terms, occurrence_num, occurrence_den = _independent_skill_occurrences(client, alias, skill)
    frequency_share = read_market_frequency_share(access, skill, budget=ReadBudget())
    expected_frequency_share = 100 * occurrence_num / occurrence_den if occurrence_den else None

    catalog_alias = expected_aliases[CATALOG]
    evidence_alias = expected_aliases[EVIDENCE]
    course_total, course_matches, witness_records = _independent_course_coverage(
        client, catalog_alias, evidence_alias, skill,
    )
    coverage = read_documented_course_coverage(relations, skill, budget=ReadBudget())
    expected_coverage = 100 * course_matches / course_total if course_total else None
    gap = read_documented_market_curriculum_gap(access, relations, skill)
    if expected_frequency_share is None or expected_coverage is None:
        raise ValueError("Independent gap comparison requires both component values.")
    expected_gap = expected_frequency_share - expected_coverage

    years_start, years_end = "2020-01-01", "2026-01-01"
    year_response = client.search(
        index=alias, size=0, track_total_hits=True, allow_partial_search_results=False,
        query={"term": {"data_classification": "synthetic"}},
        aggs={"years": {"date_histogram": {"field": "published_at", "calendar_interval": "year",
                                             "format": "yyyy-MM-dd",
                                             "min_doc_count": 0},
                         "aggs": {"year_window": {"filter": {"range": {
                             "published_at": {"gte": years_start, "lt": years_end}}}}}}},
    )
    year_population = _exact(year_response)
    year_counts = {row["key_as_string"][:4]: row["year_window"]["doc_count"]
                   for row in year_response["aggregations"]["years"]["buckets"]
                   if row["year_window"]["doc_count"] > 0}
    expected_peak = min((year for year, count in year_counts.items() if count == max(year_counts.values())),
                        default=None)
    peak = read_peak_year(access, years_start, years_end, budget=ReadBudget())

    independent_pair_population, independent_pair = _independent_top_pair(client, alias)
    legacy_pair = answer_scenario(client, "جفت مهارت پرتکرار")
    observed_pair = legacy_pair["evidence"].get("top_pair")

    # Existing course-alignment calculation is intentionally reused; exact
    # independent verification is limited to this course, whose documented
    # skills do not invoke the legacy title-pattern supplement.
    alignment_report = operational_report(client, course_id)
    alignment_rows = alignment_report.get("courses", [])
    if len(alignment_rows) != 1:
        raise RuntimeError("The selected course identity did not resolve uniquely.")
    alignment_row = alignment_rows[0]
    documented = set(alignment_row["content_alignment"]["postings_by_skill"])
    if documented & TITLE_PATTERNS.keys():
        raise RuntimeError("Select a course without title-pattern skills for this independent check.")
    course_key = {"bool": {"filter": [
        {"term": {"record_type": "course_membership"}},
        {"term": {"program_id": alignment_row["program_id"]}},
        {"term": {"course_id": alignment_row["course_id"]}},
    ]}}
    course_response = client.search(
        index=catalog_alias, size=10, track_total_hits=True, allow_partial_search_results=False,
        query=course_key, _source=["program_id", "course_id", "skills"],
    )
    if _exact(course_response) != 1:
        raise RuntimeError("Independent course key did not resolve to exactly one membership.")
    course_source = course_response["hits"]["hits"][0]["_source"]
    evidence_response = client.search(
        index=evidence_alias, size=1000, track_total_hits=True, allow_partial_search_results=False,
        query={"bool": {"filter": [
            {"term": {"program_id": alignment_row["program_id"]}},
            {"term": {"course_id": alignment_row["course_id"]}},
        ]}},
        _source=["skill_id", "term_status", "source_phrase", "review_status"],
    )
    evidence_count = _exact(evidence_response)
    if evidence_count != len(evidence_response["hits"]["hits"]):
        raise RuntimeError("Independent course evidence exceeded its verification window.")
    documented = {canonical(value) for value in (course_source.get("skills") or []) if value.strip()}
    for hit in evidence_response["hits"]["hits"]:
        row = hit["_source"]
        if (row.get("term_status") == "verified" or
                row.get("term_status") == "undated" and str(row.get("source_phrase") or "").strip() or
                row.get("review_status") == "approved" and
                row.get("term_status") == "explicit_textual_mention" and
                str(row.get("source_phrase") or "").strip()):
            documented.add(canonical(row["skill_id"]))
    batch = alignment_row["market_batch"]
    market_terms = client.search(
        index=alias, size=0, track_total_hits=True, allow_partial_search_results=False,
        query={"bool": {"filter": [{"term": {"data_classification": "synthetic"}},
                                    {"term": {"collection_batch": batch}}]}},
        aggs={"skills": {"terms": {"field": "skills", "size": 10000,
                                      "show_term_doc_count_error": True}}},
    )
    batch_docs = _exact(market_terms)
    skill_agg = market_terms["aggregations"]["skills"]
    if (skill_agg.get("sum_other_doc_count") != 0 or skill_agg.get("doc_count_error_upper_bound") != 0 or
            any(bucket.get("doc_count_error_upper_bound", 0) != 0 for bucket in skill_agg["buckets"])):
        raise RuntimeError("Independent content-alignment skill aggregation was incomplete.")
    batch_counts = {row["key"]: row["doc_count"] for row in skill_agg["buckets"]}
    independent_alignment = 100 * sum(batch_counts.get(item, 0) > 0 for item in documented) / len(documented)
    observed_alignment = alignment_row["content_alignment"]["result"]

    aliases_after = _snapshot(client)
    alias_cases = {
        dataset: before["matches_accepted_baseline"] and after["matches_accepted_baseline"] and
                 before["target"] == after["target"] and before["mapping_sha256"] == after["mapping_sha256"] and
                 before["document_count"] == after["document_count"]
        for dataset, (before, after) in ((key, (aliases_before[key], aliases_after[key]))
                                         for key in BASELINES)
    }
    metric_cases = {
        "demand_growth": (growth.get("status") == ("computed" if expected_growth is not None else "not_computable") and
                          (growth.get("result") is None if expected_growth is None else
                           abs(growth["result"] - expected_growth) < 1e-10)),
        "market_frequency_share": (frequency_share.get("status") ==
                                   ("computed" if expected_frequency_share is not None else "not_computable") and
                                   (frequency_share.get("result") is None if expected_frequency_share is None else
                                    abs(frequency_share["result"] - expected_frequency_share) < 1e-10)),
        "documented_course_coverage": (coverage.get("status") ==
                                       ("computed" if expected_coverage is not None else "not_computable") and
                                       (coverage.get("result") is None if expected_coverage is None else
                                        abs(coverage["result"] - expected_coverage) < 1e-10)),
        "documented_market_curriculum_gap": (gap.get("status") == "computed" and
                                               abs(gap["result"] - expected_gap) < 1e-10),
        "peak_year_and_earliest_tie_rule": (peak.get("status") == "computed" and
                                            peak.get("result") == expected_peak and
                                            peak.get("year_counts") == year_counts),
        "top_pair_legacy_vs_independent_nested_aggregation": observed_pair == independent_pair,
        "documented_content_alignment_legacy_vs_independent_terms":
            (abs(observed_alignment - independent_alignment) < 1e-10 and
             alignment_row["content_alignment"]["denominator"] == len(documented)),
    }
    cases = {**{f"baseline:{key}": value for key, value in alias_cases.items()}, **metric_cases}
    access.close()
    return {
        "status": "passed" if all(cases.values()) else "failed", "cases": cases,
        "metric_results": {
            "demand_growth": {"observed": growth.get("result"), "expected": expected_growth,
                              "months": shares, "population_documents": independent_population,
                              "window_documents": window_documents},
            "market_frequency_share": {"observed": frequency_share.get("result"),
                                       "expected": expected_frequency_share,
                                       "numerator": occurrence_num, "denominator": occurrence_den,
                                       "posting_documents": terms_population, "skill_buckets": len(terms)},
            "documented_course_coverage": {"observed": coverage.get("result"),
                                            "expected": expected_coverage,
                                            "matching_program_course_pairs": course_matches,
                                            "program_course_pairs": course_total,
                                            "approved_witness_records_for_skill": witness_records},
            "documented_market_curriculum_gap": {"observed": gap.get("result"),
                                                  "expected": expected_gap,
                                                  "market_classification": "synthetic",
                                                  "curriculum_classification": "real"},
            "peak_year": {"observed": peak.get("result"), "expected": expected_peak,
                          "year_counts": year_counts, "posting_documents": year_population},
            "top_pair": {"legacy_observed": observed_pair, "independent": independent_pair,
                         "population_documents": independent_pair_population},
            "documented_content_alignment": {"legacy_observed": observed_alignment,
                                              "independent": independent_alignment,
                                              "program_id": alignment_row["program_id"],
                                              "course_id": alignment_row["course_id"],
                                              "collection_batch": batch,
                                              "documented_skills": sorted(documented),
                                              "evidence_documents": evidence_count,
                                              "market_documents": batch_docs},
        },
        "baseline_before": aliases_before, "baseline_after": aliases_after,
        "operations": "read-only Elasticsearch searches, mappings, and scroll reads",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docker-reader", required=True, help="Existing NexusOps MCP container")
    parser.add_argument("--previous-month", default="2025-01")
    parser.add_argument("--current-month", default="2025-02")
    parser.add_argument("--skill", default="python")
    parser.add_argument("--course-id", default="CSE-101")
    args = parser.parse_args()
    with _reader(args.docker_reader) as client:
        report = verify(client, args.previous_month, args.current_month, args.skill, args.course_id)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if report["status"] == "passed" else 1)
