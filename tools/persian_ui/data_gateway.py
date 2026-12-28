"""Contract-aware dataset selection and review helpers for Persian UI intake.

This module intentionally does not publish. It is the preflight boundary used
by the UI before an explicit approval is handed to a registered publisher.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import json
import hashlib
from tempfile import TemporaryFile
from threading import RLock
from typing import Any
from zipfile import ZipFile, BadZipFile

from tools.adapters.base import MAX_SOURCE_BYTES
from tools.persian_ui.temporary_storage import reserve as reserve_temporary, release as release_temporary
from tools.data_normalization import normalize_real_record
from tools.dataset_registry import (
    canonical_mapping,
    get_dataset_index,
    get_dataset_profile,
    get_operational_alias,
    get_operational_contract,
)
from tools.datasets.student_outcomes import DATASET_ID as OUTCOMES, academic_v2_mapping

MAX_UPLOAD_BYTES = MAX_SOURCE_BYTES
SUPPORTED_DATASETS = {
    dataset_id: get_operational_alias(dataset_id)
    for dataset_id in (
        "national_curriculum_catalog", "national_curriculum_program_rules",
        "course_skill_evidence", "job_postings_synthetic_iran_ce", OUTCOMES,
    )
}
SUPPORTED_DATASETS["job_postings"] = get_dataset_index("job_postings", "real")

SEMANTIC_MAPPING_DATASETS = frozenset({
    "national_curriculum_catalog", "national_curriculum_program_rules",
    "course_skill_evidence", "job_postings",
})


def analyze_intake_semantics(discovery: Mapping[str, Any], dataset_id: str, *, source_name: str):
    """Run review-only semantics against DI.3 shape evidence and an existing contract."""
    if dataset_id not in SEMANTIC_MAPPING_DATASETS:
        raise ValueError("Semantic mapping is enabled only for supported registered contracts.")
    if not isinstance(discovery, Mapping):
        raise ValueError("Complete source schema evidence is required.")
    physical_schema = discovery.get("physical_schema")
    if not isinstance(physical_schema, Mapping) or physical_schema.get("complete") is not True:
        raise ValueError("Complete source schema evidence is required.")
    from tools.semantic_mapping_workflow import analyze_discovered_schema
    return analyze_discovered_schema(
        physical_schema, dataset_id, source_name=source_name, use_ollama=True,
    )


def merge_semantic_mapping(
    base_mapping: Mapping[str, str], selected_mapping: Mapping[str, str],
    report: Mapping[str, Any] | None, *, dataset_id: str,
) -> dict[str, str]:
    """Apply explicit reviewer choices only when present in the report and directly projectable."""
    if not isinstance(base_mapping, Mapping) or not isinstance(selected_mapping, Mapping):
        raise ValueError("Field mappings must be objects.")
    if len(selected_mapping) > 1024:
        raise ValueError("At most 1024 source fields can be mapped.")
    if selected_mapping and (
        not isinstance(report, Mapping)
        or report.get("semantic_mapping_schema_version") != 1
        or report.get("dataset_id") != dataset_id
    ):
        raise ValueError("Run semantic mapping for this draft and registered contract first.")
    allowed: dict[str, set[str]] = {}
    if isinstance(report, Mapping):
        for field in report.get("fields", []):
            if not isinstance(field, Mapping) or not isinstance(field.get("source_field"), str):
                continue
            targets = set()
            for candidate in field.get("candidates", []):
                if (isinstance(candidate, Mapping)
                        and candidate.get("dataset_id") == dataset_id
                        and candidate.get("direct_projection_eligible") is True
                        and isinstance(candidate.get("target_field"), str)):
                    targets.add(candidate["target_field"])
            allowed[field["source_field"]] = targets
    selected: dict[str, str] = {}
    for source, target in selected_mapping.items():
        if (not isinstance(source, str) or not source or len(source.encode("utf-8")) > 1024
                or not isinstance(target, str) or not target or len(target.encode("utf-8")) > 1024
                or target not in allowed.get(source, set())):
            raise ValueError("Selected mapping is not a directly projectable candidate for this draft.")
        selected[source] = target
    if len(set(selected.values())) != len(selected):
        raise ValueError("Each registered destination field can be selected only once.")
    merged = dict(base_mapping)
    for source in selected:
        merged.pop(source, None)
    selected_targets = set(selected.values())
    merged = {source: target for source, target in merged.items() if target not in selected_targets}
    merged.update(selected)
    if len(set(merged.values())) != len(merged):
        raise ValueError("The resulting mapping assigns a registered field more than once.")
    return merged


def enforce_byte_budget(total: int) -> None:
    if isinstance(total, bool) or not isinstance(total, int) or total < 0:
        raise ValueError("Byte count must be a nonnegative integer.")
    if total > MAX_UPLOAD_BYTES:
        raise ValueError(f"Input exceeds the shared {MAX_UPLOAD_BYTES}-byte limit.")


def _json_value(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    raise TypeError(f"Value of type {type(value).__name__} cannot be spooled as JSON.")


class RecordSpool:
    """Replayable JSONL spool that keeps full record batches off the heap."""
    def __init__(self):
        self._file = TemporaryFile(mode="w+b")
        self._lock = RLock()
        self.count = 0
        self._spooled_bytes = 0
        self._closed = False
        self.columns: set[str] = set()
        self.sample: list[dict[str, Any]] = []

    def append(self, row: Mapping[str, Any]) -> None:
        body = json.dumps(dict(row), ensure_ascii=False, sort_keys=True,
                          separators=(",", ":"), default=_json_value).encode("utf-8") + b"\n"
        with self._lock:
            if self._closed:
                raise ValueError("Record spool is closed.")
            reserve_temporary(len(body))
            try:
                self._file.write(body)
            except BaseException:
                release_temporary(len(body))
                raise
            self._spooled_bytes += len(body)
            self.count += 1
            self.columns.update(row)
            if len(self.sample) < 5:
                self.sample.append(dict(row))

    def __iter__(self):
        with self._lock:
            self._file.flush()
            self._file.seek(0)
            for line in self._file:
                yield json.loads(line)

    def __len__(self) -> int:
        return self.count

    def __getitem__(self, index: int) -> dict[str, Any]:
        if index < 0:
            index += self.count
        if index < 0 or index >= self.count:
            raise IndexError(index)
        for position, row in enumerate(self):
            if position == index:
                return row
        raise IndexError(index)

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self._file.close()
            finally:
                release_temporary(self._spooled_bytes)
                self._spooled_bytes = 0

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass


def discover_intake_schema(rows) -> dict[str, Any]:
    """Read-only DI.3 discovery over the existing replayable record spool."""
    from tools.source_discovery import discover_record_schema
    from tools.source_compatibility import propose_schema_contracts

    schema = discover_record_schema(rows)
    return {"physical_schema": schema, "contract_proposals": propose_schema_contracts(schema)}


def infer_dataset_type(columns: Sequence[str], rows=()) -> dict[str, Any]:
    """Infer only from parsed fields and content; return diagnostics on uncertainty."""
    observed = set(columns)
    sample = (rows.sample[:20] if isinstance(rows, RecordSpool)
              else list(rows[:20]) if isinstance(rows, Sequence) else [])
    declared = {str(row.get("data_classification", "")).strip().casefold()
                for row in sample if row.get("data_classification")}
    classification = next(iter(declared)) if len(declared) == 1 else None
    signatures = {
        "national_curriculum_catalog": {"program_id", "course_id", "course_name", "course_category",
                                        "credits", "syllabus_text_fa", "source_document_sha256"},
        "national_curriculum_program_rules": {"record_type", "program_id", "degree_level",
                                               "fixed_course_catalog", "source_document_sha256"},
        "course_skill_evidence": {"program_id", "course_id", "term_status", "skill_id", "source_phrase"},
        "job_postings": {"posting_id", "job_field", "activation_month", "skills", "skill_count"},
        "job_postings_synthetic_iran_ce": set(canonical_mapping("job_postings_synthetic_iran_ce")["properties"]),
        "student_outcomes_synthetic_iran_ce": {"record_id", "person_id", "record_type", "program_id",
                                                "degree", "data_classification", "collection_batch"},
    }
    values_ok = {
        "national_curriculum_catalog": lambda: bool(sample) and all(bool(row.get("course_id")) and bool(row.get("course_name")) for row in sample),
        "national_curriculum_program_rules": lambda: bool(sample) and all(str(row.get("fixed_course_catalog", "")).casefold() in {"true", "false", "0", "1"} for row in sample),
        "course_skill_evidence": lambda: bool(sample) and all(bool(row.get("skill_id")) and bool(row.get("source_phrase")) for row in sample),
        "job_postings": lambda: bool(sample) and all(bool(row.get("posting_id")) and bool(row.get("activation_month")) and row.get("skills") is not None for row in sample),
        "job_postings_synthetic_iran_ce": lambda: bool(sample) and classification == "synthetic" and all(row.get("data_classification") == "synthetic" for row in sample),
        "student_outcomes_synthetic_iran_ce": lambda: bool(sample) and classification == "synthetic" and all(row.get("record_type") and row.get("record_id") for row in sample),
    }
    candidates = []
    for dataset_id, signature in signatures.items():
        hits = observed & signature
        content_ok = values_ok[dataset_id]()
        if dataset_id == "job_postings" and classification == "synthetic":
            continue
        if dataset_id == "job_postings_synthetic_iran_ce" and classification != "synthetic":
            continue
        if dataset_id == "student_outcomes_synthetic_iran_ce" and classification != "synthetic":
            continue
        if content_ok and len(hits) >= max(2, len(signature) // 2):
            candidates.append(dataset_id)
    candidates.sort()
    diagnostics = []
    for dataset_id in candidates:
        missing = sorted(signatures[dataset_id] - observed)
        diagnostics.append({"dataset_type": dataset_id, "missing_fields": missing,
                            "conflicting_fields": []})
    if len(candidates) == 1:
        return {"status": "detected", "dataset_type": candidates[0],
                "classification": classification or ("synthetic" if candidates[0].endswith("synthetic_iran_ce") else "real"),
                "candidates": candidates, "diagnostics": diagnostics}
    if not candidates:
        related = []
        for dataset_id, signature in signatures.items():
            overlap = observed & signature
            if overlap:
                conflicting = []
                if sample:
                    checks = {
                        "national_curriculum_catalog": {"course_id": lambda v: bool(v), "course_name": lambda v: bool(v)},
                        "national_curriculum_program_rules": {"fixed_course_catalog": lambda v: str(v).casefold() in {"true", "false", "0", "1"}},
                        "course_skill_evidence": {"skill_id": lambda v: bool(v), "source_phrase": lambda v: bool(v)},
                        "job_postings": {"posting_id": lambda v: bool(v), "activation_month": lambda v: bool(v), "skills": lambda v: v is not None},
                        "job_postings_synthetic_iran_ce": {"data_classification": lambda v: v == "synthetic"},
                        "student_outcomes_synthetic_iran_ce": {"data_classification": lambda v: v == "synthetic", "record_id": lambda v: bool(v)},
                    }[dataset_id]
                    conflicting = sorted(field for field, check in checks.items()
                                         if field in observed and any(not check(row.get(field)) for row in sample))
                related.append({"dataset_type": dataset_id,
                                "missing_fields": sorted(signature - observed),
                                "conflicting_fields": conflicting})
        # Shared headers (for example program_id) are evidence for multiple
        # registered contracts. Keep those drafts explicitly ambiguous so the
        # review screen can show each contract's missing/conflicting fields.
        overlapping = [item["dataset_type"] for item in related]
        if len(overlapping) > 1:
            return {"status": "ambiguous", "dataset_type": None,
                    "classification": classification, "candidates": overlapping,
                    "diagnostics": related}
        return {"status": "unknown", "dataset_type": None, "classification": classification,
                "candidates": [], "diagnostics": related}
    return {"status": "ambiguous", "dataset_type": None, "classification": classification,
            "candidates": candidates, "diagnostics": diagnostics}


def sniff_file_format(path: str) -> str:
    with open(path, "rb") as stream:
        head = stream.read(8192)
    if not head:
        return "empty"
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"PK\x03\x04"):
        try:
            with ZipFile(path) as archive:
                names = set(archive.namelist())
            if "xl/workbook.xml" in names:
                return "xlsx"
        except (BadZipFile, OSError):
            pass
        return "unknown"
    try:
        text = head.decode("utf-8-sig")
    except UnicodeDecodeError:
        return "unknown"
    stripped = text.lstrip()
    if stripped.startswith(("[", "{")):
        return "json"
    return "csv"


def suggested_mapping(dataset_id: str | None, columns: Sequence[str]) -> dict[str, str]:
    if not dataset_id:
        return {}
    properties = (get_operational_contract(OUTCOMES)["fields"] if dataset_id == OUTCOMES
                  else canonical_mapping(dataset_id)["properties"])
    return {field: field for field in columns if field in properties}


def contract_missing_fields(dataset_id: str, mapping: Mapping[str, str]) -> list[str]:
    if dataset_id == "student_outcomes_synthetic_iran_ce":
        required = {"record_id", "person_id", "record_type", "program_id", "degree",
                    "data_classification", "collection_batch", "generator", "generator_version",
                    "observed_on"}
    else:
        profile = get_dataset_profile(dataset_id)
        required = set(profile.get("validation", {}).get("required_fields", ()))
        required.update(profile.get("provenance_contract", {}).get("required_fields", ()))
        required.difference_update({"source", "observed_at", "collection_batch", "time_granularity"})
    return sorted(required - set(mapping.values()))


def resolve_backing_index(client: Any, alias: str) -> str | None:
    response = client.indices.get_alias(name=alias)
    body = getattr(response, "body", response)
    if not isinstance(body, Mapping) or len(body) != 1:
        return None
    return next(iter(body))


def review_records(
    rows,
    *,
    dataset_id: str,
    field_mapping: Mapping[str, str],
    source: Mapping[str, str],
    collection_batch: str,
    classification: str,
    columns: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Project reviewed source columns into a registered contract and validate."""
    if dataset_id not in SUPPORTED_DATASETS:
        raise ValueError("Dataset type is not enabled for UI intake.")
    if not isinstance(rows, Sequence) and not hasattr(rows, "__iter__"):
        raise ValueError("Source adapter did not produce an iterable record stream.")
    if dataset_id == "student_outcomes_synthetic_iran_ce":
        return review_academic2_records(rows, field_mapping=field_mapping, source=source,
                                        collection_batch=collection_batch, columns=columns)
    if dataset_id == "job_postings_synthetic_iran_ce":
        raise ValueError("Synthetic postings must use the registered PostingStage and publisher.")
    profile = get_dataset_profile(dataset_id)
    if classification not in profile.get("supported_classifications", ("real",)):
        raise ValueError(f"Dataset '{dataset_id}' does not accept {classification} records.")
    if get_dataset_index(dataset_id, classification) != SUPPORTED_DATASETS[dataset_id]:
        raise ValueError("Resolved destination differs from the registered operational alias.")
    if not isinstance(field_mapping, Mapping) or not field_mapping:
        raise ValueError("At least one source-to-contract field mapping is required.")

    canonical_fields = set(canonical_mapping(dataset_id)["properties"])
    provenance_fields = set(profile.get("provenance_contract", {}).get("required_fields", ()))
    if any(not isinstance(src, str) or not isinstance(dst, str) or dst not in canonical_fields
           for src, dst in field_mapping.items()):
        raise ValueError("Field mapping includes a field outside the registered contract.")
    if len(set(field_mapping.values())) != len(field_mapping):
        raise ValueError("Each destination field can be mapped only once.")
    source_columns = set(columns or (rows[0].keys() if isinstance(rows, Sequence) and rows else ()))
    missing_columns = set(field_mapping) - source_columns
    if missing_columns:
        raise ValueError("Mapping references source columns that are not present.")

    manifest_fields = ("source", "observed_at", "collection_batch", "time_granularity")
    now = datetime.now(timezone.utc).isoformat()
    prepared = RecordSpool()
    error_samples = []
    error_count = 0
    import sqlite3
    keys_db = sqlite3.connect("")
    keys_db.execute("CREATE TABLE seen (identity TEXT PRIMARY KEY)")
    count = 0
    required = set(profile.get("validation", {}).get("required_fields", ()))
    required.update(profile.get("provenance_contract", {}).get("required_fields", ()))
    identity = profile.get("document_id_fields", ())
    try:
        for position, row in enumerate(rows, start=1):
            count = position
            row_errors = []
            if not isinstance(row, Mapping):
                row_errors.append({"code": "INVALID_RECORD", "record_id": str(position),
                                   "message": "Record must be an object."})
                normalized = {}
            else:
                declared_classification = row.get("data_classification")
                if declared_classification is not None and declared_classification != "" and declared_classification != classification:
                    row_errors.append({"code": "CLASSIFICATION_CONFLICT", "field": "data_classification",
                                       "record_id": str(position), "message": "Selected classification conflicts with source record metadata."})
                projected = {target: row.get(source_name) for source_name, target in field_mapping.items()}
                # CSV represents missing optional values as empty strings.
                projected = {
                    field: value for field, value in projected.items()
                    if field in required or not isinstance(value, str) or value.strip()
                }
                for field in manifest_fields:
                    if field in provenance_fields and field not in projected:
                        projected[field] = {
                            "source": (str(source.get("name") or "UI upload")
                                       + (" [sha256:" + str(source["sha256"]) + "]" if source.get("sha256") else "")),
                            "observed_at": now,
                            "collection_batch": collection_batch,
                            "time_granularity": "source_record",
                        }[field]
                for declared in (row.get("collection_batch"), projected.get("collection_batch")):
                    if declared is not None and declared != "" and declared != collection_batch:
                        row_errors.append({"code": "COLLECTION_BATCH_MISMATCH", "field": "collection_batch",
                                           "record_id": str(position), "message": "Source batch differs from the reviewed batch."})
                        break
                mapped_classification = projected.get("data_classification")
                if mapped_classification is not None and mapped_classification != "" and mapped_classification != classification:
                    row_errors.append({"code": "CLASSIFICATION_CONFLICT", "field": "data_classification",
                                       "record_id": str(position), "message": "Mapped classification differs from the reviewed classification."})
                projected["data_classification"] = classification
                normalized, issues = normalize_real_record(dataset_id, projected, record_id=str(position))
                row_errors.extend(issues)
                for field in sorted(required):
                    if normalized.get(field) in (None, "", []):
                        row_errors.append({"code": "MISSING_REQUIRED_FIELD", "field": field,
                                           "record_id": str(position),
                                           "message": f"Required field '{field}' is missing."})
                key = tuple(normalized.get(field) for field in identity)
                if not identity or any(
                    not isinstance(value, (str, int)) or isinstance(value, bool) or not str(value).strip()
                    for value in key
                ):
                    row_errors.append({"code": "MISSING_REFERENCE_KEY", "field": ",".join(identity),
                                       "record_id": str(position), "message": "Registered document identity is incomplete."})
                else:
                    key_json = "::".join(str(value).strip() for value in key)  # Same ID as atomic publisher.
                    try:
                        keys_db.execute("INSERT INTO seen(identity) VALUES (?)", (key_json,))
                    except sqlite3.IntegrityError:
                        row_errors.append({"code": "DUPLICATE_REFERENCE_KEY", "field": ",".join(identity),
                                           "record_id": str(position), "message": "Duplicate registered document identity."})
            if row_errors:
                error_count += len(row_errors)
                error_samples.extend(row_errors[:max(0, 100 - len(error_samples))])
            else:
                prepared.append(normalized)
    finally:
        keys_db.close()

    destination = get_dataset_index(dataset_id, classification)
    if error_count:
        prepared.close()
    return {
        "status": "ready_for_review" if count and not error_count else "failed",
        "dataset_type": dataset_id,
        "classification": classification,
        "destination_alias": destination,
        "backing_index": None,
        "source": dict(source),
        "mapping": dict(field_mapping),
        "row_count": count,
        "collection_batch": collection_batch,
        "retrieved_at": now,
        "error_count": error_count,
        "errors": error_samples,
        "sample": prepared.sample,
        "mapping_fields": canonical_mapping(dataset_id)["properties"],
        "records": prepared if not error_count else [],
    }


