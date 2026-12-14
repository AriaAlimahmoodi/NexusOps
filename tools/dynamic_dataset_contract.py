"""Deterministic validation for versioned dynamic dataset contracts.

This module validates metadata only. It does not register datasets, authorize
queries, contact Elasticsearch, or infer relationships.
"""

from __future__ import annotations

import re
from copy import deepcopy


_DATASET_ID = re.compile(r"^[a-z][a-z0-9_]{1,62}$")
_FIELD = re.compile(r"^[a-z][a-z0-9_]{0,127}$")
_SEMVER = re.compile(r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
_INDEX = re.compile(r"^[a-z0-9][a-z0-9._-]{0,254}$")

ELASTICSEARCH_FIELD_TYPES = frozenset({
    "boolean", "date", "double", "float", "integer", "keyword", "long",
    "short", "text",
})
FIELD_ROLES = frozenset({
    "dimension", "filter", "group_by", "identifier", "metric", "sort",
})
AGGREGATIONS_BY_TYPE = {
    "integer": frozenset({"avg", "max", "min", "sum"}),
    "long": frozenset({"avg", "max", "min", "sum"}),
    "float": frozenset({"avg", "max", "min", "sum"}),
    "double": frozenset({"avg", "max", "min", "sum"}),
}
CONTRACT_OPERATIONS = frozenset({
    "retrieve", "count", "filter", "group_by", "sort", "sum", "avg",
    "min", "max",
})
CLASSIFICATIONS = frozenset({"real", "synthetic"})
PROVENANCE_FIELDS = frozenset({
    "source", "observed_at", "published_at", "collection_batch",
    "time_granularity", "valid_from", "valid_until", "generation_version",
    "generator",
})


class DatasetContractError(ValueError):
    """Raised when a dynamic dataset contract is malformed or unsafe."""


def validate_dataset_contract(contract: dict) -> dict:
    """Validate and return a detached normalized contract dictionary."""
    if not isinstance(contract, dict):
        raise DatasetContractError("contract must be an object")
    required = {
        "dataset_id", "contract_version", "grain", "identity_fields",
        "classification", "provenance", "fields", "operations", "storage",
        "compatibility", "relationships",
    }
    missing = required - contract.keys()
    extra = contract.keys() - required
    if missing:
        raise DatasetContractError(f"missing contract keys: {sorted(missing)}")
    if extra:
        raise DatasetContractError(f"unsupported contract keys: {sorted(extra)}")

    dataset_id = contract["dataset_id"]
    if not isinstance(dataset_id, str) or not _DATASET_ID.fullmatch(dataset_id):
        raise DatasetContractError("dataset_id must be a lowercase stable identifier")
    if not isinstance(contract["contract_version"], str) or not _SEMVER.fullmatch(
        contract["contract_version"]
    ):
        raise DatasetContractError("contract_version must use semantic versioning")
    if not isinstance(contract["grain"], str) or not contract["grain"].strip():
        raise DatasetContractError("grain must describe one record per document")
    if not isinstance(contract["classification"], str) or contract["classification"] not in CLASSIFICATIONS:
        raise DatasetContractError("classification must be real or synthetic")

    fields = contract["fields"]
    if not isinstance(fields, dict) or not fields:
        raise DatasetContractError("fields must be a non-empty object")
    for name, spec in fields.items():
        if not isinstance(name, str) or not _FIELD.fullmatch(name):
            raise DatasetContractError(f"invalid field name: {name!r}")
        if not isinstance(spec, dict) or set(spec) - {"type", "roles", "aggregations", "required"}:
            raise DatasetContractError(f"invalid field specification for {name}")
        field_type = spec.get("type")
        if not isinstance(field_type, str) or field_type not in ELASTICSEARCH_FIELD_TYPES:
            raise DatasetContractError(f"unsupported Elasticsearch type for {name}")
        roles = spec.get("roles")
        if (not isinstance(roles, list) or not roles
                or any(not isinstance(role, str) for role in roles)
                or len(set(roles)) != len(roles)
                or not set(roles) <= FIELD_ROLES):
            raise DatasetContractError(f"invalid roles for {name}")
        aggregations = spec.get("aggregations", [])
        allowed_aggregations = AGGREGATIONS_BY_TYPE.get(field_type, frozenset())
        if (not isinstance(aggregations, list)
                or any(not isinstance(item, str) for item in aggregations)
                or len(set(aggregations)) != len(aggregations)
                or not set(aggregations) <= allowed_aggregations):
            raise DatasetContractError(f"invalid aggregations for {name}")
        if "required" in spec and not isinstance(spec["required"], bool):
            raise DatasetContractError(f"required must be boolean for {name}")

    identity = contract["identity_fields"]
    if (not isinstance(identity, list) or not identity
            or any(not isinstance(field, str) for field in identity)
            or len(set(identity)) != len(identity)
            or any(field not in fields for field in identity)):
        raise DatasetContractError("identity_fields must name unique declared fields")
    if any("identifier" not in fields[field]["roles"] for field in identity):
        raise DatasetContractError("every identity field must have the identifier role")

    provenance = contract["provenance"]
    if not isinstance(provenance, dict) or set(provenance) != {"required_fields", "optional_fields"}:
        raise DatasetContractError("provenance must declare required_fields and optional_fields")
    required_provenance = provenance["required_fields"]
    optional_provenance = provenance["optional_fields"]
    if (not isinstance(required_provenance, list) or not isinstance(optional_provenance, list)
            or any(not isinstance(field, str) for field in required_provenance + optional_provenance)
            or len(set(required_provenance)) != len(required_provenance)
            or len(set(optional_provenance)) != len(optional_provenance)
            or set(required_provenance) & set(optional_provenance)
            or not set(required_provenance + optional_provenance) <= PROVENANCE_FIELDS):
        raise DatasetContractError("provenance fields must use the supported vocabulary")
    if set(required_provenance + optional_provenance) & fields.keys():
        raise DatasetContractError("provenance fields must be separate from analytical fields")

    operations = contract["operations"]
    if (not isinstance(operations, list)
            or any(not isinstance(operation, str) for operation in operations)
            or not {"retrieve", "count"} <= set(operations)
            or len(set(operations)) != len(operations)
            or not set(operations) <= CONTRACT_OPERATIONS):
        raise DatasetContractError("operations must be a unique supported read-only operation list")
    for field in fields.values():
        field_ops = set(field["roles"]) & {"filter", "group_by", "sort"}
        if "metric" in field["roles"]:
            field_ops.update(field.get("aggregations", []))
        if not field_ops <= set(operations):
            raise DatasetContractError("operations do not cover declared field roles")

    storage = contract["storage"]
    if not isinstance(storage, dict) or set(storage) != {"alias", "physical_index"}:
        raise DatasetContractError("storage must specify alias and physical_index")
    alias, physical = storage["alias"], storage["physical_index"]
    if (not isinstance(alias, str) or not _INDEX.fullmatch(alias) or alias.startswith("_")
            or not isinstance(physical, str) or not _INDEX.fullmatch(physical)
            or physical == alias):
        raise DatasetContractError("storage alias and physical_index must be distinct valid names")
    if alias.startswith("nexusops_migration_"):
        raise DatasetContractError("logical alias cannot be a migration physical index")

    compatibility = contract["compatibility"]
    if compatibility != {"policy": "additive_optional_fields"}:
        raise DatasetContractError("unsupported compatibility policy")
    if contract["relationships"] != []:
        raise DatasetContractError("relationships require a separate reviewed contract")

    normalized = deepcopy(contract)
    normalized["grain"] = contract["grain"].strip()
    return normalized


def check_contract_compatibility(previous: dict, candidate: dict) -> dict:
    """Apply the additive-optional-fields policy for a candidate contract.

    Existing contracts can retain their version or increment a minor/patch
    version when only optional fields are added. Breaking changes require a
    new major version and are reported as incompatible for automatic activation.
    """
    old = validate_dataset_contract(previous)
    new = validate_dataset_contract(candidate)
    stable_keys = (
        "dataset_id", "grain", "identity_fields", "classification", "provenance",
        "operations", "storage", "compatibility", "relationships",
    )
    changed = [key for key in stable_keys if old[key] != new[key]]
    if changed:
        return {"compatible": False, "reason": "stable contract attributes changed", "changed": changed}
    old_fields, new_fields = old["fields"], new["fields"]
    removed = sorted(old_fields.keys() - new_fields.keys())
    modified = sorted(name for name in old_fields.keys() & new_fields.keys()
                      if old_fields[name] != new_fields[name])
    added_required = sorted(name for name in new_fields.keys() - old_fields.keys()
                            if new_fields[name].get("required", False))
    old_version = tuple(map(int, old["contract_version"].split(".")))
    new_version = tuple(map(int, new["contract_version"].split(".")))
    if new_version == old_version and old != new:
        return {"compatible": False, "reason": "contract content changed without a version increment"}
    breaking = bool(removed or modified or added_required)
    if breaking and new_version[0] <= old_version[0]:
        return {"compatible": False, "reason": "breaking change requires a new major version",
                "removed_fields": removed, "modified_fields": modified,
                "added_required_fields": added_required}
    if breaking:
        return {"compatible": False,
                "reason": "major-version migration requires explicit review",
                "removed_fields": removed, "modified_fields": modified,
                "added_required_fields": added_required}
    if new_version < old_version:
        return {"compatible": False, "reason": "contract version cannot move backwards"}
    return {"compatible": True, "reason": "contract follows declared compatibility policy",
            "added_optional_fields": sorted(new_fields.keys() - old_fields.keys())}
