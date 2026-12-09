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

def test_major_comparison_uses_graduate_outcomes_and_optional_major_filter(monkeypatch):
    captured = {}

    def fake(arguments):
        captured.update(deepcopy(arguments))
        return _success("university_graduates", [{
            "group": {"major": "Computer Engineering"},
            "metrics": {
                "graduate_count": 12,
                "average_career_relevance": 4.4,
                "average_employment_months": 6.5,
            },
        }])

    monkeypatch.setattr(domain, "run_analytics_query", fake)
    result = domain.analyze_university_market(
        "major_comparison", major="Computer Engineering"
    )

    assert result["status"] == "success"
    assert captured["dataset_id"] == "university_graduates"
    assert captured["filters"]["conditions"] == [
        {"field": "major", "operator": "eq", "value": "Computer Engineering"}
    ]
    assert result["rows"][0]["graduate_count"] == 12


def test_course_effectiveness_is_reported_as_relationship_coverage_proxy(monkeypatch):
    calls = []

    def fake(arguments):
        calls.append(deepcopy(arguments))
        if arguments["group_by"] == ["course_id", "course_name"]:
            return _success("course_graduate_records", [{
                "group": {"course_id": "C013", "course_name": "رایانش ابری"},
                "metrics": {"relationship_records": 119},
            }])
        assert arguments["group_by"] == ["course_id", "course_name", "job_field"]
        return _success("course_graduate_records", [
            {
                "group": {"course_id": "C013", "course_name": "رایانش ابری", "job_field": "DevOps"},
                "metrics": {"job_field_relationship_records": 74},
            },
            {
                "group": {"course_id": "C013", "course_name": "رایانش ابری", "job_field": "Software"},
                "metrics": {"job_field_relationship_records": 12},
            },
        ])

    monkeypatch.setattr(domain, "run_analytics_query", fake)
    result = domain.analyze_university_market("course_effectiveness")

    assert result["status"] == "success"
    assert len(calls) == 2
    assert calls[0]["group_by"] == ["course_id", "course_name"]
    assert result["rows"][0]["course_id"] == "C013"
    assert result["rows"][0]["relationship_records"] == 119
    assert result["rows"][0]["represented_job_fields"] == 2
    assert result["rows"][0]["classified_job_field_records"] == 86
    assert result["rows"][0]["unclassified_job_field_records"] == 33
    assert any("33 رابطه" in item and "job_field" in item for item in result["limitations"])
    assert "علّی" in result["interpretation"]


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
    datasets = []

    def fake(arguments):
        dataset_id = arguments["dataset_id"]
        datasets.append(dataset_id)
        if dataset_id == "job_postings":
            return _success(dataset_id, [{
                "group": {"skill": "Python"},
                "metrics": {"average_demand_score": 4.5, "total_frequency": 50},
            }])
        if dataset_id == "skill_mapping":
            return _success(dataset_id, [{
                "group": {"skill": "Python", "course_id": "C001", "course_name": "برنامه‌سازی"},
                "metrics": {
                    "average_course_coverage": 2,
                    "average_market_demand": 4.5,
                    "average_market_gap": 2.5,
                },
            }])
        if dataset_id == "university_graduates":
            return _success(dataset_id, [{
                "group": {"major": "Computer Engineering"},
                "metrics": {"graduate_count": 10},
            }])
        return _success(dataset_id, [{
            "group": {"course_id": "C001", "course_name": "برنامه‌سازی", "job_field": "Software"},
            "metrics": {"relationship_records": 3},
        }])

    monkeypatch.setattr(domain, "run_analytics_query", fake)
    monkeypatch.setattr("tools.unified_market_analytics.get_top_market_skills", lambda limit, include_sources=False: {
        "results": [{"skill": "Python", "average_demand_score": 4.5, "total_frequency": 50}],
        "method": "pooled", "ranking_metric": "average_demand_score",
    })
    monkeypatch.setattr(domain, "get_unified_curriculum_skill_gaps", lambda limit: _unified_gap_result("success"))
    result = domain.analyze_university_market("management_report")

    assert result["status"] == "success"
    assert set(result["sections"]) == {
        "skill_demand", "skill_gaps", "major_comparison", "course_effectiveness",
    }
    assert set(datasets) == {
        "university_graduates", "course_graduate_records",
    }
    assert any("JOIN" in item for item in result["limitations"])
    assert result["recommendations"][0]["associated_course_id"] == "C001"


def test_domain_tool_rejects_invalid_type_and_limit_without_querying(monkeypatch):
    monkeypatch.setattr(
        domain,
        "run_analytics_query",
        lambda arguments: (_ for _ in ()).throw(AssertionError("must not execute")),
    )

    assert domain.analyze_university_market("unknown")["error"]["code"] == "UNSUPPORTED_ANALYSIS_TYPE"
    assert domain.analyze_university_market("skill_demand", 0)["error"]["code"] == "INVALID_LIMIT"


