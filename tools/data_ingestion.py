"""Validated ingestion boundary for provenance-backed real datasets.

Existing synthetic indexes are never write targets. Source adapters normalize
their source data into Registry contracts before records reach this module.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from tools.data_governance import MANIFEST_REQUIRED_FIELDS, validate_collection_manifest
from tools.data_normalization import normalize_real_record
from tools.dataset_registry import get_dataset_index, get_dataset_profile


def prepare_real_records(dataset_id, records, manifest):
    """Validate and normalize the whole batch before returning documents."""
    profile = get_dataset_profile(dataset_id)
    if not isinstance(manifest, Mapping):
        raise ValueError("Collection manifest must be a JSON object.")
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)) or not records:
        raise ValueError("At least one record is required for ingestion.")

    issues = validate_collection_manifest(manifest, records)
    id_fields = profile.get("document_id_fields") or (
        [profile["primary_key"]] if profile.get("primary_key") else []
    )
    seen_ids = set()
    prepared = []

    for position, record in enumerate(records):
        if not isinstance(record, Mapping):
            issues.append({
                "code": "INVALID_RECORD",
                "record_id": str(position),
                "message": "Each record must be a JSON object.",
            })
            continue

        identity_values = [record.get(field) for field in id_fields]
        record_id = (
            "::".join(
                str(value).strip()
                for value in identity_values
                if value is not None and str(value).strip()
            )
            or str(position)
        )

        normalized, record_issues = normalize_real_record(
            dataset_id, record, record_id=record_id
        )
        issues.extend(record_issues)

        if id_fields:
            key_values = [normalized.get(field) for field in id_fields]
            if any(
                not isinstance(value, (str, int))
                or isinstance(value, bool)
                or not str(value).strip()
                for value in key_values
            ):
                issues.append({
                    "code": "MISSING_PRIMARY_KEY",
                    "field": ",".join(id_fields),
                    "record_id": record_id,
                    "message": f"Document identity fields {id_fields} are required.",
                })
            else:
                normalized_id = "::".join(
                    str(value).strip() for value in key_values
                )
                if normalized_id in seen_ids:
                    issues.append({
                        "code": "DUPLICATE_PRIMARY_KEY",
                        "field": ",".join(id_fields),
                        "record_id": normalized_id,
                        "message": "Duplicate document identity in the collection batch.",
                    })
                seen_ids.add(normalized_id)

        prepared.append(normalized)

    if issues:
        error = ValueError(
            f"Real-data batch rejected with {len(issues)} validation issue(s)."
        )
        error.issues = issues
        raise error
    return prepared


def ingest_real_records(
    client, dataset_id, records, manifest, *, batch_size=500
):
    """Publish a validated real-data batch through the atomic Registry alias."""
    # Lazy import avoids a module cycle: the publisher reuses this module's
    # manifest validation contract.
    from tools.atomic_data_publisher import ingest_real_records_atomically

    if batch_size == 500:
        # Preserve compatibility with existing publisher wrappers and mocks.
        return ingest_real_records_atomically(
            client, dataset_id, records, manifest
        )
    return ingest_real_records_atomically(
        client, dataset_id, records, manifest, batch_size=batch_size
    )


def ingest_source(
    client,
    dataset_id,
    format_name,
    source,
    manifest,
    *,
    batch_size=500,
    adapter_registry=None,
    mapping_spec=None,
):
    """Read, optionally project, and stream a declared source into ingestion.

    When supplied, mapping_spec must be an explicitly reviewed
    SourceMappingSpec for dataset_id. The mapper is a lazy field-name
    projection; canonical normalization and atomic publication remain in the
    existing ingestion path. Without a mapping spec, records must already use
    reviewed canonical field names.
    """
    from tools.adapters.base import SourceSpec

    if not isinstance(source, SourceSpec):
        raise TypeError("source must be a SourceSpec instance.")

    if mapping_spec is not None:
        from tools.source_mapping import SourceMappingSpec, iter_mapped_records

        if not isinstance(mapping_spec, SourceMappingSpec):
            raise TypeError(
                "mapping_spec must be a SourceMappingSpec instance when supplied."
            )
        if mapping_spec.dataset_id != dataset_id:
            raise ValueError(
                "mapping_spec dataset_id does not match the ingestion dataset."
            )
        if (
            not isinstance(manifest, Mapping)
            or manifest.get("source_name") != mapping_spec.source_name
        ):
            raise ValueError(
                "manifest source_name must match mapping_spec source_name."
            )

    if adapter_registry is None:
        from tools.adapters.registry import create_default_adapter_registry

        adapter_registry = create_default_adapter_registry()

    records = adapter_registry.iter_records(format_name, source)
    if mapping_spec is not None:
        records = iter_mapped_records(records, mapping_spec)

    return ingest_real_records(
        client,
        dataset_id,
        records,
        manifest,
        batch_size=batch_size,
    )
