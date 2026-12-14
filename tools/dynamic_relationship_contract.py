"""Validation for explicit, versioned relationships between registered datasets."""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy


_IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]{1,62}$")
_FIELD = re.compile(r"^[a-z][a-z0-9_]{0,127}$")
_SEMVER = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
_CARDINALITIES = frozenset({"one_to_one", "one_to_many", "many_to_one", "many_to_many"})
_UNMATCHED_POLICIES = frozenset({"include_anchor", "exclude_anchor", "fail"})


class RelationshipContractError(ValueError):
    """Raised when an explicit relationship contract is malformed."""


def validate_relationship_contract(contract: dict) -> dict:
    """Validate and return a detached normalized relationship definition.

    This checks only relationship metadata. Endpoint existence, field types,
    owner approval, and active dataset versions must be verified by the
    registry before activation and again before execution.
    """
    if not isinstance(contract, dict):
        raise RelationshipContractError("contract must be an object")
    required = {
        "relationship_id", "contract_version", "left", "right", "cardinality",
        "duplicate_policy", "unmatched_policy", "qualification",
    }
    if contract.keys() != required:
        missing = sorted(required - contract.keys())
        extra = sorted(contract.keys() - required)
        raise RelationshipContractError(
            f"contract keys mismatch; missing={missing}, extra={extra}"
        )

    relationship_id = contract["relationship_id"]
    if not isinstance(relationship_id, str) or not _IDENTIFIER.fullmatch(relationship_id):
        raise RelationshipContractError("relationship_id must be a lowercase stable identifier")
    version = contract["contract_version"]
    if not isinstance(version, str) or not _SEMVER.fullmatch(version):
        raise RelationshipContractError("contract_version must use semantic versioning")

    endpoints = {}
    for side in ("left", "right"):
        endpoint = contract[side]
        if not isinstance(endpoint, dict) or endpoint.keys() - {"dataset_id", "fields", "record_type"}:
            raise RelationshipContractError(f"{side} endpoint has unsupported properties")
        if not {"dataset_id", "fields"} <= endpoint.keys():
            raise RelationshipContractError(f"{side} endpoint requires dataset_id and fields")
        dataset_id = endpoint["dataset_id"]
        fields = endpoint["fields"]
        if not isinstance(dataset_id, str) or not _IDENTIFIER.fullmatch(dataset_id):
            raise RelationshipContractError(f"{side} dataset_id must be a lowercase stable identifier")
        if (not isinstance(fields, list) or not fields
                or any(not isinstance(field, str) or not _FIELD.fullmatch(field) for field in fields)
                or len(set(fields)) != len(fields)):
            raise RelationshipContractError(f"{side} fields must be a non-empty list of unique field names")
        record_type = endpoint.get("record_type")
        if record_type is not None and (
            not isinstance(record_type, str) or not _IDENTIFIER.fullmatch(record_type)
        ):
            raise RelationshipContractError(f"{side} record_type must be a lowercase stable identifier")
        endpoints[side] = {"dataset_id": dataset_id, "fields": list(fields)}
        if record_type is not None:
            endpoints[side]["record_type"] = record_type

    if endpoints["left"]["dataset_id"] == endpoints["right"]["dataset_id"]:
        raise RelationshipContractError("self-relationships require a separate reviewed contract type")
    if len(endpoints["left"]["fields"]) != len(endpoints["right"]["fields"]):
        raise RelationshipContractError("left and right join keys must have the same number of fields")
    if contract["cardinality"] not in _CARDINALITIES:
        raise RelationshipContractError("unsupported relationship cardinality")
    if contract["duplicate_policy"] != "enforce_cardinality":
        raise RelationshipContractError("duplicate_policy must enforce the declared cardinality")
    if contract["unmatched_policy"] not in _UNMATCHED_POLICIES:
        raise RelationshipContractError("unsupported unmatched_policy")
    qualification = contract["qualification"]
    if not isinstance(qualification, str) or not qualification.strip() or len(qualification.strip()) > 1000:
        raise RelationshipContractError("qualification must be a non-empty scope and meaning statement")

    normalized = deepcopy(contract)
    normalized["relationship_id"] = relationship_id.strip()
    normalized["qualification"] = qualification.strip()
    normalized["left"] = endpoints["left"]
    normalized["right"] = endpoints["right"]
    return normalized


def relationship_contract_digest(contract: dict) -> str:
    """Return the stable SHA-256 digest used to bind approval to exact content."""
    normalized = validate_relationship_contract(contract)
    encoded = json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()
