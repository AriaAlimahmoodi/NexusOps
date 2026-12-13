"""Adapter that exposes configured API acquisitions to the existing ingestion pipeline."""
from __future__ import annotations
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from tools.adapters.api_adapter import APISourceError
from tools.adapters.base import SourceSpec
from tools.source_engine import acquire_api_source, load_source_config
from tools.source_engine.raw_reader import iter_raw_api_records

class ConfiguredAPISourceAdapter:
    """Acquire a JSON API from a config file, then stream its preserved raw pages."""
    format_name = "api_config"
    _OPTIONS = {"output_root", "resume", "max_pages", "allow_partial", "source_receipt"}

    def iter_records(self, source: SourceSpec) -> Iterator[dict[str, Any]]:
        if not isinstance(source, SourceSpec):
            raise TypeError("source must be a SourceSpec instance.")
        unknown = set(source.options) - self._OPTIONS
        if unknown:
            raise ValueError(f"Unsupported configured API adapter option(s): {sorted(unknown)}.")
        for key in ("resume", "allow_partial"):
            if key in source.options and not isinstance(source.options[key], bool):
                raise ValueError(f"Configured API adapter option '{key}' must be boolean.")
        if "max_pages" in source.options:
            value = source.options["max_pages"]
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError("Configured API adapter max_pages must be a positive integer.")
        receipt_target = source.options.get("source_receipt", source.receipt)
        if not isinstance(receipt_target, (dict, type(source.receipt))):
            raise ValueError("Configured API source_receipt must be an acquisition receipt or dictionary.")
        config = load_source_config(source.uri)
        if config.get("storage", {}).get("preserve_raw_pages", True) is not True:
            raise ValueError("Configured API ingestion requires preserve_raw_pages=true.")
        result = acquire_api_source(
            config,
            output_root=source.options.get("output_root", "data/raw/api_sources"),
            resume=source.options.get("resume", True),
            max_pages=source.options.get("max_pages"),
            max_bytes=source.max_bytes,
        )
        if result["status"] != "completed" and not source.options.get("allow_partial", False):
            raise APISourceError("Configured API acquisition is partial; canonical ingestion is blocked.")
        page_dir = Path(result["raw_directory"]) / "pages"
        page_hashes = result.get("page_sha256", {})
        if isinstance(receipt_target, dict):
            receipt_target.update({
                "status": result["status"],
                "bytes": result.get("bytes_saved_total", 0),
                "sha256": result.get("content_sha256"),
                "pages_completed_total": result.get("pages_completed_total", 0),
                "records_saved_total": result.get("records_saved_total", 0),
                "page_sha256": page_hashes,
                "config_fingerprint": result.get("config_fingerprint"),
            })
        else:
            receipt_target.status = result["status"]
            receipt_target.complete = result["status"] == "completed"
            receipt_target.bytes_processed = result.get("bytes_saved_total", 0)
            receipt_target.page_count = result.get("pages_completed_total", 0)
            receipt_target.record_count = result.get("records_saved_total", 0)
            receipt_target.checkpoint_status = result["status"]
            receipt_target.sha256 = result.get("content_sha256")
            receipt_target.detected_format = "json"
        yield from iter_raw_api_records(
            page_dir.parent,
            config,
            allow_partial=source.options.get("allow_partial", False),
            verify_hashes=True,
            max_bytes=source.max_bytes,
        )
