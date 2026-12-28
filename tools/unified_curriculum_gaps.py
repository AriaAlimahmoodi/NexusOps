"""Pool registered curriculum evidence and market demand into unique skill gaps.

Market observations from real and synthetic sources are combined by the shared
market calculator. Curriculum records are unioned across the registered course
catalog, national curriculum, reviewed evidence, and skill-mapping indexes.
Source classification is retained as provenance and never used as a filter.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import defaultdict
from typing import Any, Iterable

from tools.computational_engine.skill_ids import canonical
from tools.dataset_registry import get_dataset_index
from tools.unified_market_analytics import collect_market_skill_metrics


_COURSE_FIELDS = [
    "record_type", "program_id", "program_name", "program_name_fa", "major",
    "institution", "study_level", "level", "course_id", "course_name",
    "course_name_fa", "skills", "collection_batch", "source", "observed_at",
    "review_status",
]
_EVIDENCE_FIELDS = [
    "record_type", "program_id", "program_name", "major", "course_id",
    "course_name", "course_name_fa", "skill_id", "skill", "source_phrase",
    "review_status", "term_status", "collection_batch", "source",
]
_MAPPING_FIELDS = [
    "program_id", "major", "course_id", "course_name", "skill",
    "course_coverage", "collection_batch", "source",
]
_CURRICULUM_INPUTS = (
    ("curriculum_catalog", "synthetic", "catalog", _COURSE_FIELDS),
    ("curriculum_catalog", "real", "catalog", _COURSE_FIELDS),
    ("university_courses", "synthetic", "catalog", _COURSE_FIELDS),
    ("university_courses", "real", "catalog", _COURSE_FIELDS),
    ("national_curriculum_catalog", "real", "national_catalog", _COURSE_FIELDS),
    ("course_skill_evidence", "synthetic", "evidence", _EVIDENCE_FIELDS),
    ("course_skill_evidence", "real", "evidence", _EVIDENCE_FIELDS),
    ("skill_mapping", "synthetic", "mapping", _MAPPING_FIELDS),
    ("skill_mapping", "real", "mapping", _MAPPING_FIELDS),
)
_ALLOWED_TERM_STATUSES = {"verified", "undated", "explicit_textual_mention"}
_SOURCE_NAMES = {
    "curriculum_catalog": "Curriculum catalog",
    "university_courses": "University course catalog",
    "national_curriculum_catalog": "Iranian national curriculum catalog",
    "course_skill_evidence": "Course-skill evidence",
    "skill_mapping": "University-market skill mappings",
}


def _norm(value: Any) -> str:
    if value is None:
        return ""
    text = unicodedata.normalize("NFKC", str(value)).casefold()
    text = text.translate(str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک"}))
    text = text.replace("\u200c", " ").replace("\u200d", " ")
    return " ".join(re.sub(r"[_\-]+", " ", text).split())


def _skill_values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, (list, tuple, set)):
        values = []
        for item in value:
            if isinstance(item, str) and item.strip():
                values.append(item.strip())
            elif isinstance(item, dict):
                label = item.get("skill") or item.get("skill_id") or item.get("name")
                if isinstance(label, str) and label.strip():
                    values.append(label.strip())
        return values
    return []


def _approved_evidence(
    row: dict[str, Any],
    classification: str,
    *,
    require_quote: bool = False,
) -> bool:
    if "review_status" in row and row.get("review_status") != "approved":
        return False
    if classification == "real" and require_quote:
        if not str(row.get("source_phrase") or "").strip():
            return False
        term_status = row.get("term_status")
        if term_status is not None and term_status not in _ALLOWED_TERM_STATUSES:
            return False
    return True


def _course_identity(row: dict[str, Any], source_id: str) -> tuple[str, str, str] | None:
    course_id = _norm(row.get("course_id"))
    course_name = _norm(row.get("course_name_fa") or row.get("course_name"))
    program = _norm(row.get("program_id") or row.get("program_name_fa") or row.get("program_name"))
    if not course_id:
        return None
    if program:
        key = f"program:{program}|course:{course_id}"
    elif course_name:
        key = f"course:{course_id}|name:{course_name}"
    else:
        key = f"source:{source_id}|course:{course_id}"
    return key, course_id, course_name


def calculate_unified_curriculum_skill_gaps(
    market_rows: list[dict[str, Any]],
    course_rows: Iterable[dict[str, Any]],
    evidence_rows: Iterable[dict[str, Any]],
    mapping_rows: Iterable[dict[str, Any]],
    *,
    limit: int = 10,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """Calculate one skill-level ranking from pooled market and course evidence.

    `course_rows`, `evidence_rows`, and `mapping_rows` are tagged with
    `_nexusops_source_id` and `_nexusops_classification` by the collector.
    Duplicate representations of the same program/course or exact course ID
    and name are merged before coverage is calculated.
    """
    limit = max(1, min(50, int(limit)))
    courses: dict[str, dict[str, Any]] = {}
    pair_to_keys: dict[tuple[str, str], set[str]] = defaultdict(set)
    id_to_keys: dict[str, set[str]] = defaultdict(set)
    skills_by_course: dict[str, set[str]] = defaultdict(set)

    def upsert_course(row: dict[str, Any], source_id: str) -> str | None:
        identity = _course_identity(row, source_id)
        if identity is None:
            return None
        proposed, course_id, course_name = identity
        pair = (course_id, course_name)
        if proposed in courses:
            key = proposed
        elif len(pair_to_keys[pair]) == 1:
            key = next(iter(pair_to_keys[pair]))
        elif not row.get("program_id") and len(id_to_keys[course_id]) == 1:
            key = next(iter(id_to_keys[course_id]))
        else:
            key = proposed
        entry = courses.setdefault(key, {
            "course_id": str(row.get("course_id") or "").strip(),
            "course_name": str(row.get("course_name_fa") or row.get("course_name") or "").strip(),
            "program_id": str(row.get("program_id") or row.get("program_name_fa") or row.get("program_name") or "").strip() or None,
        })
        if not entry.get("course_name"):
            entry["course_name"] = str(row.get("course_name_fa") or row.get("course_name") or "").strip()
        pair_to_keys[pair].add(key)
        id_to_keys[course_id].add(key)
        return key

    for row in course_rows:
        source_id = str(row.get("_nexusops_source_id") or "curriculum")
        classification = str(row.get("_nexusops_classification") or "unspecified")
        if source_id == "national_curriculum_catalog" and row.get("record_type") != "course_membership":
            continue
        if not _approved_evidence(row, classification):
            continue
        key = upsert_course(row, source_id)
        if key is None:
            continue
        for label in _skill_values(row.get("skills")):
            normalized = canonical(label)
            if normalized:
                skills_by_course[key].add(normalized)

    def attach_relation(row: dict[str, Any], source_id: str, skill_label: Any) -> None:
        if not isinstance(skill_label, str) or not skill_label.strip():
            return
        key = upsert_course(row, source_id)
        if key is None:
            return
        skill = canonical(skill_label)
        if skill:
            skills_by_course[key].add(skill)

    for row in evidence_rows:
        source_id = str(row.get("_nexusops_source_id") or "course_skill_evidence")
        classification = str(row.get("_nexusops_classification") or "unspecified")
        if not _approved_evidence(row, classification, require_quote=True):
            continue
        attach_relation(row, source_id, row.get("skill_id") or row.get("skill"))

    for row in mapping_rows:
        source_id = str(row.get("_nexusops_source_id") or "skill_mapping")
        if "review_status" in row and row.get("review_status") != "approved":
            continue
        raw_coverage = row.get("course_coverage")
        if not isinstance(raw_coverage, (str, int, float)):
            continue
        try:
            coverage = float(raw_coverage)
        except (TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(coverage) or coverage <= 0:
            continue
        attach_relation(row, source_id, row.get("skill"))

    market_by_skill: dict[str, dict[str, Any]] = {}
    for market in market_rows:
        display = str(market.get("skill") or "").strip()
        skill = canonical(display)
        if not skill:
            continue
        try:
            frequency = max(0.0, float(market.get("total_frequency") or 0))
        except (TypeError, ValueError, OverflowError):
            frequency = 0.0
        bucket = market_by_skill.setdefault(skill, {
            "skill": display or skill,
            "total_frequency": 0.0,
        })
        bucket["total_frequency"] += frequency
    total_frequency = sum(item["total_frequency"] for item in market_by_skill.values())
    if total_frequency <= 0:
        raise ValueError("The pooled market inputs contain no usable skill frequency.")
    if not courses:
        raise ValueError("No registered curriculum course records were available.")

    course_count = len(courses)
    result = []
    for skill, market in market_by_skill.items():
        display = str(market.get("skill") or skill).strip()
        frequency = market["total_frequency"]
        market_share = 100.0 * frequency / total_frequency
        supporting = [key for key, skills in skills_by_course.items() if skill in skills]
        coverage = 100.0 * len(supporting) / course_count
        gap = market_share - coverage
        examples = sorted(
            ({"course_id": courses[key]["course_id"], "course_name": courses[key]["course_name"]}
             for key in supporting if courses[key].get("course_id")),
            key=lambda item: (item["course_name"].casefold(), item["course_id"].casefold()),
        )
        result.append({
            "skill": display,
            "market_frequency_share_pct": round(market_share, 4),
            "course_documentation_coverage_pct": round(coverage, 4),
            "courses_with_skill": len(supporting),
            "course_count": course_count,
            "market_gap_percentage_points": round(gap, 4),
            "evidence_status": "documented" if supporting else "no_documented_relation_found",
            "representative_course_id": examples[0]["course_id"] if examples else None,
            "representative_course_name": examples[0]["course_name"] if examples else None,
        })

    result.sort(key=lambda row: (
        -row["market_gap_percentage_points"],
        -row["market_frequency_share_pct"],
        row["skill"].casefold(),
    ))
    for rank, row in enumerate(result[:limit], 1):
        row["rank"] = rank
    return result[:limit], {
        "distinct_curriculum_courses": course_count,
        "distinct_market_skills": len(market_by_skill),
        "returned_skills": min(limit, len(result)),
    }


def get_unified_curriculum_skill_gaps(
    limit: int = 10,
    *,
    client: Any | None = None,
) -> dict[str, Any]:
    """Collect registered curriculum sources and pooled market data for one ranking."""
    from elasticsearch.helpers import scan

    limit = max(1, min(50, int(limit)))
    owns_client = client is None
    if client is None:
        from config import get_elasticsearch_client

        client = get_elasticsearch_client()

    course_rows: list[dict[str, Any]] = []
    evidence_rows: list[dict[str, Any]] = []
    mapping_rows: list[dict[str, Any]] = []
    source_details: list[dict[str, Any]] = []
    seen_indices: set[str] = set()
    read_errors: list[str] = []
    try:
        market_rows, market_sources = collect_market_skill_metrics(client)
        for dataset_id, classification, role, fields in _CURRICULUM_INPUTS:
            try:
                index = get_dataset_index(dataset_id, classification)
            except ValueError:
                continue
            source_id = f"{dataset_id}_{classification}"
            if index in seen_indices:
                continue
            seen_indices.add(index)
            detail = {
                "source": source_id,
                "source_name": _SOURCE_NAMES[dataset_id],
                "classification": classification,
                "index": index,
                "record_grain": role,
                "records_read": 0,
                "status": "available",
            }
            try:
                exists = bool(client.indices.exists(index=index))
            except Exception as exc:
                detail["status"] = "unavailable"
                detail["error"] = str(exc)
                source_details.append(detail)
                read_errors.append(source_id)
                continue
            if not exists:
                detail["status"] = "missing"
                source_details.append(detail)
                continue
            try:
                for hit in scan(
                    client,
                    index=index,
                    query={"query": {"match_all": {}}, "_source": fields},
                    allow_partial_search_results=False,
                ):
                    row = hit.get("_source") or {}
                    if not isinstance(row, dict):
                        continue
                    detail["records_read"] += 1
                    annotated = {
                        **row,
                        "_nexusops_source_id": dataset_id,
                        "_nexusops_classification": classification,
                    }
                    if role in {"catalog", "national_catalog"}:
                        course_rows.append(annotated)
                    elif role == "evidence":
                        evidence_rows.append(annotated)
                    else:
                        mapping_rows.append(annotated)
            except Exception as exc:
                detail["status"] = "read_error"
                detail["error"] = str(exc)
                read_errors.append(source_id)
            source_details.append(detail)

        rows, counts = calculate_unified_curriculum_skill_gaps(
            market_rows, course_rows, evidence_rows, mapping_rows, limit=limit
        )
        missing = [item["source"] for item in source_details if item["status"] != "available"]
        limitations = [
            "The gap is pooled market frequency share minus documented course coverage, in percentage points; it is a prioritization indicator, not proof of missing instruction or student skill deficiency.",
            "Market observations from all configured real and synthetic sources contribute to one ranking; source classification is retained only as provenance.",
            "Course coverage counts distinct registered course records with an explicit skill relation. Unregistered ELK indexes or ambiguous skill/course mappings are not inferred.",
        ]
        if missing:
            limitations.append("Some configured curriculum sources were unavailable or unreadable: " + ", ".join(missing) + ".")
        if read_errors or missing:
            status = "partial_success"
        else:
            status = "success"
        return {
            "status": status,
            "analysis_type": "skill_gaps",
            "ranking_unit": "unique_skill",
            "ranking_metric": "market_frequency_share_minus_documented_course_coverage_percentage_points",
            "method": "market_gap_percentage_points = pooled_market_frequency_share_pct - course_documentation_coverage_pct",
            "limit": limit,
            "rows": rows,
            "results": rows,
            "metadata": {
                "ranking": {
                    "scope": "pooled_market_by_unique_skill",
                    "field": "market_gap_percentage_points",
                    "order": "desc",
                    "candidate_skills": counts["distinct_market_skills"],
                    "curriculum_courses": counts["distinct_curriculum_courses"],
                    "returned_skills": counts["returned_skills"],
                },
                "market_method": "one pooled real-plus-synthetic market calculation",
            },
            "market_source_details": market_sources,
            "curriculum_source_details": source_details,
            "data_source": {"classification": "pooled_real_and_synthetic"},
            "interpretation": (
                "Skills are ranked once each. The gap compares each skill's share of pooled market frequency with the percentage of distinct registered curriculum courses that document the skill."
            ),
            "analysis_guidance": [
                "Explain the leading skill gaps using the returned market share, course documentation coverage, distinct course counts, and percentage-point gap.",
                "Do not add a count of records matching filters: this analysis applies no user-defined filter and performs no record-level cross-index join.",
                "Describe the gap as a prioritization signal; absence of a documented relation does not prove that a course does not teach the skill.",
            ],
            "limitations": limitations,
            "warnings": limitations if status == "partial_success" else [],
        }
    finally:
        if owns_client:
            client.close()
