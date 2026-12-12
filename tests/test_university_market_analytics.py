from __future__ import annotations

from copy import deepcopy

import tools.university_market_analytics as domain


def _success(dataset_id, rows):
    return {
        "status": "success",
        "dataset_id": dataset_id,
        "operation": "aggregate",
        "result": {
            "buckets": [
                {
                    "group": row["group"],
                    "metrics": row.get("metrics", {}),
                    "document_count": row.get("document_count", 1),
                }
                for row in rows
            ]
        },
        "metadata": {"returned_records": len(rows), "total_records": len(rows)},
        "warnings": [],
    }


def _unified_gap_result(status="success"):
    rows = [{
        "skill": "Python",
        "market_frequency_share_pct": 4.5,
        "course_documentation_coverage_pct": 2.0,
        "market_gap_percentage_points": 2.5,
        "courses_with_skill": 1,
        "course_count": 50,
        "representative_course_id": "C001",
        "representative_course_name": "برنامه‌سازی",
    }]
    result = {"status": status, "analysis_type": "skill_gaps", "rows": rows, "results": rows, "limitations": []}
    if status != "success":
        result["error"] = {"code": "BACKEND_FAILURE", "message": "gap analysis failed"}
    return result


def test_skill_demand_uses_pooled_market_tool_and_hides_sources_by_default(monkeypatch):
    calls = []

    def fake(limit, include_sources=False):
        calls.append((limit, include_sources))
        return {
            "results": [{"skill": "Python", "average_demand_score": 4.1,
                         "total_frequency": 28, "record_count": 12}],
            "method": "pooled metric",
            "ranking_metric": "average_demand_score",
        }

    monkeypatch.setattr("tools.unified_market_analytics.get_top_market_skills", fake)
    result = domain.analyze_university_market("skill_demand", 7)

    assert result["status"] == "success"
    assert result["analysis_type"] == "skill_demand"
    assert result["rows"][0]["skill"] == "Python"
    assert calls == [(7, False)]
    assert "source_details" not in result
    assert "فراوانی" in result["interpretation"]


def test_skill_demand_can_include_source_details_only_when_requested(monkeypatch):
    monkeypatch.setattr("tools.unified_market_analytics.get_top_market_skills", lambda limit, include_sources=False: {
        "results": [], "method": "pooled metric", "ranking_metric": "average_demand_score",
        **({"source_details": [{"source": "JobVision", "classification": "real"}]}
           if include_sources else {}),
    })
    result = domain.analyze_university_market("skill_demand", include_sources=True)
    assert result["source_details"] == [{"source": "JobVision", "classification": "real"}]


def test_skill_gaps_uses_unified_unique_skill_ranking(monkeypatch):
    captured = {}
    response = {
        "status": "success",
        "analysis_type": "skill_gaps",
        "ranking_unit": "unique_skill",
        "rows": [{
            "skill": "Python",
            "market_frequency_share_pct": 8.0,
            "course_documentation_coverage_pct": 2.0,
            "market_gap_percentage_points": 6.0,
        }],
        "results": [],
    }

    def fake(limit):
        captured["limit"] = limit
        return response

    monkeypatch.setattr(domain, "get_unified_curriculum_skill_gaps", fake)
    result = domain.analyze_university_market("skill_gaps", limit=3)

    assert captured["limit"] == 3
    assert result["status"] == "success"
    assert result["rows"] == result["results"]
    assert result["ranking_unit"] == "unique_skill"
    assert result["rows"][0]["market_gap_percentage_points"] == 6.0


def test_skill_gap_source_inventory_is_hidden_unless_requested(monkeypatch):
    def fake(limit):
        return {
            "status": "success", "rows": [], "results": [],
            "market_source_details": [{"source": "jobvision_real"}],
            "curriculum_source_details": [{"source": "national_curriculum_catalog_real"}],
        }

    monkeypatch.setattr(domain, "get_unified_curriculum_skill_gaps", fake)
    ordinary = domain.analyze_university_market("skill_gaps")
    explicit = domain.analyze_university_market("skill_gaps", include_sources=True)
    assert "market_source_details" not in ordinary
    assert "curriculum_source_details" not in ordinary
    assert explicit["market_source_details"][0]["source"] == "jobvision_real"
    assert explicit["curriculum_source_details"][0]["source"] == "national_curriculum_catalog_real"


