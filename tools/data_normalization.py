"""Source-independent normalization into NexusOps canonical dataset contracts.

Source adapters map source-specific columns before this module is called.
This module never expands the Registry schema to accommodate an input source.
"""
from __future__ import annotations

import math
import struct
from collections.abc import Mapping
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from tools.data_governance import validate_record_provenance
from tools.dataset_registry import get_dataset_profile
from tools.retained_sources import RETAINED_SOURCE_DATASETS, validate_record


def _issue(code: str, message: str, *, field: str | None = None,
           record_id: str | None = None) -> dict[str, str]:
    result = {"code": code, "message": message}
    if field:
        result["field"] = field
    if record_id:
        result["record_id"] = record_id
    return result


def _normalize_value(value: Any, field: str, field_type: str) -> tuple[Any, str | None]:
    if value is None:
        return None, None

    if field_type in {"keyword", "text"}:
        if isinstance(value, str):
            normalized = value.strip()
            if not normalized:
                return None, f"Field '{field}' cannot be an empty string."
            try:
                size = len(normalized.encode("utf-8"))
            except UnicodeEncodeError:
                return None, f"Field '{field}' must contain valid Unicode."
            if field_type == "keyword" and size > 32766:
                return None, f"Field '{field}' exceeds the keyword UTF-8 term limit."
            return normalized, None
        if field_type == "keyword" and isinstance(value, list):
            normalized_values = []
            for item in value:
                if not isinstance(item, str) or not item.strip():
                    return None, f"Every value in '{field}' must be a non-empty string."
                normalized_item, error = _normalize_value(item, field, "keyword")
                if error:
                    return None, error
                normalized_values.append(normalized_item)
            return normalized_values, None
        return None, f"Field '{field}' must be a string" + (
            " or an array of strings." if field_type == "keyword" else "."
        )

    integer_bounds = {
        "byte": (-128, 127), "short": (-32768, 32767),
        "integer": (-(2**31), 2**31 - 1),
        "long": (-(2**63), 2**63 - 1),
        "unsigned_long": (0, 2**64 - 1),
    }
    if field_type in integer_bounds:
        if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
            return None, f"Field '{field}' must be an integer, not a boolean or unsupported value."
        try:
            number = Decimal(value.strip()) if isinstance(value, str) else Decimal(value)
            lower, upper = integer_bounds[field_type]
            if not number.is_finite() or number < lower or number > upper or number != number.to_integral_value():
                return None, f"Field '{field}' must be a finite integer within the {field_type} range."
            return int(number), None
        except (InvalidOperation, TypeError, ValueError, OverflowError):
            return None, f"Field '{field}' must be an integer."

    if field_type in {"float", "double", "scaled_float", "half_float"}:
        if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
            return None, f"Field '{field}' must be numeric, not a boolean or unsupported value."
        try:
            number = float(value)
        except (TypeError, ValueError, OverflowError):
            return None, f"Field '{field}' must be numeric."
        if not math.isfinite(number):
            return None, f"Field '{field}' must be finite."
        if field_type in {"float", "half_float"}:
            fmt = "f" if field_type == "float" else "e"
            try:
                converted = struct.unpack(fmt, struct.pack(fmt, number))[0]
                if not math.isfinite(converted):
                    raise OverflowError
            except (OverflowError, struct.error):
                return None, f"Field '{field}' exceeds the {field_type} range."
        return number, None

    if field_type == "boolean":
        if isinstance(value, bool):
            return value, None
        if isinstance(value, str):
            normalized = value.strip().casefold()
            if normalized in {"true", "1", "yes"}:
                return True, None
            if normalized in {"false", "0", "no"}:
                return False, None
        if isinstance(value, int) and value in (0, 1):
            return bool(value), None
        return None, f"Field '{field}' must be a boolean."

    if field_type == "date":
        if not isinstance(value, str):
            return None, f"Field '{field}' must be an ISO-8601 date string."
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None, f"Field '{field}' must be an ISO-8601 date string."
        return parsed.isoformat(), None

    if field_type in {"object", "nested"}:
        if isinstance(value, Mapping):
            return dict(value), None
        return None, f"Field '{field}' must be an object."

    return None, f"Registry field '{field}' has unsupported canonical type '{field_type}'."



def _normalize_field(value: Any, field: str, spec: Mapping[str, Any]) -> tuple[Any, str | None]:
    """Enforce registered child properties as well as the top-level field type."""
    field_type = str(spec.get("type", ""))
    if value is None or field_type not in {"object", "nested"}:
        return _normalize_value(value, field, field_type)
    properties = spec.get("properties", {})
    if not isinstance(value, Mapping):
        return None, f"Field '{field}' must be an object."
    normalized = {}
    for name, child in value.items():
        if not isinstance(name, str) or name not in properties:
            return None, f"Field '{field}' contains an unregistered child property."
        child_value, error = _normalize_field(child, f"{field}.{name}", properties[name])
        if error:
            return None, error
        normalized[name] = child_value
    return normalized, None