def review_academic2_records(rows, *, field_mapping, source, collection_batch, columns=None):
    """Validate uploads against the active academic2 mapping; this contract has no generic publisher."""
    from tools.data_normalization import _normalize_field

    mapping = academic_v2_mapping()
    properties = mapping["properties"]
    source_columns = set(columns or (rows[0].keys() if isinstance(rows, Sequence) and rows and isinstance(rows[0], Mapping) else ()))
    errors = []
    error_count = 0
    sample = []
    prepared = RecordSpool()
    keys_db = __import__("sqlite3").connect("")
    keys_db.execute("CREATE TABLE ids (identity TEXT PRIMARY KEY)")
    count = 0
    if len(set(field_mapping.values())) != len(field_mapping):
        errors.append({"code": "INVALID_ACADEMIC2_MAPPING", "message": "Each destination field can be mapped only once."})
    for source_name, target in field_mapping.items():
        if source_name not in source_columns or target not in properties:
            errors.append({"code": "INVALID_ACADEMIC2_MAPPING", "field": target,
                           "message": "Field is absent from the source or active academic2 mapping."})
    if errors:
        keys_db.close()
        prepared.close()
        return {"status": "failed", "dataset_type": "student_outcomes_synthetic_iran_ce",
                "classification": "synthetic", "destination_alias": "student_outcomes_synthetic_iran_ce",
                "source": dict(source), "mapping": dict(field_mapping), "row_count": 0,
                "error_count": len(errors), "errors": errors[:100], "sample": [], "records": []}

    required = {"record_id", "person_id", "record_type", "program_id", "degree",
                "data_classification", "collection_batch", "generator", "generator_version",
                "observed_on"}
    try:
        for position, row in enumerate(rows, start=1):
            count = position
            row_errors = []
            normalized = {}
            if not isinstance(row, Mapping):
                error_count += 1
                if len(errors) < 100:
                    errors.append({"code": "INVALID_RECORD", "record_id": str(position), "message": "Record must be an object."})
                continue
            for field, expected, code in (("data_classification", "synthetic", "ACADEMIC2_CLASSIFICATION_CONFLICT"),
                                          ("collection_batch", collection_batch, "ACADEMIC2_BATCH_CONFLICT")):
                if row.get(field) not in (None, "", expected):
                    row_errors.append({"code": code, "field": field, "record_id": str(position),
                                       "message": "Raw source metadata conflicts with the reviewed contract."})
            for source_name, target in field_mapping.items():
                value, issue = _normalize_field(row.get(source_name), target, properties[target])
                if issue:
                    row_errors.append({"code": "INVALID_ACADEMIC2_FIELD", "field": target,
                                       "record_id": str(position), "message": issue})
                elif value is not None:
                    normalized[target] = value
            for field in sorted(required):
                if not isinstance(normalized.get(field), str) or not normalized[field].strip():
                    row_errors.append({"code": "MISSING_ACADEMIC2_FIELD", "field": field,
                                       "record_id": str(position), "message": "Required by academic2 contract."})
            if normalized.get("data_classification") != "synthetic":
                row_errors.append({"code": "ACADEMIC2_CLASSIFICATION_CONFLICT", "field": "data_classification",
                                   "record_id": str(position), "message": "academic2 records must remain synthetic."})
            if normalized.get("collection_batch") != collection_batch:
                row_errors.append({"code": "ACADEMIC2_BATCH_CONFLICT", "field": "collection_batch",
                                   "record_id": str(position), "message": "Record batch differs from the reviewed batch."})
            identity = normalized.get("record_id")
            if isinstance(identity, str) and identity.strip():
                try:
                    keys_db.execute("INSERT INTO ids(identity) VALUES (?)", (identity,))
                except __import__("sqlite3").IntegrityError:
                    row_errors.append({"code": "DUPLICATE_ACADEMIC2_RECORD_ID", "field": "record_id",
                                       "record_id": identity, "message": "Duplicate academic2 record identity."})
            if row_errors:
                error_count += len(row_errors)
                errors.extend(row_errors[:max(0, 100 - len(errors))])
            else:
                prepared.append(normalized)
                if len(sample) < 5:
                    sample.append(normalized)
    finally:
        keys_db.close()
    if error_count or not count:
        prepared.close()
        sample = []
    return {"status": "contract_validated_blocked" if count and not error_count else "failed",
            "dataset_type": "student_outcomes_synthetic_iran_ce", "classification": "synthetic",
            "destination_alias": "student_outcomes_synthetic_iran_ce", "backing_index": None,
            "source": dict(source), "mapping": dict(field_mapping), "row_count": count,
            "collection_batch": collection_batch, "error_count": error_count, "errors": errors,
            "sample": sample, "records": prepared if not error_count else [],
            "publication_blocked": "The pinned academic2 publisher derives a deterministic release from active national curriculum/rules inputs; it does not accept generic outcome snapshots."}