def test_domain_tool_results_are_compatible_with_python_mcp_evidence_validation(monkeypatch):
    from query_planner import QueryPlan, validate_mcp_result

    def fake(arguments):
        if arguments["group_by"] == ["course_id", "course_name"]:
            return _success("course_graduate_records", [{
                "group": {
                    "course_id": "SYN-IR-SUT-MSC-SW-C013",
                    "course_name": "مفاهیم پیشرفته علوم نظری کامپیوتر",
                },
                "metrics": {"relationship_records": 5},
            }])
        return _success("course_graduate_records", [{
            "group": {
                "course_id": "SYN-IR-SUT-MSC-SW-C013",
                "course_name": "مفاهیم پیشرفته علوم نظری کامپیوتر",
                "job_field": "DevOps",
            },
            "metrics": {"job_field_relationship_records": 5},
        }])

    monkeypatch.setattr(domain, "run_analytics_query", fake)
    course_id = "SYN-IR-SUT-MSC-SW-C013"
    result = domain.analyze_university_market(
        "course_effectiveness", course_id=course_id
    )
    plan = QueryPlan(
        tool_name="analyze_university_market",
        arguments={
            "analysis_type": "course_effectiveness",
            "limit": 10,
            "course_id": course_id,
        },
        requested_entities=[{"type": "course_id", "value": course_id}],
    )

    valid, message = validate_mcp_result(plan, result)
    assert valid, message
    assert result["results"][0]["course_id"] == course_id


def test_short_course_effectiveness_id_returns_ambiguity_without_aggregating(
    monkeypatch,
):
    candidates = [
        {
            "course_id": "SYN-IR-FUM-MSC-SW-C013",
            "course_name": "توصیف و وارسی برنامه‌ها",
        },
        {
            "course_id": "SYN-IR-SUT-MSC-SW-C013",
            "course_name": "مفاهیم پیشرفته علوم نظری کامپیوتر",
        },
        {
            "course_id": "SYN-IR-SUT-PHD-SW-C013",
            "course_name": "مفاهیم پیشرفته علوم نظری کامپیوتر",
        },
    ]
    monkeypatch.setattr(
        domain,
        "resolve_course_identifier",
        lambda course_id, classification: {
            "status": "ambiguous",
            "requested_course_id": course_id,
            "resolved_course_id": None,
            "candidates": candidates,
        },
    )
    monkeypatch.setattr(
        domain,
        "run_analytics_query",
        lambda _arguments: (_ for _ in ()).throw(
            AssertionError("an ambiguous short ID must not run course analytics")
        ),
    )

    result = domain.analyze_university_market(
        "course_effectiveness", course_id="C013"
    )

    assert result["status"] == "success"
    assert result["entity_resolution"]["status"] == "ambiguous"
    assert result["entity_resolution"]["candidates"] == candidates
    assert result["rows"] == []


def test_aggregate_domain_sections_expose_results_alias_for_mcp_client(monkeypatch):
    monkeypatch.setattr(domain, "run_analytics_query", lambda arguments: _success(
        "job_postings", [{
            "group": {"skill": "Python"},
            "metrics": {"average_demand_score": 4.5, "total_frequency": 20},
        }]
    ))
    monkeypatch.setattr("tools.unified_market_analytics.get_top_market_skills", lambda limit, include_sources=False: {
        "results": [{"skill": "Python", "average_demand_score": 4.5, "total_frequency": 20}],
        "method": "pooled", "ranking_metric": "average_demand_score",
    })
    result = domain.analyze_university_market("skill_demand")
    assert result["results"] == result["rows"]



def test_management_report_counts_each_failed_section_once_and_ignores_warnings(monkeypatch):
    def fake(arguments):
        dataset_id = arguments["dataset_id"]
        if dataset_id in {"skill_mapping", "course_graduate_records"}:
            return {"status": "error", "dataset_id": dataset_id,
                    "error": {"code": "BACKEND_FAILURE", "message": "query failed"}}
        if dataset_id == "job_postings":
            response = _success(dataset_id, [{
                "group": {"skill": "Python"}, "metrics": {"average_demand_score": 4.5},
            }])
            response["warnings"] = ["terms buckets truncated"]
            return response
        return _success(dataset_id, [{
            "group": {"major": "Computer Engineering"}, "metrics": {"graduate_count": 3},
        }])

    monkeypatch.setattr(domain, "run_analytics_query", fake)
    monkeypatch.setattr("tools.unified_market_analytics.get_top_market_skills", lambda limit, include_sources=False: {
        "results": [{"skill": "Python", "average_demand_score": 4.5}],
        "method": "pooled", "ranking_metric": "average_demand_score",
    })
    monkeypatch.setattr(domain, "get_unified_curriculum_skill_gaps", lambda limit: _unified_gap_result("error"))
    result = domain.analyze_university_market("management_report")
    assert result["status"] == "partial_success"
    assert result["section_failures"] == 2
    assert result["section_partial_successes"] == 0
    assert result["sections"]["skill_demand"]["status"] == "success"