def normalize_real_record(
    dataset_id: str,
    record: Mapping[str, Any],
    *,
    record_id: str | None = None,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    """Normalize one source-adapted record against its registered contract.

    Input-only fields that NexusOps does not support are discarded. Canonical
    fields absent from the source remain absent; they are not synthesized as
    null. The Dataset Registry's required_fields and provenance contract decide
    whether an incomplete record is valid. The returned document contains only
    canonical Registry fields, supported provenance metadata, and the real-data
    classification marker.
    """
    if not isinstance(record, Mapping):
        return {}, [_issue("INVALID_RECORD", "Each record must be a mapping.", record_id=record_id)]

    profile = get_dataset_profile(dataset_id)
    fields = profile.get("fields", {})
    provenance_contract = profile.get("provenance_contract", {})
    provenance_fields = set(provenance_contract.get("required_fields", [])) | set(
        provenance_contract.get("optional_fields", [])
    )
    issues: list[dict[str, str]] = []
    normalized: dict[str, Any] = {}

    # Deliberately do not copy or reject input-only fields. The canonical
    # contract is a projection: unsupported source attributes are dropped.
    for field, field_config in fields.items():
        if field not in record:
            continue
        value, error = _normalize_field(record[field], field, field_config)
        if error:
            issues.append(_issue(
                "INVALID_FIELD_TYPE", error, field=field, record_id=record_id
            ))
        else:
            normalized[field] = value

    # Provenance is governed separately from analytical fields, but is part of
    # the persisted canonical document and therefore must be explicitly mapped.
    for field in provenance_fields:
        if field not in record:
            continue
        value = record[field]
        if value is None:
            normalized[field] = None
        elif isinstance(value, str) and value.strip():
            prepared, error = _normalize_value(value, field, "keyword")
            if error:
                issues.append(_issue("INVALID_PROVENANCE_TYPE", error, field=field, record_id=record_id))
            else:
                normalized[field] = prepared
        else:
            issues.append(_issue(
                "INVALID_PROVENANCE_TYPE",
                f"Provenance field '{field}' must be a non-empty string when supplied.",
                field=field,
                record_id=record_id,
            ))

    validation = profile.get("validation", {})
    allow_empty_arrays = set(validation.get("allow_empty_arrays", ()))
    for field in validation.get("required_fields", []):
        value = normalized.get(field)
        if (value is None or (isinstance(value, str) and not value.strip())
                or (isinstance(value, list) and not value and field not in allow_empty_arrays)):
            issues.append(_issue(
                "MISSING_DATA_FIELD",
                f"Required dataset field '{field}' is missing or empty.",
                field=field,
                record_id=record_id,
            ))

    ranges = profile.get("validation", {}).get("expected_numeric_ranges", {})
    for field, bounds in ranges.items():
        if field not in normalized or normalized[field] is None:
            continue
        value = normalized[field]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue  # The type validator already reports the invalid value.
        minimum = bounds.get("min")
        maximum = bounds.get("max")
        if minimum is not None and value < minimum:
            issues.append(_issue(
                "NUMERIC_VALUE_OUT_OF_RANGE",
                f"Field '{field}' is below its registered minimum ({minimum}).",
                field=field,
                record_id=record_id,
            ))
        if maximum is not None and value > maximum:
            issues.append(_issue(
                "NUMERIC_VALUE_OUT_OF_RANGE",
                f"Field '{field}' exceeds its registered maximum ({maximum}).",
                field=field,
                record_id=record_id,
            ))

    supplied_classification = record.get("data_classification")
    if supplied_classification not in (None, "real"):
        issues.append(_issue(
            "CLASSIFICATION_CONFLICT",
            "Real ingestion rejects records classified as non-real.",
            field="data_classification",
            record_id=record_id,
        ))

    if dataset_id in RETAINED_SOURCE_DATASETS:
        try:
            validate_record(normalized)
        except ValueError as exc:
            issues.append(_issue(
                "INVALID_PROGRAM_ID" if not isinstance(normalized.get("program_id"), str) else "EXCLUDED_PROGRAM",
                str(exc), field="program_id", record_id=record_id,
            ))
    issues.extend(validate_record_provenance(normalized, record_id=record_id))
    normalized["data_classification"] = "real"
    return normalized, issues
