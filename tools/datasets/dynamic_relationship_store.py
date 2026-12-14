"""Elasticsearch persistence for approved dynamic relationship contracts."""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone

from tools.datasets.dynamic_contract_store import (
    DynamicDatasetContractStore,
    DynamicDatasetRegistryConflict,
    DynamicDatasetRegistryError,
    REGISTRY_INDEX,
    _error_name,
    _required_actor,
    _status_code,
)
from tools.dynamic_relationship_contract import (
    relationship_contract_digest,
    validate_relationship_contract,
)


def _contract_id(relationship_id: str, version: str) -> str:
    return f"relationship__{relationship_id}__{version}"


def _active_id(relationship_id: str) -> str:
    return f"relationship_active__{relationship_id}"


class DynamicRelationshipContractStore:
    """Immutable relationship versions with approval and CAS active pointers."""

    def __init__(self, client, *, index: str = REGISTRY_INDEX):
        self.client = client
        self.index = index
        self._registry = DynamicDatasetContractStore(client, index=index)

    def _verify_endpoints(self, contract):
        from tools.dataset_registry import (
            get_operational_contract,
            verify_active_dynamic_dataset_target,
        )

        endpoint_contracts = {}
        for side in ("left", "right"):
            endpoint = contract[side]
            try:
                dataset = get_operational_contract(endpoint["dataset_id"], client=self.client)
            except (TypeError, ValueError) as exc:
                raise DynamicDatasetRegistryConflict(
                    f"{side} endpoint is not an active operational dataset."
                ) from exc
            if dataset.get("dynamic_contract"):
                try:
                    verify_active_dynamic_dataset_target(
                        endpoint["dataset_id"],
                        expected_version=dataset["contract_version"],
                        expected_digest=dataset["contract_digest"],
                        client=self.client,
                    )
                except DynamicDatasetRegistryError as exc:
                    raise DynamicDatasetRegistryConflict(
                        f"{side} dynamic endpoint no longer matches its active schema."
                    ) from exc
            record_type = endpoint.get("record_type")
            record_types = dataset.get("record_types", {})
            if record_type is not None and record_type not in record_types:
                raise DynamicDatasetRegistryConflict(
                    f"{side} endpoint record type is not registered."
                )
            if record_type is None and dataset.get("physical_record_type_field"):
                raise DynamicDatasetRegistryConflict(
                    f"{side} endpoint must select one registered record type."
                )
            fields = dataset.get("fields", {})
            selected = []
            for name in endpoint["fields"]:
                spec = fields.get(name)
                if (spec is None or "filter" not in spec.get("roles", ())
                        or spec.get("type") not in {"keyword", "integer", "long"}):
                    raise DynamicDatasetRegistryConflict(
                        f"{side} join field '{name}' must be an exact filterable scalar."
                    )
                selected.append(spec["type"])
            endpoint_contracts[side] = (dataset, selected)
        if endpoint_contracts["left"][1] != endpoint_contracts["right"][1]:
            raise DynamicDatasetRegistryConflict("Relationship endpoint key field types do not match.")
        return endpoint_contracts

    def _read_contract(self, relationship_id, version):
        hit = self._registry._read(_contract_id(relationship_id, version))
        if not hit:
            return None
        record = hit["_source"]
        try:
            contract = validate_relationship_contract(record.get("contract"))
        except (TypeError, ValueError) as exc:
            raise DynamicDatasetRegistryError("Stored relationship failed validation.") from exc
        digest = relationship_contract_digest(contract)
        if (record.get("record_type") != "relationship_contract_version"
                or record.get("dataset_id") != relationship_id
                or record.get("contract_version") != version
                or contract["relationship_id"] != relationship_id
                or contract["contract_version"] != version
                or record.get("contract_digest") != digest):
            raise DynamicDatasetRegistryError("Stored relationship does not match its registry digest.")
        return hit

    def get_contract_state(self, relationship_id, version):
        if not self._registry._require_index():
            return None
        hit = self._read_contract(relationship_id, version)
        return deepcopy(hit["_source"]) if hit else None

    def register_draft(self, contract, *, submitted_by):
        normalized = validate_relationship_contract(contract)
        actor = _required_actor(submitted_by, "submitted_by")
        self._registry.ensure_index()
        self._verify_endpoints(normalized)
        relation_id = normalized["relationship_id"]
        version = normalized["contract_version"]
        digest = relationship_contract_digest(normalized)
        record = {
            "record_type": "relationship_contract_version",
            "dataset_id": relation_id,
            "contract_version": version,
            "contract_digest": digest,
            "status": "draft",
            "submitted_by": actor,
            "submitted_at": datetime.now(timezone.utc).isoformat(),
            "approved_by": None,
            "approved_at": None,
            "activated_by": None,
            "activated_at": None,
            "contract": normalized,
        }
        document_id = _contract_id(relation_id, version)
        try:
            self.client.index(index=self.index, id=document_id, document=record, op_type="create")
            return {**deepcopy(record), "idempotent": False}
        except Exception as exc:
            if _status_code(exc) != 409 and _error_name(exc) != "version_conflict_engine_exception":
                raise
        existing = self._read_contract(relation_id, version)
        if existing and existing["_source"].get("contract_digest") == digest:
            self._verify_endpoints(normalized)
            return {**deepcopy(existing["_source"]), "idempotent": True}
        raise DynamicDatasetRegistryConflict(
            "That relationship contract version already exists with different content."
        )

    def approve(self, relationship_id, version, *, expected_digest, approved_by):
        actor = _required_actor(approved_by, "approved_by")
        self._registry.ensure_index()
        hit = self._read_contract(relationship_id, version)
        if not hit:
            raise DynamicDatasetRegistryConflict("Relationship draft does not exist.")
        current = hit["_source"]
        if current.get("contract_digest") != expected_digest:
            raise DynamicDatasetRegistryConflict("Approval digest does not match the stored relationship.")
        self._verify_endpoints(current["contract"])
        if current.get("status") == "approved":
            if current.get("approved_by") == actor:
                return {**deepcopy(current), "idempotent": True}
            raise DynamicDatasetRegistryConflict("Relationship version was already approved by another actor.")
        if current.get("status") != "draft":
            raise DynamicDatasetRegistryConflict("Only a draft relationship can be approved.")
        updated = {
            **current,
            "status": "approved",
            "approved_by": actor,
            "approved_at": datetime.now(timezone.utc).isoformat(),
        }
        self._registry._cas_write(_contract_id(relationship_id, version), updated, hit)
        return {**deepcopy(updated), "idempotent": False}

    def activate(self, relationship_id, version, *, expected_digest, activated_by, expected_active_version):
        actor = _required_actor(activated_by, "activated_by")
        self._registry.ensure_index()
        hit = self._read_contract(relationship_id, version)
        if not hit:
            raise DynamicDatasetRegistryConflict("Relationship version does not exist.")
        record = hit["_source"]
        if record.get("status") != "approved" or record.get("contract_digest") != expected_digest:
            raise DynamicDatasetRegistryConflict("Only the exact approved relationship can be activated.")
        self._verify_endpoints(record["contract"])
        pointer_id = _active_id(relationship_id)
        pointer_hit = self._registry._read(pointer_id)
        previous = pointer_hit["_source"].get("active_version") if pointer_hit else None
        if pointer_hit and previous == version and pointer_hit["_source"].get("active_digest") == expected_digest:
            return {**deepcopy(pointer_hit["_source"]), "idempotent": True}
        if previous != expected_active_version:
            raise DynamicDatasetRegistryConflict(
                f"Active relationship changed; expected {expected_active_version!r}, found {previous!r}."
            )
        pointer = {
            "record_type": "relationship_active_pointer",
            "dataset_id": relationship_id,
            "active_version": version,
            "active_digest": expected_digest,
            "previous_active_version": previous,
            "activated_by": actor,
            "activated_at": datetime.now(timezone.utc).isoformat(),
        }
        if pointer_hit:
            self._registry._cas_write(pointer_id, pointer, pointer_hit)
        else:
            try:
                self.client.index(index=self.index, id=pointer_id, document=pointer, op_type="create")
            except Exception as exc:
                if _status_code(exc) == 409 or _error_name(exc) == "version_conflict_engine_exception":
                    raise DynamicDatasetRegistryConflict("Active relationship was concurrently created.") from exc
                raise
        return {**deepcopy(pointer), "idempotent": False}

    def get_active(self, relationship_id):
        if not self._registry._require_index():
            return None
        pointer_hit = self._registry._read(_active_id(relationship_id))
        if not pointer_hit:
            return None
        pointer = pointer_hit["_source"]
        version = pointer.get("active_version")
        contract_hit = self._read_contract(relationship_id, version)
        if not contract_hit:
            raise DynamicDatasetRegistryError("Active relationship points to a missing contract version.")
        record = contract_hit["_source"]
        if (record.get("status") != "approved"
                or record.get("contract_digest") != pointer.get("active_digest")):
            raise DynamicDatasetRegistryError("Active relationship does not resolve to its approved digest.")
        contract = record["contract"]
        self._verify_endpoints(contract)
        return {
            "relationship_id": relationship_id,
            "contract_version": version,
            "contract_digest": pointer["active_digest"],
            "activated_by": pointer.get("activated_by"),
            "activated_at": pointer.get("activated_at"),
            "contract": deepcopy(contract),
        }

    def verify_active(self, relationship_id, *, expected_version, expected_digest):
        active = self.get_active(relationship_id)
        if (active is None or active["contract_version"] != expected_version
                or active["contract_digest"] != expected_digest):
            raise DynamicDatasetRegistryConflict(
                "Active relationship changed after the analytical plan was prepared."
            )
        return active
