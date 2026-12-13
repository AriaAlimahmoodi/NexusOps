import pytest

from tools.data_governance import (
    audit_dataset_provenance,
    audit_skill_mapping,
    validate_record_provenance,
)


def test_provenance_accepts_traceable_timezone_aware_record():
    record = {
        "source": "https://example.org/dataset/record-1",
        "observed_at": "2026-10-01T12:30:00Z",
        "published_at": "2026-09-30T08:00:00+00:00",
        "collection_batch": "batch-2026-10-01",
        "time_granularity": "daily",
    }
    assert validate_record_provenance(record) == []


def test_provenance_requires_source_observation_time_and_batch():
    issues = validate_record_provenance({"graduate_id": "G0001"})
    assert {item["field"] for item in issues} == {
        "source", "observed_at", "collection_batch", "time_granularity",
    }
    assert all(item["code"] == "MISSING_PROVENANCE_FIELD" for item in issues)


@pytest.mark.parametrize("timestamp", [
    "2026-10-01T12:30:00",
    "not-a-date",
])
def test_provenance_rejects_invalid_or_timezone_naive_observation_time(timestamp):
    issues = validate_record_provenance({
        "source": "source:one",
        "observed_at": timestamp,
        "collection_batch": "batch-1",
        "time_granularity": "daily",
    })
    assert any(item["code"] == "INVALID_TIMESTAMP" for item in issues)


def test_provenance_rejects_publication_after_observation():
    issues = validate_record_provenance({
        "source": "source:one",
        "published_at": "2026-10-02T00:00:00Z",
        "observed_at": "2026-10-01T00:00:00Z",
        "collection_batch": "batch-1",
        "time_granularity": "daily",
    })
    assert any(item["code"] == "PUBLICATION_AFTER_OBSERVATION" for item in issues)


def test_dataset_audit_distinguishes_verified_unverified_and_invalid_records():
    result = audit_dataset_provenance([
        {
            "_id": "verified",
            "source": "source:one",
            "observed_at": "2026-10-01T00:00:00Z",
            "collection_batch": "batch-1",
            "time_granularity": "daily",
        },
        {"_id": "legacy"},
        {
            "_id": "invalid",
            "source": "source:two",
            "observed_at": "bad-date",
            "collection_batch": "batch-2",
            "time_granularity": "daily",
        },
    ], dataset_id="labor_market")
    assert result["total_records"] == 3
    assert result["verified_records"] == 1
    assert result["unverified_records"] == 1
    assert result["invalid_records"] == 1
    assert result["provenance_coverage"] == pytest.approx(1 / 3)


def test_skill_mapping_validates_course_skill_and_gap_definition():
    result = audit_skill_mapping(
        mappings=[{
            "_id": "m1",
            "skill": "Python",
            "course_id": "C001",
            "course_name": "برنامه‌سازی",
            "course_coverage": 2.0,
            "market_demand": 4.5,
            "market_gap": 2.5,
        }],
        courses=[{"course_id": "C001", "course_name": "برنامه‌سازی"}],
        market_records=[{"skill": "Python"}],
    )
    assert result["valid_records"] == 1
    assert result["invalid_records"] == 0
    assert result["gap_definition"] == "market_gap = market_demand - course_coverage"


def test_skill_mapping_reports_broken_references_and_gap_formula_mismatch():
    result = audit_skill_mapping(
        mappings=[{
            "_id": "m2",
            "skill": "Unknown",
            "course_id": "C999",
            "course_name": "Missing",
            "course_coverage": 2.0,
            "market_demand": 4.5,
            "market_gap": 1.0,
        }],
        courses=[],
        market_records=[],
    )
    codes = {item["code"] for item in result["issues"]}
    assert {
        "UNKNOWN_MARKET_SKILL",
        "UNKNOWN_COURSE",
        "MARKET_GAP_FORMULA_MISMATCH",
    } <= codes


def test_skill_mapping_rejects_boolean_metrics_and_duplicate_pairs():
    base = {
        "skill": "Python",
        "course_id": "C001",
        "course_name": "Programming",
        "course_coverage": True,
        "market_demand": 4.0,
        "market_gap": 3.0,
    }
    result = audit_skill_mapping(
        mappings=[base, {**base, "course_coverage": 1.0}],
        courses=[{"course_id": "C001", "course_name": "Programming"}],
        market_records=[{"skill": "Python"}],
    )
    codes = {item["code"] for item in result["issues"]}
    assert "INVALID_MAPPING_METRIC" in codes
    assert "DUPLICATE_SKILL_COURSE_MAPPING" in codes


def test_skill_mapping_rejects_invalid_gap_tolerance():
    with pytest.raises(ValueError, match="gap_tolerance"):
        audit_skill_mapping([], [], [], gap_tolerance=-1)


