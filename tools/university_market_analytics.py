"""Evidence-grounded university and labor-market analytics.

This domain layer orchestrates single-dataset analytics and pooled domain
calculations. Pooled calculations combine compatible source records without
asserting record-level joins, and label proxy measures explicitly.
"""
from __future__ import annotations

from typing import Any

from tools.unified_curriculum_gaps import get_unified_curriculum_skill_gaps


ANALYSIS_TYPES = {
    "skill_demand",
    "skill_trends",
    "skill_gaps",
    "curriculum_recommendations",
    "management_report",
}


def _skill_demand(limit: int, include_sources: bool = False) -> dict[str, Any]:
    from tools.unified_market_analytics import get_top_market_skills

    try:
        report = get_top_market_skills(min(limit, 50), include_sources=include_sources)
    except Exception:
        return {
            "status": "error",
            "analysis_type": "skill_demand",
            "error": {
                "code": "UNIFIED_MARKET_INPUT_UNAVAILABLE",
                "message": "The pooled market analysis could not read all configured inputs.",
            },
            "rows": [],
            "results": [],
        }
    rows = report.get("results", [])
    result = {
        "status": "success",
        "analysis_type": "skill_demand",
        "rows": rows,
        "results": rows,
        "metadata": {
            "ranking_metric": report.get("ranking_metric"),
            "method": report.get("method"),
            "returned_records": len(rows),
        },
        "warnings": (
            ["The market skill tool returns at most 50 skills."] if limit > 50 else []
        ),
        "interpretation": (
            "رتبه‌بندی از یک مجموعهٔ تجمیعی ساخته می‌شود. فراوانی، تعداد اشاره‌های آگهی به‌علاوهٔ "
            "مقادیر فراوانی ثبت‌شده است؛ دوره‌های زمانی منابع لزوماً یکسان نیستند."
        ),
    }
    if include_sources and "source_details" in report:
        result["source_details"] = report["source_details"]
    return result


def _skill_gaps(limit: int, include_sources: bool = False) -> dict[str, Any]:
    try:
        result = get_unified_curriculum_skill_gaps(limit)
    except Exception as exc:
        return {
            "status": "error",
            "analysis_type": "skill_gaps",
            "dataset_id": "unified_market_and_curriculum_sources",
            "rows": [],
            "results": [],
            "error": {
                "code": "UNIFIED_SKILL_GAP_ANALYSIS_FAILED",
                "message": str(exc),
            },
            "limitations": [
                "The pooled market and registered curriculum evidence could not be combined; no ranking was produced."
            ],
        }
    result["analysis_type"] = "skill_gaps"
    rows = result.get("rows")
    if not isinstance(rows, list):
        rows = result.get("results") if isinstance(result.get("results"), list) else []
    result["rows"] = rows
    result["results"] = rows
    if not include_sources:
        result.pop("market_source_details", None)
        result.pop("curriculum_source_details", None)
    return result


def _build_curriculum_recommendations(gaps: dict[str, Any]) -> list[dict[str, Any]]:
    recommendations = []
    for rank, row in enumerate(gaps.get("rows", []), start=1):
        recommendations.append({
            "priority_rank": rank,
            "skill": row.get("skill"),
            "associated_course_id": row.get("representative_course_id"),
            "associated_course_name": row.get("representative_course_name"),
            "market_gap": row.get("market_gap_percentage_points"),
            "market_demand": row.get("market_frequency_share_pct"),
            "course_coverage": row.get("course_documentation_coverage_pct"),
            "courses_with_skill": row.get("courses_with_skill"),
            "course_count": row.get("course_count"),
            "recommended_action": (
                "بازبینی شواهد برنامهٔ درسی و ارزیابی امکان تقویت پوشش این مهارت "
                "با توجه به سهم بازار و میزان پوشش مستند."
            ),
            "evidence_basis": "pooled market frequency and unified curriculum skill evidence",
        })
    return recommendations


def _curriculum_recommendations(limit: int) -> dict[str, Any]:
    gaps = _skill_gaps(limit)
    if gaps.get("status") not in {"success", "partial_success"}:
        return {
            "status": "error",
            "analysis_type": "curriculum_recommendations",
            "error": gaps.get("error"),
            "sections": {"skill_gaps": gaps},
            "recommendations": [],
            "results": [],
        }

    recommendations = _build_curriculum_recommendations(gaps)
    return {
        "status": gaps.get("status", "success"),
        "analysis_type": "curriculum_recommendations",
        "title": "پیشنهادهای اولویت‌بندی‌شده برای بازبینی برنامه درسی",
        "sections": {"skill_gaps": gaps},
        "recommendations": recommendations,
        "data_source": gaps.get("data_source"),
        "results": recommendations,
        "methodology": (
            "اولویت‌ها بر اساس اختلاف سهم فراوانی بازار تجمیع‌شده و پوشش مستند دروس تعیین شده‌اند؛ "
            "پیشنهادها نیازمند ارزیابی تخصصی آموزشی پیش از تصویب تغییر برنامه درسی هستند."
        ),
        "limitations": [
            *gaps.get("limitations", []),
            "این خروجی پیشنهاد تصمیم‌یار است و جایگزین داوری متخصصان برنامه‌ریزی درسی نیست.",
            "هیچ درس جدیدی بدون شواهد مستقیم در داده‌ها پیشنهاد یا ساخته نشده است.",
        ],
    }


