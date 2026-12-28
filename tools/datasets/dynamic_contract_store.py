"""Elasticsearch persistence for reviewed dynamic dataset contracts.

This is an internal persistence adapter. Runtime callers use the public
Dataset Registry functions in ``tools.dataset_registry``.
"""

from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json

from tools.dynamic_dataset_contract import validate_dataset_contract


REGISTRY_INDEX = "nexusops_dynamic_dataset_registry_v1"
REGISTRY_MAPPING = {
    "dynamic": "strict",
    "properties": {
        "record_type": {"type": "keyword"},
        "dataset_id": {"type": "keyword"},
        "contract_version": {"type": "keyword"},
        "contract_digest": {"type": "keyword"},
        "status": {"type": "keyword"},
        "submitted_by": {"type": "keyword"},
        "submitted_at": {"type": "date"},
        "approved_by": {"type": "keyword"},
        "approved_at": {"type": "date"},
        "activated_by": {"type": "keyword"},
        "activated_at": {"type": "date"},
        "active_version": {"type": "keyword"},
        "active_digest": {"type": "keyword"},
        "previous_active_version": {"type": "keyword"},
        "contract": {"type": "object", "enabled": False},
    },
}
_DATE_FIELDS = frozenset({"observed_at", "published_at", "valid_from", "valid_until"})


def dynamic_contract_mapping(contract: dict) -> dict:
    """Build the exact strict mapping expected for an already-prepared target."""
    validated = validate_dataset_contract(contract)
    properties = {
        name: {"type": spec["type"]}
        for name, spec in validated["fields"].items()
    }
    for name in (
        validated["provenance"]["required_fields"]
        + validated["provenance"]["optional_fields"]
    ):
        if name in properties or name == "data_classification":
            raise ValueError(f"Reserved or duplicate field in contract: {name}")
        properties[name] = {"type": "date" if name in _DATE_FIELDS else "keyword"}
    if "data_classification" in properties:
        raise ValueError("data_classification is a reserved registry-managed field")
    properties["data_classification"] = {"type": "keyword"}
    return {"dynamic": "strict", "properties": properties}


class DynamicDatasetRegistryError(RuntimeError):
    """Base error for persistent dynamic-registry operations."""


class DynamicDatasetRegistryConflict(DynamicDatasetRegistryError):
    """Raised when a version, approval, or active pointer conflicts."""


def _body(response):
    return response.body if hasattr(response, "body") else response


def _status_code(error):
    meta = getattr(error, "meta", None)
    return getattr(meta, "status", None) or getattr(error, "status_code", None)


def _error_name(error):
    direct = getattr(error, "error", None)
    if isinstance(direct, str):
        return direct
    body = getattr(error, "body", None)
    if isinstance(body, dict):
        detail = body.get("error")
        if isinstance(detail, dict):
            return detail.get("type")
    return None


def _doc_id(dataset_id: str, version: str) -> str:
    return f"contract__{dataset_id}__{version}"


def _active_doc_id(dataset_id: str) -> str:
    return f"active__{dataset_id}"


