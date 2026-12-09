"""Evidence-grounded university and labor-market analytics.

This domain layer orchestrates single-dataset analytics and pooled domain
calculations. Pooled calculations combine compatible source records without
asserting record-level joins, and label proxy measures explicitly.
"""
from __future__ import annotations

from typing import Any

from tools.analytics_tool import run_analytics_query
from tools.dataset_registry import get_dataset_profile
from tools.search import SHORT_COURSE_ID_PATTERN, resolve_course_identifier
from tools.unified_curriculum_gaps import get_unified_curriculum_skill_gaps


ANALYSIS_TYPES = {
    "skill_demand",
    "skill_trends",
    "skill_gaps",
    "major_comparison",
    "course_effectiveness",
    "curriculum_recommendations",
    "management_report",
}


def _run_aggregate(
    dataset_id: str,
    group_by: list[str],
    metrics: list[dict[str, str]],
    *,
    limit: int,
    sort: list[dict[str, str]] | None = None,
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute one validated analytics request against exactly one dataset."""
    arguments: dict[str, Any] = {
        "dataset_id": dataset_id,
        "operation": "aggregate",
        "group_by": group_by,
        "metrics": metrics,
        "sort": sort or [],
        "limit": limit,
        "options": {"data_classification": "synthetic"},
    }
    if filters:
        arguments["filters"] = filters

    try:
        response = run_analytics_query(arguments)
    except Exception as exc:  # Keep each report section failure explicit.
        return {
            "status": "error",
            "dataset_id": dataset_id,
            "error": {
                "code": "DOMAIN_ANALYTICS_EXECUTION_FAILED",
                "message": str(exc),
                **(
                    {"details": getattr(exc, "details")}
                    if isinstance(getattr(exc, "details", None), dict)
                    and getattr(exc, "details")
                    else {}
                ),
            },
        }

    if not isinstance(response, dict) or response.get("status") != "success":
        error = response.get("error") if isinstance(response, dict) else None
        return {
            "status": "error",
            "dataset_id": dataset_id,
            "error": error or {
                "code": "INVALID_ANALYTICS_RESPONSE",
                "message": "Analytics engine returned an invalid response.",
            },
        }

    result = response.get("result") or {}
    buckets = result.get("buckets", []) if isinstance(result, dict) else []
    if not isinstance(buckets, list):
        return {
            "status": "error",
            "dataset_id": dataset_id,
            "error": {
                "code": "INVALID_AGGREGATION_RESULT",
                "message": "Analytics engine did not return an aggregation bucket list.",
            },
        }

    rows = []
    for bucket in buckets:
        if not isinstance(bucket, dict):
            continue
        group = bucket.get("group") or {}
        values = bucket.get("metrics") or {}
        if isinstance(group, dict) and isinstance(values, dict):
            rows.append({**group, **values, "document_count": bucket.get("document_count")})

    return {
        "status": "success",
        "dataset_id": dataset_id,
        "data_source": {
            "classification": "synthetic",
            "index": get_dataset_profile(dataset_id)["index"],
        },
        "rows": rows,
        "results": rows,
        "metadata": response.get("metadata") or {},
        "warnings": response.get("warnings") or [],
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


def _major_comparison(limit: int, major: str | None = None) -> dict[str, Any]:
    filters = None
    if major:
        filters = {
            "logic": "and",
            "conditions": [{"field": "major", "operator": "eq", "value": major}],
            "groups": [],
        }
    result = _run_aggregate(
        "university_graduates",
        ["major"],
        [
            {"function": "count_documents", "alias": "graduate_count"},
            {"function": "avg", "field": "career_relevance", "alias": "average_career_relevance"},
            {"function": "avg", "field": "employment_months", "alias": "average_employment_months"},
        ],
        limit=limit,
        sort=[{"field": "average_career_relevance", "order": "desc"}],
        filters=filters,
    )
    result["analysis_type"] = "major_comparison"
    if result.get("status") == "success" and len(result.get("rows", [])) < 2:
        result["metadata"] = {
            **(result.get("metadata") or {}),
            "comparison_status": "insufficient_returned_groups",
            "returned_major_groups": len(result.get("rows", [])),
        }
        result.setdefault("warnings", []).append(
            "Fewer than two major groups were returned; this does not establish that other majors are absent from the full dataset."
        )
    result["interpretation"] = (
        "مقایسه خروجی‌های ثبت‌شده فارغ‌التحصیلان به تفکیک major؛ "
        "این شاخص‌ها توصیفی‌اند و به‌تنهایی رابطه علّی میان رشته و موفقیت شغلی را اثبات نمی‌کنند."
    )
    return result


def _course_effectiveness(limit: int, course_id: str | None = None) -> dict[str, Any]:
    if course_id and SHORT_COURSE_ID_PATTERN.fullmatch(course_id.strip()):
        try:
            resolution = resolve_course_identifier(course_id, "synthetic")
        except Exception as exc:
            return {
                "status": "error",
                "analysis_type": "course_effectiveness",
                "error": {
                    "code": "COURSE_ID_RESOLUTION_FAILED",
                    "message": str(exc),
                },
            }
        if resolution["status"] in {"ambiguous", "not_found"}:
            return {
                "status": "success",
                "analysis_type": "course_effectiveness",
                "dataset_id": "course_graduate_records",
                "rows": [],
                "results": [],
                "entity_resolution": resolution,
                "interpretation": (
                    "شناسه کوتاه درس به یک دوره مشخص اشاره نمی‌کند؛ "
                    "برای ادامه باید شناسه کامل دوره ارائه شود."
                    if resolution["status"] == "ambiguous"
                    else "برای شناسه درس در دامنه synthetic رکوردی یافت نشد."
                ),
                "data_source": {
                    "classification": "synthetic",
                    "index": get_dataset_profile(
                        "course_graduate_records"
                    )["index"],
                },
            }
        course_id = resolution["resolved_course_id"]

    filters = None
    if course_id:
        filters = {
            "logic": "and",
            "conditions": [{"field": "course_id", "operator": "eq", "value": course_id}],
            "groups": [],
        }

    totals = _run_aggregate(
        "course_graduate_records",
        ["course_id", "course_name"],
        [{"function": "count_documents", "alias": "relationship_records"}],
        limit=1000,
        sort=[{"field": "relationship_records", "order": "desc"}],
        filters=filters,
    )
    if totals.get("status") != "success":
        totals["analysis_type"] = "course_effectiveness"
        return totals

    breakdown = _run_aggregate(
        "course_graduate_records",
        ["course_id", "course_name", "job_field"],
        [{"function": "count_documents", "alias": "job_field_relationship_records"}],
        limit=1000,
        sort=[{"field": "job_field_relationship_records", "order": "desc"}],
        filters=filters,
    )

    courses: dict[str, dict[str, Any]] = {}
    for row in totals["rows"]:
        key = str(row.get("course_id") or "")
        if not key:
            continue
        courses[key] = {
            "course_id": key,
            "course_name": row.get("course_name"),
            "relationship_records": row.get("relationship_records", 0),
            "represented_job_fields": 0,
            "job_field_breakdown": [],
        }

    if breakdown.get("status") == "success":
        for row in breakdown["rows"]:
            key = str(row.get("course_id") or "")
            if key not in courses or row.get("job_field") is None:
                continue
            courses[key]["job_field_breakdown"].append({
                "job_field": row.get("job_field"),
                "relationship_records": row.get("job_field_relationship_records"),
            })
        for item in courses.values():
            item["represented_job_fields"] = len(item["job_field_breakdown"])
            classified_records = 0
            for field_row in item["job_field_breakdown"]:
                count = field_row.get("relationship_records")
                if isinstance(count, int) and not isinstance(count, bool):
                    classified_records += count
            total_records = item.get("relationship_records")
            item["classified_job_field_records"] = classified_records
            if isinstance(total_records, int) and not isinstance(total_records, bool):
                difference = total_records - classified_records
                item["unclassified_job_field_records"] = difference if difference >= 0 else None
            else:
                item["unclassified_job_field_records"] = None
    else:
        for item in courses.values():
            item["classified_job_field_records"] = None
            item["unclassified_job_field_records"] = None

    rows = sorted(
        courses.values(),
        key=lambda item: (
            -(item["relationship_records"] if isinstance(item["relationship_records"], int) else 0),
            item["course_id"],
        ),
    )
    displayed_rows = rows[:limit]
    source_metadata = totals.get("metadata", {})
    metadata = {
        **source_metadata,
        "aggregation_returned_records": source_metadata.get("returned_records"),
        "returned_records": len(displayed_rows),
        "displayed_rows": len(displayed_rows),
        "returned_records_semantics": "number of course rows exposed by this domain response",
    }
    limitations = []
    unclassified_total = sum(
        item["unclassified_job_field_records"]
        for item in displayed_rows
        if isinstance(item.get("unclassified_job_field_records"), int)
    )
    invalid_reconciliation = any(
        item.get("unclassified_job_field_records") is None
        for item in displayed_rows
        if breakdown.get("status") == "success"
    )
    if breakdown.get("status") != "success":
        limitations.append(
            "تحلیل breakdown حوزه‌های شغلی کامل نشد؛ شمار کل رابطه‌های درس از aggregation مستقل حفظ شده است."
        )
    if unclassified_total:
        limitations.append(
            f"{unclassified_total} رابطهٔ درس و فارغ‌التحصیل فاقد job_field است و در breakdown حوزه‌های شغلی دسته‌بندی نشده است."
        )
    if invalid_reconciliation:
        limitations.append(
            "شمار رکوردهای breakdown از شمار کل رابطه‌های درس بیشتر بود یا مقدار شمارش نامعتبر بود؛ مقدار unclassified محاسبه نشد."
        )

    warnings = totals.get("warnings", []) + breakdown.get("warnings", [])
    if unclassified_total:
        warnings.append(
            "Some course-graduate records have no job_field; their count is reported as unclassified_job_field_records."
        )

    return {
        "status": "success" if breakdown.get("status") == "success" else "partial_success",
        "analysis_type": "course_effectiveness",
        "dataset_id": "course_graduate_records",
        "rows": displayed_rows,
        "results": displayed_rows,
        "metadata": metadata,
        "data_source": totals.get("data_source"),
        "warnings": warnings,
        "interpretation": (
            "این تحلیل یک نمایه پوشش/ارتباط درس با سوابق فارغ‌التحصیلان و حوزه‌های شغلی است. "
            "تعداد رابطه‌های ثبت‌شده و تنوع حوزه‌های شغلی شاخص جانشین هستند، نه سنجش علّی اثربخشی آموزشی؛ "
            "داده فعلی نمره یادگیری، قبل/بعد آموزش یا گروه کنترل ارائه نمی‌کند."
        ),
        "method": (
            "دو aggregation مستقل روی course_graduate_records: شمارش رابطه‌ها به تفکیک درس، "
            "و شمارش رابطه‌ها به تفکیک درس و job_field؛ بدون JOIN بین ایندکس‌ها."
        ),
        **({"limitations": limitations} if limitations else {}),
    }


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
    if analysis_type == "major_comparison":
        return _major_comparison(limit, major)
    if analysis_type == "course_effectiveness":
        return _course_effectiveness(limit, course_id)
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
        "major_comparison": _major_comparison(limit, major),
        "course_effectiveness": _course_effectiveness(limit, course_id),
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
            "تحلیل اثربخشی درس بر پایه روابط ثبت‌شده درس-فارغ‌التحصیل و تنوع حوزه‌های شغلی است، نه اثبات اثر علّی آموزش.",
            "هر analytics_query فقط یک دیتاست را می‌خواند؛ این گزارش نتایج مستقل را کنار هم قرار می‌دهد و JOIN بین ایندکس‌ها انجام نمی‌دهد.",
        ],
        "methodology": (
            "گزارش از چهار تحلیل مستقل روی labor_market، skill_mapping، "
            "university_graduates و course_graduate_records ساخته می‌شود. "
            "پیشنهادهای برنامه درسی از رتبه‌بندی market_gap در skill_mapping استخراج می‌شوند."
        ),
        "section_failures": failures,
        "section_partial_successes": partial_successes,
    }
