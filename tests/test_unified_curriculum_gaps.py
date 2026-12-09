from __future__ import annotations

import sys
import types

import pytest

from tools import unified_curriculum_gaps as gaps


def test_gap_ranking_is_unique_by_skill_and_pools_real_and_synthetic_market_rows():
    market = [
        {"skill": "Python", "total_frequency": 70, "record_count": 70, "average_demand_score": 4.0},
        {"skill": "python", "total_frequency": 5, "record_count": 5, "average_demand_score": 2.0},
        {"skill": "Linux", "total_frequency": 30, "record_count": 30, "average_demand_score": 3.0},
    ]
    courses = [
        {"_nexusops_source_id": "university_courses", "_nexusops_classification": "synthetic",
         "course_id": "U1", "course_name": "Programming", "skills": ["Python"]},
        # Duplicate representation of the same course must not inflate the denominator.
        {"_nexusops_source_id": "curriculum_catalog", "_nexusops_classification": "real",
         "course_id": "U1", "course_name": "Programming", "skills": []},
        {"_nexusops_source_id": "university_courses", "_nexusops_classification": "synthetic",
         "course_id": "U2", "course_name": "Databases", "skills": []},
        {"_nexusops_source_id": "national_curriculum_catalog", "_nexusops_classification": "real",
         "record_type": "course_membership", "program_id": "P1", "course_id": "N1",
         "course_name_fa": "شبکه", "skills": []},
    ]
    evidence = [
        {"_nexusops_source_id": "course_skill_evidence", "_nexusops_classification": "real",
         "program_id": "P1", "course_id": "N1", "skill_id": "Linux", "review_status": "approved",
         "term_status": "verified", "source_phrase": "Linux networking"},
        {"_nexusops_source_id": "course_skill_evidence", "_nexusops_classification": "real",
         "program_id": "P1", "course_id": "N1", "skill_id": "Python", "review_status": "needs_human_review",
         "term_status": "verified", "source_phrase": "Python"},
    ]
    mappings = [
        {"_nexusops_source_id": "skill_mapping", "_nexusops_classification": "synthetic",
         "course_id": "U1", "course_name": "Programming", "skill": "python", "course_coverage": 0.6},
    ]

    rows, counts = gaps.calculate_unified_curriculum_skill_gaps(
        market, courses, evidence, mappings, limit=10
    )

    assert [row["skill"].casefold() for row in rows] == ["python", "linux"]
    assert len({row["skill"].casefold() for row in rows}) == 2
    assert counts == {
        "distinct_curriculum_courses": 3,
        "distinct_market_skills": 2,
        "returned_skills": 2,
    }
    assert rows[0]["market_frequency_share_pct"] == 71.4286
    assert rows[1]["market_frequency_share_pct"] == 28.5714
    assert rows[0]["course_documentation_coverage_pct"] == 33.3333
    assert rows[0]["market_gap_percentage_points"] == 38.0952
    assert rows[0]["courses_with_skill"] == 1
    assert rows[0]["course_count"] == 3
    assert rows[1]["courses_with_skill"] == 1
    assert rows[0]["market_gap_percentage_points"] > rows[1]["market_gap_percentage_points"]


def test_non_membership_and_unapproved_evidence_do_not_count_as_course_coverage():
    rows, counts = gaps.calculate_unified_curriculum_skill_gaps(
        [{"skill": "SQL", "total_frequency": 10, "record_count": 10}],
        [
            {"_nexusops_source_id": "national_curriculum_catalog",
             "_nexusops_classification": "real", "record_type": "course_membership",
             "program_id": "P", "course_id": "C1"},
            {"_nexusops_source_id": "national_curriculum_catalog",
             "_nexusops_classification": "real", "record_type": "syllabus",
             "program_id": "P", "course_id": "ignored"},
        ],
        [{"_nexusops_source_id": "course_skill_evidence",
          "_nexusops_classification": "real", "program_id": "P", "course_id": "ignored",
          "skill_id": "SQL", "review_status": "needs_human_review", "source_phrase": "SQL"}],
        [],
        limit=5,
    )
    assert rows[0]["courses_with_skill"] == 0
    assert rows[0]["evidence_status"] == "no_documented_relation_found"
    assert counts["distinct_curriculum_courses"] == 1


def test_live_collector_pools_available_real_and_synthetic_course_sources(monkeypatch):
    market = [
        {"skill": "Python", "total_frequency": 8, "record_count": 8, "average_demand_score": 2.5},
        {"skill": "SQL", "total_frequency": 2, "record_count": 2, "average_demand_score": 1.0},
    ]
    monkeypatch.setattr(gaps, "collect_market_skill_metrics", lambda client: (
        market,
        [{"source": "jobvision_real", "classification": "real"},
         {"source": "jobvision_synthetic", "classification": "synthetic"}],
    ))
    monkeypatch.setattr(gaps, "get_dataset_index", lambda dataset, classification: f"{dataset}_{classification}")
    available = {"university_courses_synthetic", "university_courses_real"}
    client = types.SimpleNamespace(
        indices=types.SimpleNamespace(exists=lambda *, index: index in available),
        close=lambda: None,
    )

    helper_package = types.ModuleType("elasticsearch")
    helper_module = types.ModuleType("elasticsearch.helpers")
    documents = {
        "university_courses_synthetic": [{"course_id": "S1", "course_name": "Programming", "skills": ["Python"]}],
        "university_courses_real": [{"course_id": "R1", "course_name": "Database", "skills": ["SQL"]}],
    }
    helper_module.scan = lambda _client, *, index, **kwargs: (
        {"_source": row} for row in documents.get(index, [])
    )
    helper_package.helpers = helper_module
    monkeypatch.setitem(sys.modules, "elasticsearch", helper_package)
    monkeypatch.setitem(sys.modules, "elasticsearch.helpers", helper_module)

    result = gaps.get_unified_curriculum_skill_gaps(5, client=client)

    assert result["status"] == "partial_success"  # Other configured curriculum targets are absent.
    assert {row["skill"] for row in result["rows"]} == {"Python", "SQL"}
    assert result["metadata"]["ranking"]["candidate_skills"] == 2
    assert {source["classification"] for source in result["market_source_details"]} == {"real", "synthetic"}
    loaded = {source["classification"] for source in result["curriculum_source_details"] if source["status"] == "available"}
    assert loaded == {"real", "synthetic"}


def test_zero_or_missing_market_frequency_is_rejected():
    with pytest.raises(ValueError, match="no usable skill frequency"):
        gaps.calculate_unified_curriculum_skill_gaps(
            [{"skill": "Python", "total_frequency": 0}],
            [{"course_id": "C1", "course_name": "Programming"}],
            [], [],
        )
