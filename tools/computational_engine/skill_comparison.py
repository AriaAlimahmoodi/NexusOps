"""Comparable evidence summaries with explicit units and independent scopes."""

from collections import Counter
from collections.abc import Callable

from elasticsearch.helpers import scan

from tools.dataset_registry import get_operational_alias
from tools.semantic_relationships import CATALOG, EVIDENCE, PROGRAM_COURSE_KEY


def _share(count, total):
    return round(100 * count / total, 2) if total else None


def _market(client, skill, scope):
    from tools.dataset_registry import get_dataset_index

    index = get_dataset_index("job_postings", scope)
    response = client.search(
        index=index, size=0, track_total_hits=True,
        allow_partial_search_results=False,
        query={"term": {"data_classification": scope}},
        aggs={
            "matched": {"filter": {"term": {"skills": skill}}},
            "recorded": {"filter": {"exists": {"field": "skills"}}},
            "sources": {"terms": {"field": "source", "size": 20}},
        },
    )
    if response["timed_out"]:
        raise RuntimeError("Market query timed out.")
    total = response["hits"]["total"]["value"]
    aggregations = response["aggregations"]
    count = aggregations["matched"]["doc_count"]
    recorded = aggregations["recorded"]["doc_count"]
    sources = aggregations["sources"]
    return {
        "classification": scope, "index": index, "unit": "postings",
        "matching_count": count, "total_count": total,
        "share_pct": _share(count, total),
        "postings_with_recorded_skills": recorded,
        "share_of_recorded_pct": _share(count, recorded),
        "source_counts": {row["key"]: row["doc_count"] for row in sources["buckets"]},
        "source_counts_complete": (
            sources["sum_other_doc_count"] == 0
            and sources["doc_count_error_upper_bound"] == 0
            and sum(row["doc_count"] for row in sources["buckets"]) == total
        ),
    }


def _rows(client, index, query):
    return [
        hit["_source"] for hit in scan(
            client, index=index,
            query={"query": query, "_source": [
                "program_id", "course_id", "source_document",
            ]},
        )
    ]


def _key(row):
    return tuple(str(row.get(field) or "").strip()
                 for field in PROGRAM_COURSE_KEY)


def _curriculum(client, skill):
    catalog = get_operational_alias(CATALOG)
    evidence = get_operational_alias(EVIDENCE)
    courses = _rows(client, catalog, {"term": {"record_type": "course_membership"}})
    records = _rows(client, evidence, {"bool": {"filter": [
        {"term": {"skill_id": skill}},
        {"term": {"review_status": "approved"}},
        {"term": {"term_status": "explicit_textual_mention"}},
    ]}})
    keys = {_key(row) for row in courses}
    if not keys or len(keys) != len(courses) or any(not all(key) for key in keys):
        raise ValueError("National curriculum catalog keys are missing or duplicated.")
    matches = {_key(row) for row in records} & keys
    unmatched = {_key(row) for row in records} - keys
    by_document = Counter(document for _, document in {
        (_key(row), row.get("source_document") or "[missing]")
        for row in records if _key(row) in matches
    })
    return {
        "classification": "real", "catalog_index": catalog,
        "evidence_index": evidence, "unit": "program_course_pairs",
        "matching_count": len(matches), "total_count": len(keys),
        "share_pct": _share(len(matches), len(keys)),
        "unmatched_evidence_keys": len(unmatched),
        "evidence_documents": dict(by_document),
        "evidence_definition": "Approved explicit textual mentions only.",
    }


def compare_skill(client, skill_id, market_scope="both"):
    skill = skill_id.strip().lower()
    if not skill or len(skill) > 100:
        raise ValueError("Provide one canonical skill ID.")
    if market_scope not in {"real", "synthetic", "both"}:
        raise ValueError("Invalid market scope.")
    sections = {}
    unavailable = {}
    scopes = ("real", "synthetic") if market_scope == "both" else (market_scope,)
    readers: list[tuple[str, Callable[[], dict]]] = [
        (f"market_{scope}", lambda scope=scope: _market(client, skill, scope)) for scope in scopes
    ]
    # The reviewed national catalog is real. A synthetic-only request must
    # not mix this curriculum evidence into its scope.
    if market_scope != "synthetic":
        readers.append(("curriculum_real", lambda: _curriculum(client, skill)))
    else:
        unavailable["curriculum_synthetic"] = "No reviewed synthetic catalog is configured for this comparison."
    for name, read in readers:
        try:
            sections[name] = read()
        except Exception as exc:
            unavailable[name] = type(exc).__name__

    return {
        "status": ("partial" if unavailable else "success") if sections else "unavailable",
        "skill_id": skill, "sections": sections, "unavailable": unavailable,
        "limitations": [
            "Posting shares and program-course shares have different denominators.",
            "Documented mentions do not measure student proficiency or prove market alignment.",
        ],
    }
