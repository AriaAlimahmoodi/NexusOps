import pytest

from tools.dataset_registry import (
    DATASET_PROFILES,
    get_dataset_profile,
    list_registered_datasets,
    validate_dataset_field,
)


EXPECTED_DATASETS = {
    "university_courses",
    "labor_market",
    "job_postings",
    "job_postings_synthetic_iran_ce",
    "student_outcomes_synthetic_iran_ce",
    "university_graduates",
    "course_graduate_records",
    "skill_mapping",
    "curriculum_catalog",
    "course_skill_evidence",
    "national_curriculum_catalog",
    "national_curriculum_program_rules",
    "iranitjobs2021_market",
}


def test_all_primary_indexes_are_registered_for_single_dataset_analytics():
    assert set(DATASET_PROFILES) == EXPECTED_DATASETS
    expected_indexes = {
        profile["index"] for profile in DATASET_PROFILES.values()
    }
    assert {
        item["index"] for item in list_registered_datasets()
    } == expected_indexes
    assert all(item["fields"] for item in list_registered_datasets())
    assert all(
        item["query_targets"]
        for item in list_registered_datasets()
        if item["data_classification"] != "unspecified"
    )


def test_unified_market_source_registry_includes_all_market_inputs_once():
    from tools.dataset_registry import get_unified_market_sources

    sources = get_unified_market_sources()
    assert [item["source_id"] for item in sources] == [
        "jobvision_real",
        "jobvision_synthetic",
        "iranitjobs2021_real",
        "manual_market_fixture_synthetic",
    ]
    assert {item["classification"] for item in sources} == {"real", "synthetic"}
    assert {item["index"] for item in sources} == {
        "job_postings_real",
        "job_postings_synthetic",
        "iranitjobs2021_market_real",
        "labor_market",
    }
    assert sources[-1]["grain"] == "skill_demand_observation"


@pytest.mark.parametrize(
    ("dataset_id", "field", "role"),
    [
        ("university_graduates", "career_relevance", "metric"),
        ("university_graduates", "major", "group_by"),
        ("course_graduate_records", "graduate_id", "filter"),
        ("course_graduate_records", "course_name", "group_by"),
        ("skill_mapping", "market_gap", "metric"),
        ("skill_mapping", "skill", "group_by"),
        ("labor_market", "demand_score", "metric"),
        ("university_courses", "course_name", "group_by"),
    ],
)
def test_registered_field_roles(dataset_id, field, role):
    assert validate_dataset_field(dataset_id, field, role) is True


def test_profile_is_returned_as_deep_copy():
    profile = get_dataset_profile("skill_mapping")
    profile["fields"]["market_gap"]["roles"].clear()

    fresh_profile = get_dataset_profile("skill_mapping")
    assert "metric" in fresh_profile["fields"]["market_gap"]["roles"]


def test_unknown_dataset_is_rejected():
    with pytest.raises(ValueError, match="not registered"):
        get_dataset_profile("unknown_dataset")


def test_non_operational_profiles_do_not_probe_dynamic_registry():
    from tools.dataset_registry import get_operational_contract

    class NoRegistryProbe:
        def __getattr__(self, name):
            raise AssertionError(f"unexpected Elasticsearch access: {name}")

    for dataset_id in ("labor_market", "*"):
        with pytest.raises(ValueError, match="not active"):
            get_operational_contract(dataset_id, client=NoRegistryProbe())


def test_registered_profiles_separate_synthetic_and_real_indexes():
    from tools.dataset_registry import get_dataset_index

    for dataset_id, profile in DATASET_PROFILES.items():
        if profile.get("supported_classifications") == ["synthetic"]:
            assert get_dataset_index(dataset_id, "synthetic") == profile["index"]
            with pytest.raises(ValueError, match="does not support real"):
                get_dataset_index(dataset_id, "real")
            continue
        if profile.get("supported_classifications") == ["real"]:
            assert profile["data_classification"] == "real"
            assert get_dataset_index(dataset_id, "real") == profile["real_index"]
            with pytest.raises(ValueError, match="does not support synthetic"):
                get_dataset_index(dataset_id, "synthetic")
            continue

        assert profile["data_classification"] == "synthetic"
        assert profile["real_index"] == f"{dataset_id}_real"
        expected_index = (
            f"{dataset_id}_synthetic"
            if dataset_id in {
                "job_postings",
                "university_graduates",
                "university_courses",
                "course_graduate_records",
                "skill_mapping",
            }
            else dataset_id
        )
        assert get_dataset_index(dataset_id, "synthetic") == expected_index
        assert get_dataset_index(dataset_id, "real") == f"{dataset_id}_real"

