"""Rank documented Iranian national-curriculum gaps against pooled market demand."""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable

from tools.computational_engine.skill_ids import canonical
from tools.dataset_registry import get_dataset_index
from tools.unified_market_analytics import collect_market_skill_metrics


METHOD = (
    "gap_percentage_points = pooled_market_frequency_share_pct - "
    "national_course_documentation_coverage_pct. Market frequency is pooled "
    "across all registered real and synthetic sources. Course coverage counts "
    "national course records with approved, source-quoted skill evidence. "
    "A missing evidence relation does not prove that the course lacks the topic."
)


def calculate_national_curriculum_gaps(
    market_rows: list[dict[str, Any]],
    course_rows: Iterable[dict[str, Any]],
    evidence_rows: Iterable[dict[str, Any]],
    *,
    limit: int = 10,
) -> list[dict[str, Any]]:
    """Pure calculation for testing and live tool use."""
    limit = max(1, min(50, int(limit)))
    course_keys: set[tuple[str, str]] = set()
    for row in course_rows:
        if row.get("record_type") != "course_membership":
            continue
        program_id = str(row.get("program_id") or "").strip()
        course_id = str(row.get("course_id") or "").strip()
        if not program_id or not course_id:
            continue
        key = (program_id, course_id)
        course_keys.add(key)

    if not course_keys:
        raise ValueError("The national curriculum index contains no course-membership records.")

    covered_courses: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for row in evidence_rows:
        if row.get("review_status") != "approved":
            continue
        if row.get("term_status") not in {"verified", "undated", "explicit_textual_mention"}:
            continue
        if not str(row.get("source_phrase") or "").strip():
            continue
        key = (str(row.get("program_id") or "").strip(), str(row.get("course_id") or "").strip())
        if key not in course_keys:
            continue
        skill = canonical(str(row.get("skill_id") or ""))
        if skill:
            covered_courses[skill].add(key)

    total_frequency = sum(
        max(0.0, float(row.get("total_frequency") or 0))
        for row in market_rows
    )
    if total_frequency <= 0:
        raise ValueError("The pooled market inputs contain no usable skill frequency.")

    result = []
    for market in market_rows:
        skill_name = str(market.get("skill") or "").strip()
        skill = canonical(skill_name)
        if not skill:
            continue
        frequency = max(0.0, float(market.get("total_frequency") or 0))
        market_share = 100.0 * frequency / total_frequency
        supporting_courses = covered_courses.get(skill, set())
        coverage = 100.0 * len(supporting_courses) / len(course_keys)
        gap = market_share - coverage
        result.append({
            "skill": skill_name,
            "ranked_skill": skill_name,
            "market_frequency_share_pct": round(market_share, 4),
            "course_documentation_coverage_pct": round(coverage, 4),
            "average_demand_score": market.get("average_demand_score"),
            "course_coverage": round(coverage, 4),
            "market_demand": round(market_share, 4),
            "market_gap": round(gap, 4),
            "national_courses_with_evidence": len(supporting_courses),
            "national_course_count": len(course_keys),
            "market_total_frequency": round(frequency, 2),
            "market_record_count": int(market.get("record_count") or 0),
            "evidence_status": "documented" if supporting_courses else "no_approved_relation_found",
        })

    result.sort(key=lambda row: (
        -row["market_gap"], -row["market_frequency_share_pct"], row["skill"].casefold()
    ))
    for position, row in enumerate(result[:limit], 1):
        row["rank"] = position
    return result[:limit]


def get_top_national_curriculum_gaps(
    limit: int = 10,
    *,
    client: Any | None = None,
) -> dict[str, Any]:
    """Calculate one gap ranking using the national catalog and pooled market inputs."""
    from config import get_elasticsearch_client
    from elasticsearch.helpers import scan

    owns_client = client is None
    if client is None:
        client = get_elasticsearch_client()
    national_index = get_dataset_index("national_curriculum_catalog", "real")
    evidence_index = get_dataset_index("course_skill_evidence", "real")
    try:
        market_rows, market_sources = collect_market_skill_metrics(client)

        def read(index: str, query: dict, fields: list[str]):
            for hit in scan(
                client,
                index=index,
                query={"query": query, "_source": fields},
                allow_partial_search_results=False,
            ):
                row = hit.get("_source") or {}
                if isinstance(row, dict):
                    yield row

        courses = list(read(
            national_index,
            {"term": {"record_type": "course_membership"}},
            ["record_type", "program_id", "course_id", "course_name", "course_name_fa"],
        ))
        evidence = list(read(
            evidence_index,
            {"bool": {"filter": [
                {"term": {"review_status": "approved"}},
                {"exists": {"field": "source_phrase"}},
            ]}},
            ["program_id", "course_id", "skill_id", "source_phrase", "term_status", "review_status"],
        ))
        rows = calculate_national_curriculum_gaps(market_rows, courses, evidence, limit=limit)
        return {
            "analysis": "national_curriculum_market_gaps",
            "ranking_unit": "skill",
            "ranking_metric": "market_gap_percentage_points",
            "method": METHOD,
            "limit": max(1, min(50, int(limit))),
            "national_course_count": len({
                (str(row.get("program_id") or "").strip(), str(row.get("course_id") or "").strip())
                for row in courses
                if row.get("record_type") == "course_membership"
                and row.get("program_id") and row.get("course_id")
            }),
            "results": rows,
            "source_details": [
                *market_sources,
                {"source": "national_curriculum_catalog", "source_name": "Iranian national computer-engineering curriculum catalog",
                 "classification": "real", "record_grain": "course_membership", "records_read": len(courses)},
                {"source": "course_skill_evidence", "source_name": "Approved national course-skill evidence",
                 "classification": "real", "record_grain": "course_skill_evidence", "records_read": len(evidence)},
            ],
            "limitations": [
                "A missing approved course-skill relation does not prove that the topic is absent from the syllabus.",
                "The gap is a documented-coverage priority indicator, not a measure of student mastery or learning outcomes.",
            ],
        }
    finally:
        if owns_client:
            client.close()
