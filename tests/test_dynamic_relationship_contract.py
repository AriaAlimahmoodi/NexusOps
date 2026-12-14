from copy import deepcopy

import pytest

from tools.dynamic_relationship_contract import (
    RelationshipContractError,
    relationship_contract_digest,
    validate_relationship_contract,
)


@pytest.fixture
def contract():
    return {
        "relationship_id": "course_skill_map",
        "contract_version": "1.0.0",
        "left": {"dataset_id": "national_courses", "fields": ["program_id", "course_id"]},
        "right": {"dataset_id": "uploaded_skill_courses", "fields": ["program_id", "course_id"]},
        "cardinality": "one_to_many",
        "duplicate_policy": "enforce_cardinality",
        "unmatched_policy": "include_anchor",
        "qualification": "Join only within the same program and course code.",
    }


def test_valid_relationship_is_returned_as_detached_normalized_copy(contract):
    normalized = validate_relationship_contract(contract)
    normalized["left"]["fields"].clear()
    assert contract["left"]["fields"] == ["program_id", "course_id"]
    assert relationship_contract_digest(contract) == relationship_contract_digest(deepcopy(contract))


@pytest.mark.parametrize(
    "mutate",
    [
        lambda value: value.update(relationship_id="Bad-ID"),
        lambda value: value.update(contract_version="v1"),
        lambda value: value["left"].update(dataset_id="Unknown dataset"),
        lambda value: value["left"].update(fields=[]),
        lambda value: value["right"].update(fields=["program_id"]),
        lambda value: value.update(cardinality="many_to_zero"),
        lambda value: value.update(duplicate_policy="silently_keep_first"),
        lambda value: value.update(unmatched_policy="guess_by_name"),
        lambda value: value.update(qualification="  "),
        lambda value: value.update(unreviewed=True),
    ],
)
def test_invalid_relationship_contract_is_rejected(contract, mutate):
    mutate(contract)
    with pytest.raises(RelationshipContractError):
        validate_relationship_contract(contract)


def test_relationship_keys_must_have_equal_arity_and_distinct_datasets(contract):
    contract["right"]["fields"] = ["course_id"]
    with pytest.raises(RelationshipContractError, match="same number"):
        validate_relationship_contract(contract)

    contract["right"]["dataset_id"] = contract["left"]["dataset_id"]
    contract["right"]["fields"] = ["program_id", "course_id"]
    with pytest.raises(RelationshipContractError, match="self-relationships"):
        validate_relationship_contract(contract)
