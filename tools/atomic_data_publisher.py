"""Atomic publication of canonical real datasets through Elasticsearch aliases.

Bulk requests are not transactions. This publisher writes a complete candidate
snapshot to a private versioned index, validates it, and then atomically changes
the stable Registry name from the old physical index to the new one.
"""
from __future__ import annotations

import threading
import uuid
import sqlite3
import json
from collections.abc import Iterable, Mapping
from typing import Any

from elasticsearch.helpers import bulk

from tools.data_governance import validate_collection_manifest
from tools.data_normalization import normalize_real_record
from tools.dataset_registry import canonical_mapping as _canonical_mapping
from tools.dataset_registry import get_dataset_index, get_dataset_profile


class PublicationValidationError(ValueError):
    issues: list[dict[str, Any]]


class BulkPublicationError(RuntimeError):
    indexed_count: int
    errors: Any


_PUBLISH_LOCK = threading.RLock()

def approved_publication_contract(client, dataset_id, version, digest):
    from tools.dataset_registry import DATASET_PROFILES, get_dynamic_dataset_contract_state

    if dataset_id in DATASET_PROFILES or not dataset_id.startswith("nexusops_di7_"):
        raise ValueError("Versioned publication requires a dedicated DI.7 dataset ID.")
    state = get_dynamic_dataset_contract_state(dataset_id, version, client=client)
    if not state or state["status"] != "approved" or state["contract_digest"] != digest:
        raise ValueError("Publication requires an approved contract matching the supplied digest.")
    contract = state["contract"]
    physical_index = f"{dataset_id}__v_{version.replace('.', '_')}"
    if (contract["classification"] not in {"real", "synthetic"}
            or contract["storage"] != {"alias": dataset_id, "physical_index": physical_index}):
        raise ValueError("The approved contract does not match its dedicated versioned publication destination.")
    return contract


def _body(response: Any) -> Any:
    return getattr(response, "body", response)


def _manifest_issues(manifest: Any) -> list[dict[str, str]]:
    if not isinstance(manifest, Mapping):
        return [{
            "code": "INVALID_MANIFEST",
            "message": "Collection manifest must be a JSON object.",
        }]
    # Validate required metadata without materializing the incoming iterable.
    return validate_collection_manifest(manifest, [])


def _merge_canonical_mapping(
    existing_mapping: dict[str, Any],
    dataset_id: str,
) -> dict[str, Any]:
    """Add newly required canonical fields without changing existing mappings."""
    mapping = {
        **existing_mapping,
        "properties": dict(existing_mapping.get("properties", {})),
    }
    expected_properties = _canonical_mapping(dataset_id)["properties"]

    for field, expected in expected_properties.items():
        existing = mapping["properties"].get(field)
        if existing is None:
            mapping["properties"][field] = expected
            continue
        if existing.get("type") != expected["type"]:
            raise RuntimeError(
                f"Existing real-index mapping for '{field}' is "
                f"'{existing.get('type')}', but the canonical contract requires "
                f"'{expected['type']}'. A reviewed migration is required."
            )

    return mapping


def _current_alias_target(client: Any, alias: str) -> str | None:
    if not client.indices.exists_alias(name=alias):
        if client.indices.exists(index=alias):
            raise RuntimeError(
                f"'{alias}' is a concrete index, not an alias. "
                "A reviewed one-time migration is required before atomic publication."
            )
        return None

    aliases = _body(client.indices.get_alias(name=alias))
    if len(aliases) != 1:
        raise RuntimeError(
            f"Alias '{alias}' must point to exactly one physical index; "
            f"found {len(aliases)}."
        )
    index_name, metadata = next(iter(aliases.items()))
    alias_config = (metadata.get("aliases") or {}).get(alias) or {}
    if alias_config:
        raise RuntimeError(
            f"Alias '{alias}' has filters or routing options. "
            "Atomic publisher will not silently discard alias behavior."
        )
    return index_name


