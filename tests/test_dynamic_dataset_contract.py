from copy import deepcopy

import pytest

from tools.dynamic_dataset_contract import (
    DatasetContractError,
    check_contract_compatibility,
    validate_dataset_contract,
)


@pytest.fixture
def contract():
    return {
        "dataset_id": "uploaded_skill_courses",
        "contract_version": "1.0.0",
        "grain": "one skill observation for one course in one source batch",
        "identity_fields": ["record_id"],
        "classification": "real",
        "provenance": {
            "required_fields": ["source", "collection_batch"],
            "optional_fields": ["observed_at"],
        },
        "fields": {
            "record_id": {"type": "keyword", "roles": ["identifier", "filter"]},
            "course_id": {"type": "keyword", "roles": ["dimension", "filter", "group_by"]},
            "skill": {"type": "keyword", "roles": ["dimension", "filter", "group_by"]},
            "demand_score": {
                "type": "float", "roles": ["metric", "filter", "sort"],
                "aggregations": ["avg", "min", "max"],
            },
        },
        "operations": ["retrieve", "count", "filter", "group_by", "sort", "avg", "min", "max"],
        "storage": {
            "alias": "uploaded_skill_courses_real",
            "physical_index": "uploaded_skill_courses_real_v1_0_0",
        },
        "compatibility": {"policy": "additive_optional_fields"},
        "relationships": [],
    }


def test_valid_contract_is_returned_as_detached_copy(contract):
    validated = validate_dataset_contract(contract)
    validated["fields"]["skill"]["roles"].clear()
    assert contract["fields"]["skill"]["roles"] == ["dimension", "filter", "group_by"]


@pytest.mark.parametrize(
    "mutate",
    [
        lambda value: value.update(dataset_id="Bad-ID"),
        lambda value: value.update(contract_version="v1"),
        lambda value: value.update(grain="  "),
        lambda value: value.update(classification="unknown"),
        lambda value: value["fields"]["demand_score"].update(type="geo_point"),
        lambda value: value["fields"]["skill"].update(roles=["group_by", "not_a_role"]),
        lambda value: value["identity_fields"].append("undeclared"),
        lambda value: value["provenance"]["required_fields"].append("course_id"),
        lambda value: value["operations"].append("delete"),
        lambda value: value["storage"].update(alias="_all"),
        lambda value: value.update(relationships=[{"left": "course_id", "right": "course_id"}]),
        lambda value: value.update(unreviewed=True),
    ],
)
def test_invalid_contract_is_rejected(contract, mutate):
    mutate(contract)
    with pytest.raises(DatasetContractError):
        validate_dataset_contract(contract)


def test_optional_field_addition_is_compatible(contract):
    next_contract = deepcopy(contract)
    next_contract["contract_version"] = "1.1.0"
    next_contract["fields"]["course_level"] = {
        "type": "keyword", "roles": ["dimension", "filter", "group_by"],
    }
    assert check_contract_compatibility(contract, next_contract) == {
        "compatible": True,
        "reason": "contract follows declared compatibility policy",
        "added_optional_fields": ["course_level"],
    }


def test_breaking_field_change_requires_new_major_and_is_not_auto_compatible(contract):
    next_contract = deepcopy(contract)
    next_contract["contract_version"] = "2.0.0"
    next_contract["fields"]["skill"]["type"] = "text"
    result = check_contract_compatibility(contract, next_contract)
    assert result["compatible"] is False
    assert result["reason"] == "major-version migration requires explicit review"
    assert result["modified_fields"] == ["skill"]


def test_breaking_change_without_major_bump_is_rejected(contract):
    next_contract = deepcopy(contract)
    next_contract["contract_version"] = "1.1.0"
    next_contract["fields"]["skill"]["type"] = "text"
    result = check_contract_compatibility(contract, next_contract)
    assert result["compatible"] is False
    assert result["reason"] == "breaking change requires a new major version"


def test_version_cannot_move_backwards(contract):
    next_contract = deepcopy(contract)
    next_contract["contract_version"] = "0.9.0"
    assert check_contract_compatibility(contract, next_contract)["compatible"] is False


def test_operation_permissions_cannot_change_as_compatible(contract):
    next_contract = deepcopy(contract)
    next_contract["contract_version"] = "1.1.0"
    next_contract["operations"].append("sum")
    result = check_contract_compatibility(contract, next_contract)
    assert result["compatible"] is False
    assert result["changed"] == ["operations"]