def test_all_dataset_profiles_register_provenance_contracts():
    from tools.data_governance import REQUIRED_PROVENANCE_FIELDS, OPTIONAL_PROVENANCE_FIELDS
    from tools.dataset_registry import DATASET_PROFILES, canonical_mapping

    for dataset_id, profile in DATASET_PROFILES.items():
        contract = profile["provenance_contract"]
        required = set(contract["required_fields"])
        optional = set(contract["optional_fields"])
        properties = canonical_mapping(dataset_id)["properties"]
        assert required and "collection_batch" in required, dataset_id
        assert not required & optional, dataset_id
        assert required | optional <= set(properties), dataset_id
        # The generic real normalizer requires traceable source and timestamps;
        # synthetic-only schemas can declare their own provenance contract.
        if "real" in profile.get("supported_classifications", ("synthetic", "real")):
            assert set(REQUIRED_PROVENANCE_FIELDS) <= required, dataset_id
            assert set(OPTIONAL_PROVENANCE_FIELDS) <= optional, dataset_id


def test_academic_synthetic_provenance_preserves_generator_lineage():
    from tools.datasets.student_outcomes import DATASET_ID, academic_v2_mapping
    from tools.dataset_registry import get_dataset_profile

    profile = get_dataset_profile(DATASET_ID)
    required = set(profile["provenance_contract"]["required_fields"])
    assert {"observed_on", "collection_batch", "generator", "generator_version"} <= required
    assert required <= set(academic_v2_mapping()["properties"])


def test_synthetic_audit_marks_records_as_synthetic_not_unverified():
    result = audit_dataset_provenance(
        [{"_id": "legacy-1"}, {"_id": "legacy-2"}],
        dataset_id="university_graduates",
        classification="synthetic",
    )
    assert result["classification"] == "synthetic"
    assert result["synthetic_records"] == 2
    assert result["unverified_records"] == 0
    assert result["provenance_coverage"] is None


def test_real_provenance_requires_time_granularity():
    issues = validate_record_provenance({
        "source": "source:one",
        "observed_at": "2026-10-01T00:00:00Z",
        "collection_batch": "batch-1",
    })
    assert any(
        item["code"] == "MISSING_PROVENANCE_FIELD"
        and item["field"] == "time_granularity"
        for item in issues
    )


def test_provenance_rejects_incomplete_or_reversed_validity_window():
    incomplete = validate_record_provenance({
        "source": "source:one",
        "observed_at": "2026-10-01T00:00:00Z",
        "collection_batch": "batch-1",
        "time_granularity": "daily",
        "valid_from": "2026-09-01T00:00:00Z",
    })
    assert any(item["code"] == "INCOMPLETE_VALIDITY_WINDOW" for item in incomplete)

    reversed = validate_record_provenance({
        "source": "source:one",
        "observed_at": "2026-10-01T00:00:00Z",
        "collection_batch": "batch-1",
        "time_granularity": "daily",
        "valid_from": "2026-10-02T00:00:00Z",
        "valid_until": "2026-10-01T00:00:00Z",
    })
    assert any(item["code"] == "INVALID_VALIDITY_WINDOW" for item in reversed)


def test_synthetic_skill_mapping_allows_unavailable_metrics_but_real_does_not():
    from tools.data_governance import audit_skill_mapping

    base = {
        "skill": "data-analysis",
        "course_id": "C001",
        "course_name": "Data Analysis",
    }
    courses = [{"course_id": "C001", "course_name": "Data Analysis"}]
    market = [{"skill": "Data Analysis"}]

    synthetic = audit_skill_mapping(
        mappings=[{**base, "data_classification": "synthetic"}],
        courses=courses,
        market_records=market,
    )
    assert synthetic["valid_records"] == 1
    assert synthetic["invalid_records"] == 0

    real = audit_skill_mapping(
        mappings=[{**base, "data_classification": "real"}],
        courses=courses,
        market_records=market,
    )
    assert real["invalid_records"] == 1
    assert sum(
        issue["code"] == "INVALID_MAPPING_METRIC"
        for issue in real["issues"]
    ) == 3


@pytest.mark.parametrize("classification,wrong", [("real", "synthetic"), ("synthetic", "real"),
                                                 ("real", ["real"]), ("synthetic", "unknown")])
def test_di5_provenance_audit_rejects_explicit_wrong_classification(classification, wrong):
    record = {"source": "fixture", "observed_at": "2026-01-01T00:00:00Z",
              "collection_batch": "batch", "time_granularity": "daily",
              "data_classification": wrong}
    report = audit_dataset_provenance([record, None], dataset_id="fixture", classification=classification)
    assert report["invalid_records"] == 2
    assert report["verified_records"] == report["synthetic_records"] == 0
    assert {issue["code"] for issue in report["issues"]} == {"CLASSIFICATION_CONFLICT", "INVALID_RECORD"}