def map_versioned_source_records(rows, source_columns, field_mapping, contract):
    """Project a fetched API shape into one approved versioned contract.

    The mapping must cover every source and contract field exactly once. This
    prevents silent field drops and keeps the original source receipt alongside
    the normalized records.
    """
    if not isinstance(field_mapping, Mapping) or not field_mapping:
        raise ValueError("An explicit source-to-contract field mapping is required.")
    mapping = dict(field_mapping)
    fields = contract.get("fields") if isinstance(contract, Mapping) else None
    if not isinstance(fields, Mapping) or not fields:
        raise ValueError("The approved contract has no declared fields.")
    if (set(mapping) != set(source_columns)
            or set(mapping.values()) != set(fields)
            or len(set(mapping.values())) != len(mapping)):
        raise ValueError("The source mapping must cover all source and contract fields exactly once.")

    def valid_value(value, field_type):
        if field_type in {"keyword", "text", "date"}:
            return isinstance(value, str) and bool(value.strip())
        if field_type in {"short", "integer", "long"}:
            return isinstance(value, int) and not isinstance(value, bool)
        if field_type in {"float", "double"}:
            return isinstance(value, (int, float)) and not isinstance(value, bool)
        if field_type == "boolean":
            return isinstance(value, bool)
        return False

    prepared = RecordSpool()
    try:
        for position, row in enumerate(rows, start=1):
            if not isinstance(row, Mapping) or set(row) != set(mapping):
                raise ValueError(f"Source row {position} does not match the reviewed source columns.")
            projected = {target: row[source] for source, target in mapping.items()}
            for name, spec in fields.items():
                value = projected.get(name)
                if spec.get("required", True) and not valid_value(value, spec["type"]):
                    raise ValueError(f"Source row {position} has an invalid required value for {name}.")
                if value is not None and not valid_value(value, spec["type"]):
                    raise ValueError(f"Source row {position} has an invalid value for {name}.")
            prepared.append(projected)
        if not len(prepared):
            raise ValueError("API response contains no contract-compatible records.")
        return prepared
    except Exception:
        prepared.close()
        raise