def analyze_university_market(
    analysis_type: str = "management_report",
    limit: int = 10,
    major: str | None = None,
    course_id: str | None = None,
    include_sources: bool = False,
) -> dict[str, Any]:
    """Run one domain analysis or a coordinated management report."""
    if analysis_type not in ANALYSIS_TYPES:
        return {
            "status": "error",
            "error": {
                "code": "UNSUPPORTED_ANALYSIS_TYPE",
                "message": f"analysis_type must be one of: {', '.join(sorted(ANALYSIS_TYPES))}.",
            },
        }
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        return {
            "status": "error",
            "error": {
                "code": "INVALID_LIMIT",
                "message": "limit must be an integer between 1 and 100.",
            },
        }
    if major is not None and (not isinstance(major, str) or not major.strip()):
        return {"status": "error", "error": {"code": "INVALID_MAJOR", "message": "major must be a non-empty string."}}
    if course_id is not None and (not isinstance(course_id, str) or not course_id.strip()):
        return {"status": "error", "error": {"code": "INVALID_COURSE_ID", "message": "course_id must be a non-empty string."}}
    if not isinstance(include_sources, bool):
        return {"status": "error", "error": {"code": "INVALID_INCLUDE_SOURCES", "message": "include_sources must be a boolean."}}

    if analysis_type == "skill_demand":
        return _skill_demand(limit, include_sources)
    if analysis_type == "skill_gaps":
        return _skill_gaps(limit, include_sources)
    if analysis_type == "curriculum_recommendations":
        return _curriculum_recommendations(limit)
    if analysis_type == "skill_trends":
        snapshot = _skill_demand(limit, include_sources)
        if snapshot.get("status") != "success":
            return {"status": "error", "analysis_type": "skill_trends", "snapshot": snapshot}
        return {
            "status": "limited",
            "analysis_type": "skill_trends",
            "title": "وضعیت مقطعی مهارت‌ها؛ روند زمانی قابل محاسبه نیست",
            "snapshot": snapshot,
            "results": snapshot.get("rows", []),
            "interpretation": snapshot.get("interpretation"),
            "trend_status": "unavailable",
            "limitations": [
                "پروفایل فعلی labor_market فاقد فیلد تاریخ، بازه زمانی یا زمان ثبت داده است.",
                "بدون داده‌های چنددوره‌ای، محاسبه رشد، افت یا تغییر روند مهارت‌ها معتبر نیست.",
            ],
            "required_data": ["period", "observed_at یا date", "skill", "demand_score", "frequency"],
        }

    sections = {
        "skill_demand": _skill_demand(limit, include_sources),
        "skill_gaps": _skill_gaps(limit, include_sources),
    }
    section_statuses = [section.get("status") for section in sections.values()]
    successes = sum(section_status == "success" for section_status in section_statuses)
    partial_successes = sum(section_status == "partial_success" for section_status in section_statuses)
    failures = sum(section_status == "error" for section_status in section_statuses)
    completed_sections = successes + partial_successes

    gaps_for_recommendations = sections["skill_gaps"]
    recommendations = (
        _build_curriculum_recommendations(gaps_for_recommendations)
        if gaps_for_recommendations.get("status") in {"success", "partial_success"}
        else []
    )
    if failures == 0 and partial_successes == 0:
        status = "success"
    elif completed_sections:
        status = "partial_success"
    else:
        status = "error"

    summary_rows = [
        {
            "section": key,
            "status": value.get("status"),
            "rows_returned": len(value.get("rows", [])),
            "dataset_id": value.get("dataset_id"),
        }
        for key, value in sections.items()
    ]
    return {
        "status": status,
        "analysis_type": "management_report",
        "title": "گزارش مدیریتی تحلیل دانشگاه و بازار کار",
        "limit_per_section": limit,
        "results": summary_rows,
        "sections": sections,
        "recommendations": recommendations,
        "limitations": [
            "روند زمانی مهارت‌ها در داده فعلی قابل محاسبه نیست؛ labor_market فاقد فیلد زمان است.",
            "هر analytics_query فقط یک دیتاست را می‌خواند؛ این گزارش نتایج مستقل را کنار هم قرار می‌دهد و JOIN بین ایندکس‌ها انجام نمی‌دهد.",
        ],
        "methodology": (
            "گزارش از دو تحلیل مستقل تقاضا و شکاف مهارت "
            "ساخته می‌شود. "
            "پیشنهادهای برنامه درسی از رتبه‌بندی market_gap در skill_mapping استخراج می‌شوند."
        ),
        "section_failures": failures,
        "section_partial_successes": partial_successes,
    }
