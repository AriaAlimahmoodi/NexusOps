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


class IngestionValidationError(ValueError):
    issues: list[dict[str, Any]]
    issue_count: int
    issue_counts_by_code: dict[str, int]
    issues_truncated: bool


def prepare_real_records(dataset_id, records, manifest):
    """Validate and normalize the whole batch before returning documents."""
    if not isinstance(manifest, Mapping):
        raise ValueError("Collection manifest must be a JSON object.")
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)) or not records:
        raise ValueError("At least one record is required for ingestion.")

    from tools.ingestion_preflight import audit_canonical_record_stream

    prepared = []
    report = audit_canonical_record_stream(
        dataset_id, records, manifest, _collect_normalized=prepared.append,
    )
    if report["decision"] != "preflight_passed":
        error = IngestionValidationError(
            f"Real-data batch rejected with {report['issue_count']} validation issue(s)."
        )
        error.issues = report["issue_samples"]
        error.issue_count = report["issue_count"]
        error.issue_counts_by_code = report["issue_counts_by_code"]
        error.issues_truncated = report["issue_samples_truncated"]
        raise error
    return prepared


def ingest_real_records(
    client, dataset_id, records, manifest, *, batch_size=500, on_candidate_ready=None,
    approved_contract=None,
):
    """Publish a validated real-data batch through the atomic Registry alias."""
    # Lazy import avoids a module cycle: the publisher reuses this module's
    # manifest validation contract.
    from tools.atomic_data_publisher import ingest_real_records_atomically

    options = {}
    if batch_size != 500:
        options["batch_size"] = batch_size
    if on_candidate_ready is not None:
        options["on_candidate_ready"] = on_candidate_ready
    if approved_contract is not None:
        options["approved_contract"] = approved_contract
    return ingest_real_records_atomically(client, dataset_id, records, manifest, **options)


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