def review_versioned_records(
    client, rows, selection, source, collection_batch, retrieved_at, field_mapping=None
):
    from tools.atomic_data_publisher import approved_publication_contract
    from tools.datasets.dynamic_contract_store import dynamic_contract_mapping
    from tools.data_normalization import _normalize_field

    dataset_id, version, digest = selection
    contract = approved_publication_contract(client, dataset_id, version, digest)
    properties = dynamic_contract_mapping(contract)["properties"]
    required = set(contract["identity_fields"]) | set(contract["provenance"]["required_fields"])
    required.update(name for name, spec in contract["fields"].items() if spec.get("required"))
    records = []
    seen = set()
    for row in rows:
        classification = contract["classification"]
        if (row.keys() - properties.keys() or row.get("data_classification", classification) != classification
                or row.get("collection_batch", collection_batch) != collection_batch):
            raise ValueError("Source columns or classification do not match the approved contract.")
        record = {**row, "collection_batch": collection_batch, "data_classification": classification}
        if record.keys() - properties.keys() or any(record.get(name) in (None, "") for name in required):
            raise ValueError("A required contract field is missing or collection_batch is undeclared.")
        for field, value in tuple(record.items()):
            normalized, error = _normalize_field(value, field, properties[field])
            if error:
                raise ValueError(error)
            record[field] = normalized
        identity = [record[name] for name in contract["identity_fields"]]
        if any(type(value) not in (str, int) or not str(value).strip() for value in identity):
            raise ValueError("Invalid contract record identity.")
        key = "::".join(str(value).strip() for value in identity)
        if key in seen:
            raise ValueError("Duplicate contract record identity.")
        seen.add(key)
        records.append(record)
    if not records:
        raise ValueError("No rows to review.")
    return {
        "status": "ready_for_review", "dataset_type": dataset_id, "classification": classification,
        "destination_alias": dataset_id, "source": source,
        "mapping": dict(field_mapping or {}),
        "row_count": len(records), "collection_batch": collection_batch, "retrieved_at": retrieved_at,
        "approved_contract": (version, digest), "records": records, "sample": records[:5],
        "errors": [], "error_count": 0,
    }