def _flush_actions(client: Any, actions: list[dict[str, Any]]) -> int:
    if not actions:
        return 0
    indexed, errors = bulk(
        client,
        actions,
        raise_on_error=False,
        stats_only=False,
        refresh=False,
    )
    if not isinstance(errors, list):
        raise RuntimeError("Staging bulk returned invalid error details.")
    if errors:
        error = BulkPublicationError(
            f"Staging bulk failed: {len(errors)} Elasticsearch error(s); "
            f"{indexed} operation(s) succeeded in the unpublished staging index."
        )
        error.indexed_count = indexed
        error.errors = errors
        raise error
    if indexed != len(actions):
        raise RuntimeError(
            f"Staging bulk count mismatch: expected {len(actions)}, got {indexed}."
        )
    return indexed


def ingest_real_records_atomically(
    client: Any,
    dataset_id: str,
    records: Iterable[Mapping[str, Any]],
    manifest: Mapping[str, Any],
    *,
    batch_size: int = 500,
    on_candidate_ready=None,
    approved_contract: tuple[str, str] | None = None,
) -> dict[str, Any]:
    """Validate, stage, and atomically publish a real-data snapshot.

    Existing real data is copied into the candidate snapshot before new records
    are applied. The stable Registry index name is an alias after first publish.
    Old physical versions are retained for rollback and are never auto-deleted.

    Run one publisher process per dataset at a time. The in-process lock prevents
    overlapping publications from this process; external multi-process writers
    must coordinate at the deployment layer.
    """
    if not isinstance(batch_size, int) or isinstance(batch_size, bool) or batch_size < 1:
        raise ValueError("batch_size must be a positive integer.")
    if on_candidate_ready is not None and not callable(on_candidate_ready):
        raise TypeError("on_candidate_ready must be callable.")

    from tools.retained_sources import RETAINED_SOURCE_DATASETS, validate_record

    if dataset_id in RETAINED_SOURCE_DATASETS:
        def validated_stream(source):
            try:
                for record in source:
                    if isinstance(record, Mapping):
                        validate_record(record)
                    yield record
            finally:
                close = getattr(source, "close", None)
                if callable(close):
                    close()
        records = validated_stream(records)

    manifest_issues = _manifest_issues(manifest)
    if manifest_issues:
        error = PublicationValidationError(
            f"Collection manifest rejected with {len(manifest_issues)} issue(s)."
        )
        error.issues = manifest_issues
        raise error

    contract = None
    if approved_contract is None:
        profile = get_dataset_profile(dataset_id)
        target_alias = get_dataset_index(dataset_id, "real")
        id_fields = profile.get("document_id_fields") or (
            [profile["primary_key"]] if profile.get("primary_key") else []
        )
    else:
        from tools.datasets.dynamic_contract_store import dynamic_contract_mapping

        version, digest = approved_contract
        contract = approved_publication_contract(client, dataset_id, version, digest)
        target_alias = dataset_id
        physical_index = contract["storage"]["physical_index"]
        id_fields = contract["identity_fields"]
        prepared_mapping = dynamic_contract_mapping(contract)
    if not id_fields:
        raise ValueError(f"Dataset '{dataset_id}' has no registered document identity.")

    with _PUBLISH_LOCK:
        previous_index = _current_alias_target(client, target_alias)
        if contract is not None and previous_index is not None:
            raise ValueError("Versioned publication currently supports first publication only.")
        staging_index = physical_index if contract is not None else f"{target_alias}__v_{uuid.uuid4().hex[:16]}"
        published = False
        created = False
        keys_db = sqlite3.connect("")
        keys_db.execute("CREATE TABLE seen_ids (identity TEXT PRIMARY KEY)")
        keys_db.execute("CREATE TABLE expected_docs (identity TEXT PRIMARY KEY, source_json TEXT NOT NULL)")

        try:
            if previous_index:
                old_mapping_response = _body(
                    client.indices.get_mapping(index=previous_index)
                )
                old_mapping = old_mapping_response[previous_index]["mappings"]
                compatible_mapping = _merge_canonical_mapping(
                    old_mapping, dataset_id
                )
                client.indices.create(
                    index=staging_index, mappings=compatible_mapping
                )
                created = True

                copied = _body(client.reindex(
                    source={"index": previous_index},
                    dest={"index": staging_index},
                    wait_for_completion=True,
                    refresh=True,
                ))
                if copied.get("failures"):
                    raise RuntimeError(
                        f"Could not copy the current real dataset into staging: "
                        f"{len(copied['failures'])} reindex failure(s)."
                    )
                base_count = int(copied.get("created", 0)) + int(copied.get("updated", 0))
            else:
                client.indices.create(
                    index=staging_index,
                    mappings=prepared_mapping if contract is not None else _canonical_mapping(dataset_id),
                )
                created = True
                base_count = 0

            actions: list[dict[str, Any]] = []
            processed = 0
            indexed = 0
            batch_id = manifest["collection_batch"]

            for position, source_record in enumerate(records):
                if not isinstance(source_record, Mapping):
                    raise ValueError(
                        f"Record at position {position} is not a JSON object."
                    )
                if source_record.get("collection_batch") != batch_id:
                    error = PublicationValidationError(
                        f"Record at position {position} has a collection_batch "
                        "different from the manifest."
                    )
                    error.issues = [{
                        "code": "COLLECTION_BATCH_MISMATCH",
                        "field": "collection_batch",
                        "record_id": str(position),
                        "message": str(error),
                    }]
                    raise error

                source_identity = [
                    source_record.get(field) for field in id_fields
                ]
                record_id = "::".join(
                    str(value).strip()
                    for value in source_identity
                    if value is not None and str(value).strip()
                ) or str(position)

                if contract is None:
                    normalized, issues = normalize_real_record(
                        dataset_id, source_record, record_id=record_id
                    )
                else:
                    required_fields = set(contract["provenance"]["required_fields"])
                    required_fields.update(
                        name for name, spec in contract["fields"].items() if spec.get("required")
                    )
                    if (source_record.keys() - prepared_mapping["properties"].keys()
                            or any(source_record.get(name) is None for name in required_fields)
                            or source_record.get("data_classification", contract["classification"]) != contract["classification"]):
                        raise ValueError(f"Record at position {position} violates the approved contract.")
                    normalized = {**source_record, "data_classification": contract["classification"]}
                    issues = []
                if issues:
                    error = PublicationValidationError(
                        f"Record '{record_id}' violates the canonical dataset contract."
                    )
                    error.issues = issues
                    raise error

                identity_values = [normalized.get(field) for field in id_fields]
                if any(
                    not isinstance(value, (str, int))
                    or isinstance(value, bool)
                    or not str(value).strip()
                    for value in identity_values
                ):
                    error = PublicationValidationError(
                        f"Record '{record_id}' is missing registered identity fields."
                    )
                    error.issues = [{
                        "code": "MISSING_PRIMARY_KEY",
                        "field": ",".join(id_fields),
                        "record_id": record_id,
                        "message": str(error),
                    }]
                    raise error

                document_id = "::".join(
                    str(value).strip() for value in identity_values
                )
                try:
                    keys_db.execute("INSERT INTO seen_ids(identity) VALUES (?)", (document_id,))
                except sqlite3.IntegrityError:
                    error = PublicationValidationError(
                        f"Duplicate document identity '{document_id}' in collection batch."
                    )
                    error.issues = [{
                        "code": "DUPLICATE_PRIMARY_KEY",
                        "field": ",".join(id_fields),
                        "record_id": document_id,
                        "message": str(error),
                    }]
                    raise error

                keys_db.execute(
                    "INSERT INTO expected_docs(identity, source_json) VALUES (?, ?)",
                    (document_id, json.dumps(normalized, ensure_ascii=False, sort_keys=True,
                                             separators=(",", ":"), allow_nan=False)),
                )

                actions.append({
                    "_op_type": "index",
                    "_index": staging_index,
                    "_id": document_id,
                    "_source": normalized,
                })
                processed += 1

                if len(actions) >= batch_size:
                    indexed += _flush_actions(client, actions)
                    actions = []

            indexed += _flush_actions(client, actions)
            if processed == 0:
                raise ValueError("At least one record is required for ingestion.")
            if indexed != processed:
                raise RuntimeError(
                    f"Indexed count mismatch: processed {processed}, indexed {indexed}."
                )

            client.indices.refresh(index=staging_index)
            staged_count_response = _body(client.count(index=staging_index))
            staged_count = int(staged_count_response.get("count", -1))
            if staged_count < base_count or staged_count > base_count + processed:
                raise RuntimeError(
                    "Staging index count is inconsistent with the previous snapshot "
                    f"and incoming batch (base={base_count}, incoming={processed}, "
                    f"staged={staged_count})."
                )

            # Verify every newly approved document from the unpublished candidate
            # before changing the stable alias. Expected data is disk-backed in SQLite.
            cursor = keys_db.execute(
                "SELECT identity, source_json FROM expected_docs ORDER BY identity"
            )
            while expected_batch := cursor.fetchmany(batch_size):
                ids = [row[0] for row in expected_batch]
                response = _body(client.mget(index=staging_index, ids=ids))
                docs = response.get("docs", [])
                expected_by_id = {row[0]: json.loads(row[1]) for row in expected_batch}
                if len(docs) != len(ids) or any(
                    not doc.get("found")
                    or doc.get("_index") != staging_index
                    or doc.get("_id") not in expected_by_id
                    or doc.get("_source") != expected_by_id.get(doc.get("_id"))
                    for doc in docs
                ):
                    raise RuntimeError(
                        "Staging readback verification failed; alias was not switched."
                    )

            # Re-check the publication base before the atomic alias switch.
            if _current_alias_target(client, target_alias) != previous_index:
                raise RuntimeError(
                    f"Alias '{target_alias}' changed during ingestion; "
                    "candidate snapshot was not published."
                )

            if on_candidate_ready is not None:
                on_candidate_ready({
                    "dataset_id": dataset_id, "alias": target_alias,
                    "previous_index": previous_index, "candidate_index": staging_index,
                    "expected_count": staged_count, "incoming_count": processed,
                })

            alias_actions = []
            if previous_index:
                alias_actions.append({
                    "remove": {"index": previous_index, "alias": target_alias}
                })
            alias_actions.append({
                "add": {"index": staging_index, "alias": target_alias}
            })
            result = _body(client.indices.update_aliases(actions=alias_actions))
            if result.get("acknowledged") is False:
                raise RuntimeError("Elasticsearch did not acknowledge the alias switch.")

            published = True
            return {
                "dataset_id": dataset_id,
                "classification": contract["classification"] if contract is not None else "real",
                "index": target_alias,
                "physical_index": staging_index,
                "previous_physical_index": previous_index,
                "collection_batch": batch_id,
                "processed_records": processed,
                "indexed_records": indexed,
                "total_records": staged_count,
                "publication": "atomic_alias_switch",
                "previous_version_retained": previous_index is not None,
            }
        finally:
            close = getattr(records, "close", None)
            if callable(close):
                close()
            keys_db.close()
            if not published and (created or contract is None):
                # The alias API may have completed even if its response was lost.
                # Confirm the live target before considering candidate cleanup.
                try:
                    active_index = _current_alias_target(client, target_alias)
                except Exception:
                    active_index = staging_index  # Unknown state: never risk deleting it.
                if active_index != staging_index:
                    try:
                        if client.indices.exists(index=staging_index):
                            client.indices.delete(index=staging_index)
                    except Exception:
                        # Preserve the original exception; an orphan staging index is
                        # safer than masking the cause or touching the published alias.
                        pass
