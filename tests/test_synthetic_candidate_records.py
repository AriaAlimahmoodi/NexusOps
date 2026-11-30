import pytest

from tools.analytics_engine.models import AnalyticsRequest
from tools.analytics_engine.query_validator import (
    AnalyticsQueryValidator,
    AnalyticsValidationError,
)
from tools.dataset_registry import canonical_mapping, get_dataset_profile
from tools.synthetic_candidate_records import (
    COLLECTION_BATCH,
    GRADUATION_YEAR_MAX,
    GRADUATION_YEAR_MIN,
    GENERATION_VERSION,
    build_synthetic_candidate_records,
)


def _sample():
    skills = [
        "algorithms", "software-engineering", "databases", "data-analysis",
        "operating-systems", "distributed-systems", "networking",
        "cybersecurity", "research-methods",
    ]
    jobs = [{"skills": ["algorithms", "databases"]}]
    return skills, jobs


def test_256_ambiguous_candidates_become_reproducible_synthetic_records():
    skills, jobs = _sample()
    generated = build_synthetic_candidate_records(
        256, skills, jobs, audit_sha256="a" * 64
    )
    repeated = build_synthetic_candidate_records(
        256, skills, jobs, audit_sha256="a" * 64
    )

    assert generated == repeated
    assert len(generated["university_courses"]) == 256
    assert len(generated["university_graduates"]) == 256
    assert len(generated["course_graduate_records"]) == 256
    assert len(generated["skill_mapping"]) == 512
    assert generated["metadata"]["candidate_text_used"] is False
    assert generated["metadata"]["generation_version"] == GENERATION_VERSION
    years = [row["graduation_year"] for row in generated["university_graduates"]]
    assert all(GRADUATION_YEAR_MIN <= year <= GRADUATION_YEAR_MAX for year in years)
    assert 9999 not in years
    assert all(
        not {
            "employment_months", "career_relevance", "job_title", "job_field",
            "additional_training", "follow_up_months",
        }.intersection(row)
        for row in generated["university_graduates"]
    )

    for dataset, rows in generated.items():
        if dataset == "metadata":
            continue
        profile = get_dataset_profile(dataset)
        properties = canonical_mapping(dataset)["properties"]
        identities = set()
        for row in rows:
            assert row["data_classification"] == "synthetic"
            assert row["collection_batch"] == COLLECTION_BATCH
            assert row["generation_version"] == GENERATION_VERSION
            assert row["generator"]
            assert not (set(row) - set(properties))
            fields = profile.get(
                "synthetic_document_id_fields", profile["document_id_fields"]
            )
            identity = tuple(row[field] for field in fields)
            assert identity not in identities
            identities.add(identity)

    courses = {row["course_id"]: row for row in generated["university_courses"]}
    graduates = {row["graduate_id"] for row in generated["university_graduates"]}
    for link in generated["course_graduate_records"]:
        assert link["course_id"] in courses
        assert link["graduate_id"] in graduates
        assert courses[link["course_id"]]["program_id"] == link["program_id"]
    for mapping in generated["skill_mapping"]:
        course = courses[mapping["course_id"]]
        assert mapping["skill_id"] in course["skills"]
        assert mapping["program_id"] == course["program_id"]
        assert 0 <= mapping["course_coverage"] <= 5
        assert 0 <= mapping["market_demand"] <= 5
        assert -5 <= mapping["market_gap"] <= 5
        assert round(mapping["market_demand"] - mapping["course_coverage"], 2) == mapping["market_gap"]


def test_supplement_rejects_invalid_count_or_skill_vocabulary():
    skills, jobs = _sample()
    try:
        build_synthetic_candidate_records(0, skills, jobs, audit_sha256="a" * 64)
    except ValueError as exc:
        assert "candidate_count" in str(exc)
    else:
        raise AssertionError("zero candidates must be rejected")

    try:
        build_synthetic_candidate_records(4, ["only-one"], jobs, audit_sha256="a" * 64)
    except ValueError as exc:
        assert "two curriculum skills" in str(exc)
    else:
        raise AssertionError("insufficient skill vocabulary must be rejected")


@pytest.mark.parametrize("value", [9999, [2015, 9999]])
def test_synthetic_graduation_year_sentinel_is_rejected_from_filters(monkeypatch, value):
    import tools.analytics_engine.query_validator as query_validator

    monkeypatch.setattr(
        query_validator,
        "discover_dataset_schema",
        lambda dataset_id, classification: {
            "schema_consistent": True,
            "actual_fields": {
                "graduation_year": {
                    "types": ["integer"],
                    "mapping_type": "integer",
                    "searchable": True,
                    "aggregatable": True,
                    "type_conflict": False,
                },
            },
        },
    )
    request = AnalyticsRequest.from_dict({
        "dataset_id": "university_graduates",
        "operation": "aggregate",
        "group_by": ["graduation_year"],
        "metrics": [{"function": "count_documents", "alias": "graduate_count"}],
        "filters": {
            "logic": "and",
            "conditions": [{
                "field": "graduation_year",
                "operator": "between" if isinstance(value, list) else "eq",
                "value": value,
            }],
            "groups": [],
        },
        "sort": [{"field": "graduation_year", "order": "asc"}],
    })

    with pytest.raises(AnalyticsValidationError, match="legacy 9999 sentinel"):
        AnalyticsQueryValidator().validate(request)


def test_synthetic_graduation_year_range_filter_and_grouping_remain_valid(monkeypatch):
    import tools.analytics_engine.query_validator as query_validator

    monkeypatch.setattr(
        query_validator,
        "discover_dataset_schema",
        lambda dataset_id, classification: {
            "schema_consistent": True,
            "actual_fields": {
                "graduation_year": {
                    "types": ["integer"],
                    "mapping_type": "integer",
                    "searchable": True,
                    "aggregatable": True,
                    "type_conflict": False,
                },
            },
        },
    )
    request = AnalyticsRequest.from_dict({
        "dataset_id": "university_graduates",
        "operation": "aggregate",
        "group_by": ["graduation_year"],
        "metrics": [{"function": "count_documents", "alias": "graduate_count"}],
        "filters": {
            "logic": "and",
            "conditions": [{
                "field": "graduation_year",
                "operator": "between",
                "value": [GRADUATION_YEAR_MIN, GRADUATION_YEAR_MAX],
            }],
            "groups": [],
        },
        "sort": [{"field": "graduation_year", "order": "asc"}],
    })

    assert AnalyticsQueryValidator().validate(request).valid