def test_curriculum_recommendations_use_pooled_market_and_unique_course_evidence(monkeypatch):
    monkeypatch.setattr(domain, "get_unified_curriculum_skill_gaps", lambda limit: {
        "status": "success", "analysis_type": "skill_gaps", "data_source": {
            "classification": "pooled_real_and_synthetic"
        }, "rows": [{
            "skill": "Kubernetes", "market_frequency_share_pct": 8.0,
            "course_documentation_coverage_pct": 2.0,
            "market_gap_percentage_points": 6.0,
            "courses_with_skill": 1, "course_count": 50,
            "representative_course_id": "C013",
            "representative_course_name": "رایانش ابری",
        }], "limitations": [],
    })
    result = domain.analyze_university_market("curriculum_recommendations")

    assert result["status"] == "success"
    recommendation = result["recommendations"][0]
    assert recommendation["priority_rank"] == 1
    assert recommendation["skill"] == "Kubernetes"
    assert recommendation["associated_course_id"] == "C013"
    assert recommendation["market_gap"] == 6.0
    assert recommendation["courses_with_skill"] == 1
    assert recommendation["evidence_basis"].startswith("pooled market")


def test_skill_trends_refuses_to_invent_temporal_trend(monkeypatch):
    monkeypatch.setattr(
        "tools.unified_market_analytics.get_top_market_skills",
        lambda limit, include_sources=False: {
            "results": [{"skill": "Python", "average_demand_score": 4.5, "total_frequency": 50}],
            "method": "pooled",
            "ranking_metric": "average_demand_score",
        },
    )
    result = domain.analyze_university_market("skill_trends")

    assert result["status"] == "limited"
    assert result["trend_status"] == "unavailable"
    assert any("فاقد فیلد تاریخ" in item for item in result["limitations"])
    assert result["snapshot"]["rows"][0]["skill"] == "Python"


def test_management_report_combines_independent_sections_without_joining(monkeypatch):


    monkeypatch.setattr("tools.unified_market_analytics.get_top_market_skills", lambda limit, include_sources=False: {
        "results": [{"skill": "Python", "average_demand_score": 4.5, "total_frequency": 50}],
        "method": "pooled", "ranking_metric": "average_demand_score",
    })
    monkeypatch.setattr(domain, "get_unified_curriculum_skill_gaps", lambda limit: _unified_gap_result("success"))
    result = domain.analyze_university_market("management_report")

    assert result["status"] == "success"
    assert set(result["sections"]) == {
        "skill_demand", "skill_gaps",
    }
    assert any("JOIN" in item for item in result["limitations"])
    assert result["recommendations"][0]["associated_course_id"] == "C001"


def test_domain_tool_rejects_invalid_type_and_limit_without_querying(monkeypatch):

    assert domain.analyze_university_market("unknown")["error"]["code"] == "UNSUPPORTED_ANALYSIS_TYPE"
    assert domain.analyze_university_market("skill_demand", 0)["error"]["code"] == "INVALID_LIMIT"


def test_aggregate_domain_sections_expose_results_alias_for_mcp_client(monkeypatch):
    monkeypatch.setattr("tools.unified_market_analytics.get_top_market_skills", lambda limit, include_sources=False: {
        "results": [{"skill": "Python", "average_demand_score": 4.5, "total_frequency": 20}],
        "method": "pooled", "ranking_metric": "average_demand_score",
    })
    result = domain.analyze_university_market("skill_demand")
    assert result["results"] == result["rows"]


def test_management_report_counts_each_failed_section_once_and_ignores_warnings(monkeypatch):

    monkeypatch.setattr("tools.unified_market_analytics.get_top_market_skills", lambda limit, include_sources=False: {
        "results": [{"skill": "Python", "average_demand_score": 4.5}],
        "method": "pooled", "ranking_metric": "average_demand_score",
    })
    monkeypatch.setattr(domain, "get_unified_curriculum_skill_gaps", lambda limit: _unified_gap_result("error"))
    result = domain.analyze_university_market("management_report")
    assert result["status"] == "partial_success"
    assert result["section_failures"] == 1
    assert result["section_partial_successes"] == 0
    assert result["sections"]["skill_demand"]["status"] == "success"


def test_skill_gaps_preserves_unified_source_error_details(monkeypatch):
    error = {
        "code": "UNIFIED_MARKET_INPUT_UNAVAILABLE",
        "message": "one required market source is unavailable",
        "details": {"source": "jobvision_real"},
    }
    monkeypatch.setattr(domain, "get_unified_curriculum_skill_gaps", lambda limit: {
        "status": "error", "analysis_type": "skill_gaps", "error": error,
        "rows": [], "results": [],
    })
    result = domain.analyze_university_market("skill_gaps")
    assert result["status"] == "error"
    assert result["error"] == error


def test_skill_demand_does_not_describe_scenario_periods_as_a_real_trend(monkeypatch):
    monkeypatch.setattr("tools.unified_market_analytics.get_top_market_skills", lambda limit, include_sources=False: {
        "results": [{"skill": "algorithms", "average_demand_score": 2.5}],
        "method": "pooled", "ranking_metric": "average_demand_score",
    })
    result = domain.analyze_university_market("skill_trends")
    assert result["status"] == "limited"
    assert result["trend_status"] == "unavailable"