def _canonical_digest(contract: dict) -> str:
    encoded = json.dumps(
        contract, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _required_actor(actor, field_name: str) -> str:
    if not isinstance(actor, str) or not actor.strip() or len(actor.strip()) > 256:
        raise ValueError(f"{field_name} must be a non-empty actor identifier.")
    return actor.strip()


class DynamicDatasetContractStore:
    """Persist immutable contract versions and CAS-protected approval state."""

    def __init__(self, client, *, index: str = REGISTRY_INDEX):
        self.client = client
        self.index = index

    def ensure_index(self):
        """Create the strict metadata index once and reject schema drift."""
        try:
            self.client.indices.create(
                index=self.index,
                mappings=deepcopy(REGISTRY_MAPPING),
            )
        except Exception as exc:
            if _error_name(exc) != "resource_already_exists_exception":
                raise
        response = _body(self.client.indices.get_mapping(index=self.index))
        self._verify_mapping(response)

    def _verify_mapping(self, response):
        definition = response.get(self.index)
        mappings = definition.get("mappings") if isinstance(definition, dict) else None
        if mappings != REGISTRY_MAPPING:
            raise DynamicDatasetRegistryError(
                f"Registry index '{self.index}' does not match the required strict mapping."
            )

    def _require_index(self) -> bool:
        """Read-only mapping check; return False when the registry is absent."""
        try:
            response = _body(self.client.indices.get_mapping(index=self.index))
        except Exception as exc:
            if (_status_code(exc) == 404 or _error_name(exc) in {
                    "index_not_found_exception", "resource_not_found_exception",
            }):
                return False
            raise
        self._verify_mapping(response)
        return True

    def _read(self, document_id: str):
        try:
            hit = _body(
                self.client.get(
                    index=self.index, id=document_id
                )
            )
        except Exception as exc:
            if _status_code(exc) == 404 or getattr(exc, "error", None) in {
                "not_found", "document_missing_exception",
            }:
                return None
            raise
        if not isinstance(hit, dict) or not isinstance(hit.get("_source"), dict):
            raise DynamicDatasetRegistryError("Registry read returned an invalid document.")
        return hit

    def _get_contract_record(self, dataset_id: str, version: str):
        hit = self._read(_doc_id(dataset_id, version))
        if hit:
            self._verify_contract_record(hit["_source"], dataset_id, version)
        return hit

    @staticmethod
    def _verify_contract_record(record: dict, dataset_id: str, version: str):
        try:
            stored_contract = record.get("contract")
            if not isinstance(stored_contract, dict):
                raise ValueError("Missing or invalid stored contract.")
            contract = validate_dataset_contract(stored_contract)
        except (TypeError, ValueError) as exc:
            raise DynamicDatasetRegistryError("Stored contract failed validation.") from exc
        if (contract["dataset_id"] != dataset_id
                or contract["contract_version"] != version
                or record.get("dataset_id") != dataset_id
                or record.get("contract_version") != version
                or record.get("contract_digest") != _canonical_digest(contract)):
            raise DynamicDatasetRegistryError("Stored contract content does not match its registry digest.")
        return contract

    def get_contract_state(self, dataset_id: str, version: str):
        if not self._require_index():
            return None
        hit = self._get_contract_record(dataset_id, version)
        return deepcopy(hit["_source"]) if hit else None

    def register_draft(self, contract: dict, *, submitted_by: str) -> dict:
        normalized = validate_dataset_contract(contract)
        actor = _required_actor(submitted_by, "submitted_by")
        dataset_id = normalized["dataset_id"]
        version = normalized["contract_version"]
        digest = _canonical_digest(normalized)
        document_id = _doc_id(dataset_id, version)
        self.ensure_index()
        record = {
            "record_type": "contract_version",
            "dataset_id": dataset_id,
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
        try:
            self.client.index(
                index=self.index, id=document_id, document=record, op_type="create"
            )
            return {**deepcopy(record), "idempotent": False}
        except Exception as exc:
            if _status_code(exc) != 409 and _error_name(exc) != "version_conflict_engine_exception":
                raise
        existing = self._get_contract_record(dataset_id, version)
        if existing and existing["_source"].get("contract_digest") == digest:
            self._verify_contract_record(existing["_source"], dataset_id, version)
            return {**deepcopy(existing["_source"]), "idempotent": True}
        raise DynamicDatasetRegistryConflict(
            "That dataset contract version already exists with different content."
        )

    def approve(self, dataset_id: str, version: str, *, expected_digest: str, approved_by: str) -> dict:
        actor = _required_actor(approved_by, "approved_by")
        self.ensure_index()
        hit = self._get_contract_record(dataset_id, version)
        if not hit:
            raise DynamicDatasetRegistryConflict("Contract draft does not exist.")
        current = hit["_source"]
        if current.get("contract_digest") != expected_digest:
            raise DynamicDatasetRegistryConflict("Approval digest does not match the stored contract.")
        if current.get("status") == "approved":
            if current.get("approved_by") == actor:
                return {**deepcopy(current), "idempotent": True}
            raise DynamicDatasetRegistryConflict("Contract version was already approved by another actor.")
        if current.get("status") != "draft":
            raise DynamicDatasetRegistryConflict("Only a draft contract can be approved.")
        updated = {
            **current,
            "status": "approved",
            "approved_by": actor,
            "approved_at": datetime.now(timezone.utc).isoformat(),
        }
        self._cas_write(_doc_id(dataset_id, version), updated, hit)
        return {**deepcopy(updated), "idempotent": False}

    def activate(
        self,
        dataset_id: str,
        version: str,
        *,
        expected_digest: str,
        activated_by: str,
        expected_active_version: str | None,
    ) -> dict:
        actor = _required_actor(activated_by, "activated_by")
        self.ensure_index()
        contract_hit = self._get_contract_record(dataset_id, version)
        if not contract_hit:
            raise DynamicDatasetRegistryConflict("Contract version does not exist.")
        contract_record = contract_hit["_source"]
        if (contract_record.get("status") != "approved"
                or contract_record.get("contract_digest") != expected_digest):
            raise DynamicDatasetRegistryConflict("Only the exact approved contract can be activated.")
        contract_body = self._verify_contract_record(contract_record, dataset_id, version)
        self._verify_prepared_target(contract_body)

        pointer_id = _active_doc_id(dataset_id)
        pointer_hit = self._read(pointer_id)
        previous = pointer_hit["_source"].get("active_version") if pointer_hit else None
        if pointer_hit and previous == version and pointer_hit["_source"].get("active_digest") == expected_digest:
            return {**deepcopy(pointer_hit["_source"]), "idempotent": True}
        if previous != expected_active_version:
            raise DynamicDatasetRegistryConflict(
                f"Active version changed; expected {expected_active_version!r}, found {previous!r}."
            )

        pointer = {
            "record_type": "active_pointer",
            "dataset_id": dataset_id,
            "active_version": version,
            "active_digest": expected_digest,
            "previous_active_version": previous,
            "activated_by": actor,
            "activated_at": datetime.now(timezone.utc).isoformat(),
        }
        if pointer_hit:
            self._cas_write(pointer_id, pointer, pointer_hit)
        else:
            try:
                self.client.index(
                    index=self.index, id=pointer_id, document=pointer, op_type="create"
                )
            except Exception as exc:
                if _status_code(exc) == 409 or _error_name(exc) == "version_conflict_engine_exception":
                    raise DynamicDatasetRegistryConflict("Active pointer was concurrently created.") from exc
                raise
        return {**deepcopy(pointer), "idempotent": False}

    def _verify_prepared_target(self, contract: dict):
        """Require an existing one-to-one alias and exact strict mapping.

        Dataset creation and row ingestion belong to the separate intake path.
        This step only verifies that a prepared target is safe to activate.
        """
        alias = contract["storage"]["alias"]
        physical_index = contract["storage"]["physical_index"]
        try:
            alias_targets = _body(self.client.indices.get_alias(name=alias))
        except Exception as exc:
            if _status_code(exc) == 404 or _error_name(exc) in {
                "alias_missing_exception", "index_not_found_exception",
            }:
                raise DynamicDatasetRegistryConflict("Prepared logical alias does not exist.") from exc
            raise
        if not isinstance(alias_targets, dict) or set(alias_targets) != {physical_index}:
            raise DynamicDatasetRegistryConflict(
                "Prepared alias must resolve to exactly its contracted physical index."
            )
        try:
            mappings = _body(self.client.indices.get_mapping(index=alias))
        except Exception as exc:
            if _status_code(exc) == 404:
                raise DynamicDatasetRegistryConflict("Prepared alias mapping is unavailable.") from exc
            raise
        definition = mappings.get(physical_index) if isinstance(mappings, dict) else None
        mapping = definition.get("mappings") if isinstance(definition, dict) else None
        if mapping != dynamic_contract_mapping(contract):
            raise DynamicDatasetRegistryConflict(
                "Prepared physical mapping does not match the approved dataset contract."
            )

    def get_active(self, dataset_id: str):
        if not self._require_index():
            return None
        pointer_hit = self._read(_active_doc_id(dataset_id))
        if not pointer_hit:
            return None
        pointer = pointer_hit["_source"]
        version = pointer.get("active_version")
        contract_hit = self._get_contract_record(dataset_id, version)
        if not contract_hit:
            raise DynamicDatasetRegistryError("Active pointer references a missing contract version.")
        contract = contract_hit["_source"]
        contract_body = self._verify_contract_record(contract, dataset_id, version)
        if (contract.get("status") != "approved"
                or contract.get("contract_digest") != pointer.get("active_digest")):
            raise DynamicDatasetRegistryError("Active pointer does not resolve to its approved contract digest.")
        return {
            "dataset_id": dataset_id,
            "contract_version": version,
            "contract_digest": pointer["active_digest"],
            "activated_by": pointer.get("activated_by"),
            "activated_at": pointer.get("activated_at"),
            "contract": deepcopy(contract_body),
        }

    def list_active(self) -> list[dict]:
        """List only active contract pointers for planner catalog construction."""
        if not self._require_index():
            return []
        response = _body(self.client.search(
            index=self.index,
            size=501,
            track_total_hits=501,
            query={"term": {"record_type": "active_pointer"}},
            sort=[{"dataset_id": "asc"}],
            _source=["dataset_id"],
        ))
        hits_block = response.get("hits", {}) if isinstance(response, dict) else {}
        total = hits_block.get("total", 0)
        total = total.get("value", 0) if isinstance(total, dict) else total
        hits = hits_block.get("hits", [])
        if not isinstance(total, int) or total > 500 or len(hits) != total:
            raise DynamicDatasetRegistryError("Dynamic dataset catalog exceeded its complete-read limit.")
        dataset_ids = []
        for hit in hits:
            dataset_id = (hit.get("_source") or {}).get("dataset_id")
            if not isinstance(dataset_id, str) or not dataset_id:
                raise DynamicDatasetRegistryError("Active pointer lacks a dataset identifier.")
            dataset_ids.append(dataset_id)
        return [active for dataset_id in dataset_ids
                if (active := self.get_active(dataset_id)) is not None]

    def verify_active_target(self, dataset_id: str, *, expected_version: str, expected_digest: str):
        active = self.get_active(dataset_id)
        if (active is None or active["contract_version"] != expected_version
                or active["contract_digest"] != expected_digest):
            raise DynamicDatasetRegistryConflict("Active contract changed after the read plan was prepared.")
        self._verify_prepared_target(active["contract"])
        return active

    def _cas_write(self, document_id: str, document: dict, hit: dict):
        seq_no = hit.get("_seq_no")
        primary_term = hit.get("_primary_term")
        if not isinstance(seq_no, int) or not isinstance(primary_term, int):
            raise DynamicDatasetRegistryError(
                "Registry update requires Elasticsearch sequence and primary-term metadata."
            )
        try:
            self.client.index(
                index=self.index,
                id=document_id,
                document=document,
                if_seq_no=seq_no,
                if_primary_term=primary_term,
            )
        except Exception as exc:
            if _status_code(exc) == 409 or _error_name(exc) == "version_conflict_engine_exception":
                raise DynamicDatasetRegistryConflict("Registry record changed concurrently; reload and retry.") from exc
            raise

