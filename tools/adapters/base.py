"""Shared contracts for source-neutral ingestion adapters.

Adapters read source records only. They do not assign canonical meaning,
normalize fields, validate dataset profiles, or publish documents.
"""
from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timezone
import os
from types import MappingProxyType
from typing import Any, Protocol, runtime_checkable
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4


RawRecord = Mapping[str, Any]
MAX_SOURCE_BYTES = 524_288_000
MAX_RECORD_BYTES = 16 * 1024 * 1024
MAX_JSON_NESTING = 128


def _safe_source_location(uri: str, kind: str) -> str:
    try:
        parsed = urlsplit(uri)
    except ValueError:
        parsed = None
    if kind == "file" and (parsed is None or parsed.scheme.lower() not in {"http", "https"}):
        from pathlib import Path
        return Path(uri).name[:200]
    try:
        parsed = parsed or urlsplit(uri)
        host = parsed.hostname or ""
        port = parsed.port
        netloc = host + (f":{port}" if port is not None else "")
        return urlunsplit((parsed.scheme.lower(), netloc, parsed.path[:512], "", ""))[:768]
    except ValueError:
        return "[invalid source location]"


@dataclass(slots=True)
class SourceReceipt:
    """Mutable acquisition evidence populated by adapter-registry dispatch."""

    source_id: str
    source_kind: str
    source_location: str
    trust_policy: str
    byte_limit: int
    source_name: str | None = None
    declared_format: str | None = None
    detected_format: str | None = None
    started_at: str | None = None
    completed_at: str | None = None
    bytes_processed: int = 0
    sha256: str | None = None
    record_count: int = 0
    page_count: int | None = None
    checkpoint_status: str | None = None
    status: str = "pending"
    complete: bool = False
    diagnostics: list[str] = field(default_factory=list)

    def add_diagnostic(self, message: str) -> None:
        if len(self.diagnostics) < 20:
            self.diagnostics.append(str(message)[:240])


class _DefaultSourceId:
    pass


_DEFAULT_SOURCE_ID = _DefaultSourceId()
_EMPTY_SOURCE_OPTIONS: Mapping[str, Any] = MappingProxyType({})


@dataclass(frozen=True, slots=True, init=False)
class SourceSpec:
    """Describe one source location and adapter-specific read options.

    The URI is intentionally opaque to the shared contract. A file adapter
    may interpret it as a local path, while a future API adapter may interpret
    it as an HTTP(S) endpoint or a configured source identifier.
    """

    uri: str
    options: Mapping[str, Any] = field(default_factory=dict)
    source_id: str = field(default_factory=lambda: uuid4().hex)
    source_kind: str = "file"
    source_name: str | None = None
    trust_policy: str = "untrusted"
    allowed_hosts: tuple[str, ...] = ()
    max_bytes: int = MAX_SOURCE_BYTES
    receipt: SourceReceipt

    def __init__(
        self, uri: str, options: Mapping[str, Any] = _EMPTY_SOURCE_OPTIONS,
        source_id: str | _DefaultSourceId = _DEFAULT_SOURCE_ID, source_kind: str = "file",
        source_name: str | None = None, trust_policy: str = "untrusted",
        allowed_hosts: tuple[str, ...] = (), max_bytes: int = MAX_SOURCE_BYTES,
        receipt: SourceReceipt | None = None,
    ) -> None:
        object.__setattr__(self, "uri", uri)
        object.__setattr__(self, "options", options)
        object.__setattr__(self, "source_id", uuid4().hex if source_id is _DEFAULT_SOURCE_ID else source_id)
        object.__setattr__(self, "source_kind", source_kind)
        object.__setattr__(self, "source_name", source_name)
        object.__setattr__(self, "trust_policy", trust_policy)
        object.__setattr__(self, "allowed_hosts", allowed_hosts)
        object.__setattr__(self, "max_bytes", max_bytes)
        if not isinstance(self.uri, str) or not self.uri.strip():
            raise ValueError("SourceSpec.uri must be a non-empty string.")
        if not isinstance(self.options, Mapping):
            raise ValueError("SourceSpec.options must be a mapping.")
        if not isinstance(self.source_id, str) or not self.source_id.strip():
            raise ValueError("SourceSpec.source_id must be a non-empty string.")
        if self.source_kind not in {"file", "api", "configured_api"}:
            raise ValueError("SourceSpec.source_kind must be file, api or configured_api.")
        if self.trust_policy not in {"untrusted", "operator_configured"}:
            raise ValueError("SourceSpec.trust_policy is not recognized.")
        if isinstance(self.max_bytes, bool) or not isinstance(self.max_bytes, int) or not 1 <= self.max_bytes <= MAX_SOURCE_BYTES:
            raise ValueError(f"SourceSpec.max_bytes must be between 1 and {MAX_SOURCE_BYTES}.")
        allowed_hosts = self.allowed_hosts
        if not allowed_hosts and self.trust_policy == "untrusted":
            allowed_hosts = tuple(
                host.strip() for host in os.environ.get("NEXUSOPS_INGEST_API_HOSTS", "").split(",")
                if host.strip()
            )
        if not isinstance(allowed_hosts, tuple) or any(not isinstance(host, str) for host in allowed_hosts):
            raise ValueError("SourceSpec.allowed_hosts must be a tuple of hostnames.")
        object.__setattr__(self, "allowed_hosts", allowed_hosts)

        copied_options = dict(self.options)
        for key in copied_options:
            if not isinstance(key, str) or not key.strip():
                raise ValueError("Source option names must be non-empty strings.")
        object.__setattr__(
            self, "options", MappingProxyType(copied_options)
        )
        if receipt is None:
            name = self.source_name
            effective_kind = self.source_kind
            try:
                uri_scheme = urlsplit(self.uri).scheme.lower()
            except ValueError:
                uri_scheme = ""
            if effective_kind == "file" and uri_scheme in {"http", "https"}:
                effective_kind = "api"
            if not name and effective_kind == "file":
                from pathlib import Path
                name = Path(self.uri).name
            elif not name and effective_kind == "api":
                name = urlsplit(self.uri).hostname
            receipt = SourceReceipt(
                source_id=self.source_id,
                source_kind=effective_kind,
                source_location=_safe_source_location(self.uri, effective_kind),
                trust_policy=self.trust_policy,
                byte_limit=self.max_bytes,
                source_name=(str(name).replace("\\", "/").rsplit("/", 1)[-1][:200] if name else None),
            )
        elif not isinstance(receipt, SourceReceipt):
            raise ValueError("SourceSpec.receipt must be a SourceReceipt.")
        object.__setattr__(self, "receipt", receipt)


@runtime_checkable
class SourceAdapter(Protocol):
    """Common streaming interface implemented by every source adapter."""

    format_name: str

    def iter_records(self, source: SourceSpec) -> Iterator[RawRecord]:
        """Yield raw source records without canonical transformation."""
        ...


def validate_source_adapter(adapter: Any) -> None:
    """Fail early when an adapter does not satisfy the shared contract."""
    format_name = getattr(adapter, "format_name", None)
    if not isinstance(format_name, str) or not format_name.strip():
        raise TypeError("Source adapter must define a non-empty format_name.")
    if not callable(getattr(adapter, "iter_records", None)):
        raise TypeError("Source adapter must implement iter_records(source).")