def review_artifact_digest(review: Mapping[str, Any]) -> str:
    """Bind the exact reviewed publication inputs, using bounded streaming."""
    if review.get("status") != "ready_for_review":
        raise ValueError("Only a validated review has an approval artifact.")
    metadata = {key: review[key] for key in (
        "dataset_type", "classification", "destination_alias", "source", "mapping",
        "row_count", "collection_batch", "retrieved_at",
    )}
    posting = review.get("posting_document")
    if "approved_contract" in review:
        metadata["approved_contract"] = review["approved_contract"]
    if posting is not None:
        metadata["posting"] = {
            "schema": posting["schema"], "classification": posting["classification"],
            "title": posting["title"], "row_count": posting["row_count"],
            "source": posting["data"]["source"], "mapping": posting["data"]["mapping"],
        }
        rows = posting["data"]["stage"].records()
    else:
        rows = review["records"]
    digest = hashlib.sha256(b"nexusops:di6:approval:v1\n")

    def add(value):
        encoded = json.dumps(value, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), allow_nan=False).encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)

    add(metadata)
    count = 0
    for row in rows:
        add(row)
        count += 1
    if count != review["row_count"] or count == 0:
        raise ValueError("Reviewed artifact record count changed.")
    return digest.hexdigest()



def publication_document_digest(dataset_id: str, document: Mapping[str, Any]) -> str:
    """Bind the legacy review document to the same explicit approval digest."""
    if not isinstance(document, Mapping) or not isinstance(document.get("data"), Mapping):
        raise ValueError("Reviewed publication document is malformed.")
    data = document["data"]
    stage = data.get("stage")
    if stage is not None:
        rows = stage.records()
    else:
        rows = data.get("records")
    if rows is None:
        raise ValueError("Reviewed publication document has no records.")
    metadata = {
        "dataset_id": dataset_id, "schema": document.get("schema"),
        "classification": document.get("classification"), "title": document.get("title"),
        "row_count": document.get("row_count"),
        "approval_generation": document.get("approval_generation"),
        "source": data.get("source"),
        "mapping": data.get("mapping"),
    }
    digest = hashlib.sha256(b"nexusops:di6:legacy-approval:v1\n")

    def add(value):
        encoded = json.dumps(value, sort_keys=True, ensure_ascii=False,
                             separators=(",", ":"), allow_nan=False).encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)

    add(metadata)
    count = 0
    for row in rows:
        add(row)
        count += 1
    if count != document.get("row_count") or count == 0:
        raise ValueError("Reviewed publication document count changed.")
    return digest.hexdigest()


