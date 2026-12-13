"""Explicit registry and factory for universal source adapters.

The registry selects a raw-source reader by format. It does not discover
providers, infer source formats, transform records, or start ingestion.
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import tempfile
from collections.abc import Iterator
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

from tools.persian_ui.temporary_storage import TemporaryBytes
from tools.adapters.api_adapter import APISourceAdapter
from tools.adapters.base import (
    RawRecord,
    MAX_JSON_NESTING,
    MAX_RECORD_BYTES,
    SourceAdapter,
    SourceSpec,
    validate_source_adapter,
)
from tools.adapters.configured_api_adapter import ConfiguredAPISourceAdapter
from tools.adapters.csv_adapter import CSVSourceAdapter
from tools.adapters.json_adapter import JSONSourceAdapter
from tools.adapters.pdf_adapter import PDFSourceAdapter
from tools.adapters.xlsx_adapter import XLSXSourceAdapter, _validate_workbook_archive


_ACQUISITION_SLOTS = threading.BoundedSemaphore(2)
_FILE_FORMATS = frozenset({"csv", "json", "xlsx", "pdf"})
_API_FORMATS = frozenset({"api", "api_config"})


def _detect_file_format(path: Path) -> str:
    with path.open("rb") as stream:
        probe = stream.read(8192)
    if probe.startswith(b"%PDF-"):
        return "pdf"
    if probe.startswith(b"PK\x03\x04"):
        try:
            _validate_workbook_archive(path)
            return "xlsx"
        except (OSError, ValueError):
            pass
        return "zip"
    try:
        text = probe.decode("utf-8-sig").lstrip()
    except UnicodeDecodeError:
        return "binary"
    if text.startswith("["):
        return "json_array"
    if text.startswith("{"):
        first_line = text.splitlines()[0] if text.splitlines() else text
        try:
            if isinstance(json.loads(first_line), dict):
                return "jsonl"
        except (json.JSONDecodeError, RecursionError):
            pass
        return "json"
    if not text:
        return "empty"
    return "csv"


def _record_shape(record: RawRecord, *, max_depth: int, max_bytes: int) -> None:
    stack = [(record, 1)]
    while stack:
        value, depth = stack.pop()
        if depth > max_depth:
            raise ValueError(f"Source record exceeds the {max_depth}-level nesting limit.")
        if isinstance(value, dict):
            stack.extend((child, depth + 1) for child in value.values())
        elif isinstance(value, (list, tuple)):
            stack.extend((child, depth + 1) for child in value)
    try:
        size = len(json.dumps(record, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8"))
    except (TypeError, ValueError, RecursionError):
        raise ValueError("Source record cannot be represented within the record-size limit.") from None
    if size > max_bytes:
        raise ValueError(f"Source record exceeds the {max_bytes}-byte record-size limit.")


def _snapshot_file(format_name: str, source: SourceSpec, directory: str, budget: TemporaryBytes) -> SourceSpec:
    path = Path(source.uri)
    if not path.is_file():
        raise FileNotFoundError("Source file does not exist or is not a regular file.")
    suffix = path.suffix.lower()
    if not suffix or len(suffix) > 16 or not re.fullmatch(r"\.[a-z0-9]{1,15}", suffix):
        suffix = {"csv": ".csv", "json": ".json", "xlsx": ".xlsx", "pdf": ".pdf"}.get(format_name, ".dat")
    snapshot = Path(directory) / f"source{suffix}"
    digest = hashlib.sha256()
    processed = 0
    with path.open("rb") as original, snapshot.open("wb") as frozen:
        for block in iter(lambda: original.read(1024 * 1024), b""):
            processed += len(block)
            if processed > source.max_bytes:
                source.receipt.bytes_processed = processed
                raise ValueError(f"Source file exceeds the configured {source.max_bytes}-byte limit.")
            digest.update(block)
            budget.write(frozen, block)
    detected = _detect_file_format(snapshot)
    accepted = {
        "csv": {"csv"},
        "json": {"json", "jsonl", "json_array"},
        "xlsx": {"xlsx"},
        "pdf": {"pdf"},
    }
    if format_name not in accepted:
        raise ValueError("File acquisition requires a registered file format.")
    if detected not in accepted[format_name]:
        raise ValueError(f"Declared format '{format_name}' does not match detected content '{detected}'.")
    receipt = source.receipt
    receipt.declared_format = format_name
    receipt.detected_format = detected
    receipt.bytes_processed = processed
    receipt.sha256 = digest.hexdigest()
    return SourceSpec(
        str(snapshot), options=source.options, source_id=source.source_id,
        source_kind=source.source_kind, source_name=source.source_name,
        trust_policy=source.trust_policy, allowed_hosts=source.allowed_hosts,
        max_bytes=source.max_bytes, receipt=receipt,
    )


def _reset_receipt(source: SourceSpec) -> None:
    receipt = source.receipt
    receipt.declared_format = None
    receipt.detected_format = None
    receipt.started_at = datetime.now(timezone.utc).isoformat()
    receipt.completed_at = None
    receipt.bytes_processed = 0
    receipt.sha256 = None
    receipt.record_count = 0
    receipt.page_count = None
    receipt.checkpoint_status = None
    receipt.status = "running"
    receipt.complete = False
    receipt.diagnostics.clear()
    options_receipt = source.options.get("source_receipt")
    if isinstance(options_receipt, dict):
        options_receipt.clear()


def _sanitize_diagnostic(error: Exception) -> str:
    message = str(error)
    message = re.sub(r"https?://[^\s]+", "[redacted-url]", message, flags=re.IGNORECASE)
    message = re.sub(r"(?i)(authorization|cookie|token|api[_-]?key)\s*[:=]\s*[^\s,;]+", r"\1=[redacted]", message)
    return f"{type(error).__name__}: {message[:200]}"[:240]


class SourceAdapterRegistry:
    """Hold validated adapters under their declared format names."""

    def __init__(self) -> None:
        self._adapters: dict[str, SourceAdapter] = {}

    @staticmethod
    def _normalize_format_name(format_name: str) -> str:
        if not isinstance(format_name, str) or not format_name.strip():
            raise ValueError("Adapter format_name must be a non-empty string.")
        return format_name.strip().lower()

    def register(self, adapter: SourceAdapter, *, replace: bool = False) -> None:
        """Register an adapter; replacement must be explicitly requested."""
        validate_source_adapter(adapter)
        name = self._normalize_format_name(adapter.format_name)
        if name in self._adapters and not replace:
            raise ValueError(
                f"An adapter for format '{name}' is already registered."
            )
        self._adapters[name] = adapter

    def get_adapter(self, format_name: str) -> SourceAdapter:
        """Return the adapter registered for a format or raise a clear error."""
        name = self._normalize_format_name(format_name)
        try:
            return self._adapters[name]
        except KeyError:
            available = ", ".join(self.formats) or "(none)"
            raise KeyError(
                f"No source adapter is registered for '{name}'. "
                f"Available formats: {available}."
            ) from None

    @property
    def formats(self) -> tuple[str, ...]:
        """Registered format names in registration order."""
        return tuple(self._adapters)

    def iter_records(
        self, format_name: str, source: SourceSpec
    ) -> Iterator[RawRecord]:
        """Dispatch to the selected adapter without buffering its records."""
        if not isinstance(source, SourceSpec):
            raise TypeError("source must be a SourceSpec instance.")
        normalized = self._normalize_format_name(format_name)
        adapter = self.get_adapter(normalized)
        return self._acquire(normalized, source, adapter)

    @staticmethod
    def _acquire(format_name: str, source: SourceSpec, adapter: SourceAdapter):
        receipt = source.receipt
        _reset_receipt(source)
        receipt.source_kind = ("configured_api" if format_name == "api_config" else
                               "api" if format_name == "api" else source.source_kind)
        receipt.trust_policy = ("operator_configured" if format_name == "api_config"
                                else source.trust_policy)
        receipt.declared_format = format_name
        try:
            with _ACQUISITION_SLOTS:
                if format_name in _FILE_FORMATS:
                    with TemporaryBytes() as budget, tempfile.TemporaryDirectory(prefix="nexusops-source-snapshot-") as temp_dir:
                        parser_source = _snapshot_file(format_name, source, temp_dir, budget)
                        record_count = 0
                        records = iter(adapter.iter_records(parser_source))
                        try:
                            for record in records:
                                _record_shape(record, max_depth=MAX_JSON_NESTING, max_bytes=MAX_RECORD_BYTES)
                                record_count += 1
                                receipt.record_count = record_count
                                yield record
                        finally:
                            close = getattr(records, "close", None)
                            if callable(close):
                                close()
                else:
                    record_count = 0
                    records = iter(adapter.iter_records(source))
                    try:
                        for record in records:
                            _record_shape(record, max_depth=MAX_JSON_NESTING, max_bytes=MAX_RECORD_BYTES)
                            record_count += 1
                            receipt.record_count = record_count
                            yield record
                    finally:
                        close = getattr(records, "close", None)
                        if callable(close):
                            close()
            if format_name in _API_FORMATS:
                options_receipt = source.options.get("source_receipt")
                if isinstance(options_receipt, dict):
                    receipt.bytes_processed = int(options_receipt.get("bytes", receipt.bytes_processed))
                    receipt.sha256 = options_receipt.get("sha256", receipt.sha256)
                    receipt.page_count = options_receipt.get("pages_completed_total")
                    receipt.checkpoint_status = options_receipt.get("status")
                    receipt.complete = options_receipt.get("status", "completed") == "completed"
                    receipt.detected_format = options_receipt.get("detected_format", receipt.detected_format)
                elif format_name == "api_config":
                    receipt.complete = receipt.complete and receipt.status == "completed"
                else:
                    receipt.complete = True
                if format_name == "api":
                    if receipt.detected_format is None:
                        receipt.detected_format = (
                            "json_array" if source.options.get("mode") == "array" else "jsonl"
                        )
                else:
                    receipt.detected_format = "json"
            else:
                receipt.complete = True
                if format_name not in _FILE_FORMATS:
                    receipt.detected_format = format_name
            receipt.status = "completed" if receipt.complete else "partial"
        except GeneratorExit:
            receipt.status = "cancelled"
            receipt.complete = False
            raise
        except Exception as error:
            source_receipt = source.options.get("source_receipt")
            underlying_status = source_receipt.get("status") if isinstance(source_receipt, dict) else receipt.status
            receipt.status = "partial" if underlying_status == "partial" else "failed"
            receipt.complete = False
            receipt.add_diagnostic(_sanitize_diagnostic(error))
            raise
        finally:
            receipt.completed_at = datetime.now(timezone.utc).isoformat()


def create_default_adapter_registry() -> SourceAdapterRegistry:
    """Create a fresh registry containing the built-in source adapters."""
    registry = SourceAdapterRegistry()
    registry.register(CSVSourceAdapter())
    registry.register(JSONSourceAdapter())
    registry.register(APISourceAdapter())
    registry.register(ConfiguredAPISourceAdapter())
    registry.register(XLSXSourceAdapter())
    registry.register(PDFSourceAdapter())
    return registry