def test_management_report_tracks_partial_course_section_without_counting_failure(monkeypatch):
    def fake(arguments):
        dataset_id = arguments["dataset_id"]
        if dataset_id == "course_graduate_records":
            if arguments["group_by"] == ["course_id", "course_name"]:
                return _success(dataset_id, [{
                    "group": {"course_id": "C013", "course_name": "رایانش ابری"},
                    "metrics": {"relationship_records": 5},
                }])
            return {"status": "error", "dataset_id": dataset_id,
                    "error": {"code": "BACKEND_FAILURE", "message": "breakdown failed"}}
        if dataset_id == "skill_mapping":
            return _success(dataset_id, [{
                "group": {"skill": "Kubernetes", "course_id": "C013", "course_name": "رایانش ابری"},
                "metrics": {"average_course_coverage": 1, "average_market_demand": 4.8,
                            "average_market_gap": 3.8},
            }])
        if dataset_id == "labor_market":
            return _success(dataset_id, [{
                "group": {"skill": "Python"}, "metrics": {"average_demand_score": 4.5},
            }])
        return _success(dataset_id, [{
            "group": {"major": "Computer Engineering"}, "metrics": {"graduate_count": 3},
        }])

    monkeypatch.setattr(domain, "run_analytics_query", fake)
    monkeypatch.setattr("tools.unified_market_analytics.get_top_market_skills", lambda limit, include_sources=False: {
        "results": [{"skill": "Python", "average_demand_score": 4.5}],
        "method": "pooled", "ranking_metric": "average_demand_score",
    })
    monkeypatch.setattr(domain, "get_unified_curriculum_skill_gaps", lambda limit: _unified_gap_result("success"))
    result = domain.analyze_university_market("management_report")
    assert result["status"] == "partial_success"
    assert result["section_failures"] == 0
    assert result["section_partial_successes"] == 1
    assert result["sections"]["course_effectiveness"]["status"] == "partial_success"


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

def test_course_effectiveness_metadata_matches_displayed_domain_rows(monkeypatch):
    def fake(arguments):
        if arguments["group_by"] == ["course_id", "course_name"]:
            response = _success("course_graduate_records", [
                {"group": {"course_id": f"C{i:03d}", "course_name": f"Course {i}"},
                 "metrics": {"relationship_records": 20 - i}}
                for i in range(1, 13)
            ])
            response["metadata"]["returned_records"] = 19
            return response
        return _success("course_graduate_records", [
            {"group": {"course_id": f"C{i:03d}", "course_name": f"Course {i}", "job_field": "Software"},
             "metrics": {"job_field_relationship_records": 1}}
            for i in range(1, 13)
        ])
    monkeypatch.setattr(domain, "run_analytics_query", fake)
    result = domain.analyze_university_market("course_effectiveness", limit=10)
    assert len(result["rows"]) == 10
    assert result["metadata"]["returned_records"] == 10
    assert result["metadata"]["displayed_rows"] == 10
    assert result["metadata"]["aggregation_returned_records"] == 19


def test_skill_demand_does_not_describe_scenario_periods_as_a_real_trend(monkeypatch):
    monkeypatch.setattr("tools.unified_market_analytics.get_top_market_skills", lambda limit, include_sources=False: {
        "results": [{"skill": "algorithms", "average_demand_score": 2.5}],
        "method": "pooled", "ranking_metric": "average_demand_score",
    })
    result = domain.analyze_university_market("skill_trends")
    assert result["status"] == "limited"
    assert result["trend_status"] == "unavailable"


def test_major_comparison_warns_when_only_one_group_is_returned(monkeypatch):
    monkeypatch.setattr(domain, "run_analytics_query", lambda arguments: _success("university_graduates", [
        {"group": {"major": "Computer Engineering"}, "metrics": {"graduate_count": 30}}
    ]))
    result = domain.analyze_university_market("major_comparison")
    assert result["metadata"]["comparison_status"] == "insufficient_returned_groups"
    assert result["metadata"]["returned_major_groups"] == 1
    assert any("does not establish" in warning for warning in result["warnings"])