def test_provenance_contract_is_separate_from_analytical_schema():
    provenance_fields = {
        "source",
        "observed_at",
        "published_at",
        "collection_batch",
        "time_granularity",
        "generation_version",
        "generator",
        "valid_from",
        "valid_until",
    }

    for profile in DATASET_PROFILES.values():
        assert provenance_fields.isdisjoint(profile["fields"])
        if profile["dataset_id"] == "student_outcomes_synthetic_iran_ce":
            assert set(profile["provenance_contract"]["required_fields"]) == {
                "observed_on", "collection_batch", "generator", "generator_version",
            }
            continue
        assert set(profile["provenance_contract"]["required_fields"]) == {
            "source",
            "observed_at",
            "collection_batch",
            "time_granularity",
        }


def test_education_v2_schema_keeps_real_contract_separate():
    from tools.dataset_registry import canonical_mapping, get_dataset_profile

    courses = get_dataset_profile("university_courses")
    assert courses["schema_version"] == "2.0.0"
    assert "course_category" in courses["validation"]["required_fields"]
    assert "course_category" not in courses["synthetic_validation"]["required_fields"]
    assert {"course_type", "study_level"} <= set(courses["fields"])
    source_reference = canonical_mapping("university_courses")["properties"]["source_reference"]
    assert source_reference["type"] == "object"
    assert source_reference["properties"]["pdf_page"]["type"] == "integer"
    from tools.datasets.synthetic_education_v2 import SOURCE_REFERENCE
    assert "filter" not in SOURCE_REFERENCE.get("roles", [])

    links = get_dataset_profile("course_graduate_records")
    assert links["document_id_fields"] == ["course_id", "graduate_id"]
    assert links["synthetic_document_id_fields"] == ["record_id"]
    assert "job_field" in links["validation"]["required_fields"]
    assert "job_field" not in links["synthetic_validation"]["required_fields"]

    mappings = get_dataset_profile("skill_mapping")
    assert mappings["document_id_fields"] == ["skill", "course_id"]
    assert mappings["synthetic_document_id_fields"] == ["mapping_id"]
    assert "market_gap" in mappings["validation"]["required_fields"]
    assert "market_gap" not in mappings["synthetic_validation"]["required_fields"]

    postings = get_dataset_profile("job_postings")
    assert postings["index"] == "job_postings_synthetic"
    assert {"generation_version", "generator"} <= set(
        postings["provenance_contract"]["optional_fields"]
    )


def test_education_v2_registry_resolves_published_synthetic_aliases():
    from tools.dataset_registry import get_dataset_index

    datasets = (
        "university_graduates",
        "university_courses",
        "course_graduate_records",
        "skill_mapping",
    )
    for dataset in datasets:
        assert get_dataset_index(dataset, "synthetic") == dataset + "_synthetic"


def test_dataset_index_resolution_requires_classification_and_isolated_target(
    monkeypatch,
):
    import pytest
    import tools.dataset_registry as registry

    with pytest.raises(TypeError):
        registry.get_dataset_index("skill_mapping")

    monkeypatch.setitem(
        registry.DATASET_PROFILES,
        "missing_synthetic",
        {
            "dataset_id": "missing_synthetic",
            "real_index": "missing_synthetic_real",
        },
    )
    with pytest.raises(ValueError, match="no isolated synthetic index"):
        registry.get_dataset_index("missing_synthetic", "synthetic")


def test_national_curriculum_profiles_have_fulltext_and_real_only_contracts():
    from tools.dataset_registry import canonical_mapping, get_dataset_profile

    catalog = get_dataset_profile("national_curriculum_catalog")
    assert catalog["supported_classifications"] == ["real"]
    assert catalog["index"] is None
    assert catalog["real_index"] == "curriculum_catalog_national_real"
    assert catalog["fields"]["syllabus_text_fa"]["type"] == "text"
    assert "source_document_sha256" in canonical_mapping(
        "national_curriculum_catalog"
    )["properties"]

    rules = get_dataset_profile("national_curriculum_program_rules")
    assert rules["supported_classifications"] == ["real"]
    assert rules["real_index"] == "curriculum_program_rules_national_real"
    assert rules["fields"]["fixed_course_catalog"]["type"] == "boolean"
