from datetime import date

import pytest

from tools.computational_engine import monthly_demand

from tools.analytics_engine.field_resolver import FieldResolver
from tools.computational_engine.service import compute
from tools.dataset_registry import (
    canonical_mapping,
    get_operational_contract,
    resolve_scope,
    validate_dataset_field,
)
from tools.datasets.student_outcomes import DATASET_ID, academic_v2_mapping, outcomes_mapping
from tools.metric_registry import METRIC_REGISTRY, get_metric
from tools.semantic_relationships import (
    entity_key,
    get_relationship,
    glossary_term,
    list_relationships,
    relationship_key,
)


def test_scope_defaults_and_explicit_references():
    assert resolve_scope() == (
        "curriculum_catalog_national_real",
        "curriculum_program_rules_national_real",
        "course_skill_evidence_real",
        "job_postings_synthetic_iran_ce",
        "student_outcomes_synthetic_iran_ce",
    )
    assert resolve_scope("reference", dataset_id="job_postings", classification="real") == (
        "job_postings_real",
    )
    with pytest.raises(ValueError, match="outside operational"):
        resolve_scope(dataset_id="labor_market")
    with pytest.raises(ValueError, match="Unknown scope"):
        resolve_scope("all")
    with pytest.raises(ValueError, match="requires one"):
        resolve_scope("reference")
    with pytest.raises(ValueError, match="Select the operational scope"):
        resolve_scope("reference", dataset_id=DATASET_ID, classification="synthetic")


def test_academic_query_fields_share_the_live_mapping_and_preserve_ingest(monkeypatch):
    contract = get_operational_contract(DATASET_ID)
    assert len(contract["record_types"]) == 10
    properties = academic_v2_mapping()["properties"]
    monkeypatch.setattr("tools.analytics_engine.field_resolver.discover_dataset_schema",
                        lambda *args, **kwargs: {"actual_fields": {
                            name: {"types": [spec["type"]]} for name, spec in properties.items()
                        }})
    resolver = FieldResolver(DATASET_ID)
    for field in ("catalog_program_id", "degree_episode_id", "completed_on", "linked_prior_episode_id"):
        assert resolver.resolve_field(field, "filter").profile_type == properties[field]["type"]
        assert validate_dataset_field(DATASET_ID, field, "filter")
    assert canonical_mapping(DATASET_ID) == outcomes_mapping()
    assert "degree_episode_id" not in canonical_mapping(DATASET_ID)["properties"]
    assert "group_by" not in contract["fields"]["completed_on"]["roles"]
    with pytest.raises(ValueError, match="does not exist"):
        validate_dataset_field(DATASET_ID, "degree_episode_uuid", "filter")
    with pytest.raises(ValueError, match="does not support"):
        validate_dataset_field(DATASET_ID, "completed_on", "metric")
    contract["fields"]["completed_on"]["roles"].clear()
    assert get_operational_contract(DATASET_ID)["fields"]["completed_on"]["roles"]


def test_relationship_endpoints_use_registered_fields_and_require_exact_keys():
    for name in list_relationships():
        contract = get_relationship(name)
        for endpoint in (contract.left, contract.right):
            dataset = get_operational_contract(endpoint.dataset)
            assert endpoint.record_type in dataset["record_types"]
            assert set(endpoint.fields) <= dataset["fields"].keys()
    attempt = {"record_type": "academic_course_attempt", "catalog_program_id": "owning_program",
               "program_id": "enrollment_program", "course_id": "CSE-112"}
    assert relationship_key("attempt_catalog_course", "left", attempt) == ("owning_program", "CSE-112")
    assert entity_key("skill", {"skill_id": "PYTHON Programming"}) == ("python",)
    with pytest.raises(ValueError, match="Incomplete program_course"):
        entity_key("program_course", {"course_id": "CSE-112"})
    with pytest.raises(ValueError, match="Unsupported relationship"):
        get_relationship("posting_to_student")
    with pytest.raises(ValueError, match="side"):
        relationship_key("attempt_catalog_course", "inner", attempt)
    with pytest.raises(ValueError, match="requires record type"):
        relationship_key("attempt_catalog_course", "left", {**attempt, "record_type": "student_status"})
    with pytest.raises(ValueError, match="Incomplete relationship key"):
        relationship_key("episode_prior_path", "left", {"record_type": "academic_path", "person_id": "p"})
    assert glossary_term("missing") != glossary_term("zero")


def test_retained_metrics_have_versioned_inputs_on_operational_aliases():
    assert len(METRIC_REGISTRY) == 19
    assert {version for _, version in METRIC_REGISTRY} == {"1.0.0", "2.0.0"}
    for contract in METRIC_REGISTRY.values():
        assert contract.definition.formula and contract.definition.unit
        assert contract.limitation and contract.implementation
        assert set(contract.source_aliases) <= set(resolve_scope())
        for dataset, fields in contract.required_fields:
            assert set(fields) <= get_operational_contract(dataset)["fields"].keys()

    assert compute("demand_count", 3)["result"] == 3
    assert compute("demand_share", 2, 8)["result"] == 25
    assert compute("recorded_share", 2, 5)["result"] == 40
    assert compute("demand_growth", 10, 20)["result"] == 50
    assert compute("demand_share", 0, 0)["limitation"] == "zero_denominator"
    assert get_metric("average_demand_score", "2.0.0").denominator.startswith("Number of computable months")
    with pytest.raises(ValueError, match="Unknown metric"):
        get_metric("observed_alignment_percent", "1.0.0")
    with pytest.raises(ValueError, match="Unknown metric"):
        get_metric("demand_score", "1.0.0")

def test_monthly_demand_deduplicates_and_weights_only_computable_months(monkeypatch):
    entries = [
        ("A", "2024-01-03", ["python", "python"]),
        ("A", "2024-01-03", ["python"]),
        ("B", "2024-01-09", ["linux"]),
        ("C", "2024-02-01", []),
        ("D", "2024-03-19", ["python"]),
    ]
    monkeypatch.setattr(monthly_demand, "scan", lambda *args, **kwargs: (
        {"_source": {"posting_id": posting, "published_at": published, "skills": skills}}
        for posting, published, skills in entries
    ))
    result = monthly_demand.monthly_demand(object(), "Python", date(2024, 1, 1), date(2024, 3, 1))
    assert [row["demand_score"] for row in result["months"]] == [50, None, 100]
    assert [row["denominator"] for row in result["months"]] == [2, 0, 1]
    assert result["average_demand_score"] == 75
    assert result["frequency"] == 2