def publish_review(client: Any, review: Mapping[str, Any], *, on_candidate_ready=None) -> dict[str, Any]:
    """Publish an approved review and verify its records and alias before receipt."""
    if review.get("status") != "ready_for_review" or not review.get("records"):
        raise ValueError("Only a validated review can be published.")
    dataset_id = str(review["dataset_type"])
    if dataset_id == "student_outcomes_synthetic_iran_ce":
        raise ValueError("Student outcomes uploads require the verified academic2 publisher contract.")
    from tools.atomic_data_publisher import _body
    from tools.data_ingestion import ingest_real_records

    source = review["source"]
    collection_batch = str(review["collection_batch"])
    manifest = {
        "collection_batch": collection_batch,
        "source_name": str(source.get("name") or "Persian UI upload"),
        "source_url": str(source.get("url") or "local-upload://" + str(source.get("sha256", "unknown"))),
        "publisher": str(source.get("publisher") or "User supplied source"),
        "retrieved_at": str(review["retrieved_at"]),
        "geographic_scope": str(source.get("geographic_scope") or "unspecified"),
        "license": str(source.get("license") or "unspecified"),
        "collection_method": str(source.get("collection_method") or "user_upload"),
        "limitations": str(source.get("limitations") or "Source supplied through the Persian UI."),
    }
    selection = review.get("approved_contract")
    if selection is not None:
        from tools.atomic_data_publisher import approved_publication_contract
        from tools.datasets.dynamic_contract_store import DynamicDatasetContractStore

        contract = approved_publication_contract(client, dataset_id, *selection)
        alias = contract["storage"]["alias"]
        identity_fields = contract["identity_fields"]
        replayed = bool(client.indices.exists_alias(name=alias))
        if replayed:
            result = {"physical_index": contract["storage"]["physical_index"]}
        else:
            result = ingest_real_records(
                client, dataset_id, review["records"], manifest,
                on_candidate_ready=on_candidate_ready, approved_contract=selection,
            )
        DynamicDatasetContractStore(client)._verify_prepared_target(contract)
    elif on_candidate_ready is None:
        result = ingest_real_records(client, dataset_id, review["records"], manifest)
    else:
        result = ingest_real_records(
            client, dataset_id, review["records"], manifest,
            on_candidate_ready=on_candidate_ready,
        )
    if selection is None:
        alias = get_dataset_index(dataset_id, "real")
        identity_fields = get_dataset_profile(dataset_id)["document_id_fields"]
    targets = _body(client.indices.get_alias(name=alias))
    if len(targets) != 1:
        raise RuntimeError("Published destination alias does not resolve to exactly one backing index.")
    backing_index = next(iter(targets))
    if backing_index != result.get("physical_index"):
        raise RuntimeError("Published alias does not point to the intended backing index.")
    expected = review["records"]
    expected_count = len(expected)
    if selection is not None and replayed:
        count = _body(client.count(index=alias))
        if count.get("count") != expected_count or count.get("_shards", {}).get("failed") != 0:
            raise RuntimeError("Published dataset count differs from the reviewed snapshot.")
    from itertools import islice
    iterator = iter(expected)
    while batch := list(islice(iterator, 500)):
        ids = ["::".join(str(row[field]).strip() for field in identity_fields)
               for row in batch]
        response = _body(client.mget(index=alias, ids=ids))
        docs = response.get("docs", [])
        if len(docs) != len(batch) or any(
            not doc.get("found") or doc.get("_index") != backing_index
            or doc.get("_source") != row
            for doc, row in zip(docs, batch)
        ):
            raise RuntimeError("Published records failed alias readback verification.")
    if selection is not None and replayed:
        DynamicDatasetContractStore(client)._verify_prepared_target(contract)
    return {
        "status": "published",
        "source_file": source.get("name"),
        "dataset_type": dataset_id,
        "alias": alias,
        "backing_index": backing_index,
        "verified_record_count": expected_count,
        "source_sha256": source.get("sha256"),
        **({"replayed": replayed} if selection is not None else {}),
    }


def reference_report(client: Any, review: Mapping[str, Any]) -> dict[str, Any]:
    """Use the shared national-reference boundary for national course evidence."""
    if review.get("dataset_type") != "course_skill_evidence":
        return {"checked_records": 0, "error_count": 0, "errors": [], "errors_truncated": False}
    from tools.ingestion_references import audit_national_course_references

    return audit_national_course_references(client, review["records"])


def reference_errors(client: Any, review: Mapping[str, Any]) -> list[dict[str, str]]:
    """Compatibility helper returning bounded diagnostic samples."""
    return reference_report(client, review)["errors"]
