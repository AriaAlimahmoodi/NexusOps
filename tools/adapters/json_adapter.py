"""Streaming JSON and JSON Lines source adapter.

Only JSON objects are emitted as raw records. No field mapping, type
normalization, canonical validation, or publication is performed here.
"""
from __future__ import annotations

import json
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any, TextIO

from tools.adapters.base import MAX_JSON_NESTING, MAX_RECORD_BYTES, SourceSpec


class JSONSourceError(ValueError):
    """Raised when a JSON source cannot be represented as raw records."""


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise JSONSourceError("JSON object contains duplicate field names.")
        value[key] = item
    return value


def _require_object(value: Any, *, location: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise JSONSourceError(
            f"JSON record at {location} must be an object, "
            f"not {type(value).__name__}."
        )
    return dict(value)


def _validate_depth(text: str, max_nesting: int) -> None:
    depth = 0
    quoted = False
    escaped = False
    for character in text:
        if quoted:
            if escaped:
                escaped = False
            elif character == "\\":
                escaped = True
            elif character == '"':
                quoted = False
        elif character == '"':
            quoted = True
        elif character in "[{":
            depth += 1
            if depth > max_nesting:
                raise JSONSourceError(f"JSON nesting exceeds the {max_nesting}-level limit.")
        elif character in "]}":
            depth = max(0, depth - 1)


def _iter_json_lines(
    stream: TextIO, *, max_record_bytes: int = MAX_RECORD_BYTES,
    max_nesting: int = MAX_JSON_NESTING,
) -> Iterator[dict[str, Any]]:
    line_number = 0
    while True:
        line = stream.readline(max_record_bytes + 2)
        if not line:
            return
        line_number += 1
        record_line = line.rstrip("\r\n")
        if len(record_line.encode("utf-8", errors="replace")) > max_record_bytes:
            raise JSONSourceError(
                f"JSON Lines record at line {line_number} exceeds the {max_record_bytes}-byte limit."
            )
        if not line.strip():
            continue
        _validate_depth(line, max_nesting)
        try:
            value = json.loads(line, object_pairs_hook=_unique_object)
        except (json.JSONDecodeError, RecursionError) as exc:
            raise JSONSourceError(
                f"Invalid JSON Lines record at line {line_number}: "
                f"{getattr(exc, 'msg', 'nesting is too deep')}."
            ) from exc
        yield _require_object(value, location=f"line {line_number}")


def _iter_json_array(
    stream: TextIO, *, chunk_size: int, max_record_bytes: int = MAX_RECORD_BYTES,
    max_nesting: int = MAX_JSON_NESTING,
) -> Iterator[dict[str, Any]]:
    decoder = json.JSONDecoder(object_pairs_hook=_unique_object)
    buffer = ""
    position = 0
    eof = False

    def read_more() -> None:
        nonlocal buffer, eof
        chunk = stream.read(chunk_size)
        if chunk:
            buffer += chunk
        else:
            eof = True

    def skip_whitespace() -> None:
        nonlocal buffer, position
        while True:
            while position < len(buffer) and buffer[position].isspace():
                position += 1
            if position < len(buffer) or eof:
                return
            buffer = ""
            position = 0
            read_more()

    def next_value() -> Any:
        nonlocal buffer, position
        while True:
            _validate_depth(buffer[position:], max_nesting)
            try:
                value, end = decoder.raw_decode(buffer, position)
                raw_size = len(buffer[position:end].encode("utf-8"))
                if raw_size > max_record_bytes:
                    raise JSONSourceError(
                        f"JSON array record exceeds the {max_record_bytes}-byte limit."
                    )
                position = end
                return value
            except json.JSONDecodeError as exc:
                if eof:
                    raise JSONSourceError(
                        f"Malformed JSON array near character {position}: {exc.msg}."
                    ) from exc
                # A value may simply be split across input chunks.
                if position:
                    buffer = buffer[position:]
                    position = 0
                if len(buffer.encode("utf-8")) > max_record_bytes:
                    raise JSONSourceError(
                        f"JSON array record exceeds the {max_record_bytes}-byte limit."
                    )
                read_more()
            except RecursionError:
                raise JSONSourceError(
                    f"JSON nesting exceeds the {max_nesting}-level limit."
                ) from None

    skip_whitespace()
    if position >= len(buffer):
        raise JSONSourceError("JSON array source is empty.")
    if buffer[position] != "[":
        raise JSONSourceError("JSON array mode requires a top-level array.")
    position += 1

    record_index = 0
    while True:
        skip_whitespace()
        if position >= len(buffer):
            raise JSONSourceError("Unexpected end of JSON array.")
        if buffer[position] == "]":
            if record_index:
                raise JSONSourceError("Trailing comma in JSON array.")
            position += 1
            skip_whitespace()
            if position < len(buffer):
                raise JSONSourceError("Unexpected content after JSON array.")
            if not eof:
                read_more()
                skip_whitespace()
                if position < len(buffer):
                    raise JSONSourceError("Unexpected content after JSON array.")
            return

        value = next_value()
        record_index += 1
        yield _require_object(value, location=f"array item {record_index}")

        skip_whitespace()
        if position >= len(buffer):
            raise JSONSourceError("Unexpected end of JSON array.")
        separator = buffer[position]
        position += 1
        if separator == ",":
            continue
        if separator == "]":
            skip_whitespace()
            if position < len(buffer):
                raise JSONSourceError("Unexpected content after JSON array.")
            if not eof:
                read_more()
                skip_whitespace()
                if position < len(buffer):
                    raise JSONSourceError("Unexpected content after JSON array.")
            return
        raise JSONSourceError(
            f"Expected ',' or ']' after array item {record_index}."
        )


def iter_json_records(
    path: str | Path,
    *,
    encoding: str = "utf-8-sig",
    mode: str = "jsonl",
    chunk_size: int = 65536,
    max_record_bytes: int = MAX_RECORD_BYTES,
    max_nesting: int = MAX_JSON_NESTING,
) -> Iterator[dict[str, Any]]:
    """Yield JSON object records incrementally from JSON Lines or a JSON array.

    JSON Lines mode reads one physical line at a time. Array mode incrementally
    decodes a top-level JSON array, retaining only the current input buffer and
    current record. Blank JSON Lines are skipped; non-object values are rejected.
    """
    source_path = Path(path)
    if not source_path.is_file():
        raise FileNotFoundError(f"JSON source does not exist: {source_path}")
    if not isinstance(encoding, str) or not encoding.strip():
        raise ValueError("encoding must be a non-empty string.")
    if not isinstance(mode, str) or mode not in {"jsonl", "array"}:
        raise ValueError("JSON mode must be 'jsonl' or 'array'.")
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size < 1:
        raise ValueError("chunk_size must be a positive integer.")
    if isinstance(max_record_bytes, bool) or not isinstance(max_record_bytes, int) or not 1 <= max_record_bytes <= MAX_RECORD_BYTES:
        raise ValueError(f"max_record_bytes must be between 1 and {MAX_RECORD_BYTES}.")
    if isinstance(max_nesting, bool) or not isinstance(max_nesting, int) or not 1 <= max_nesting <= MAX_JSON_NESTING:
        raise ValueError(f"max_nesting must be between 1 and {MAX_JSON_NESTING}.")

    with source_path.open("r", encoding=encoding, newline="") as stream:
        if mode == "jsonl":
            yield from _iter_json_lines(
                stream, max_record_bytes=max_record_bytes, max_nesting=max_nesting
            )
        else:
            yield from _iter_json_array(
                stream, chunk_size=chunk_size, max_record_bytes=max_record_bytes,
                max_nesting=max_nesting,
            )


class JSONSourceAdapter:
    """JSON implementation of the universal source adapter contract."""

    format_name = "json"
    _SUPPORTED_OPTIONS = frozenset({"encoding", "mode", "chunk_size", "max_record_bytes", "max_nesting"})

    def iter_records(self, source: SourceSpec) -> Iterator[dict[str, Any]]:
        if not isinstance(source, SourceSpec):
            raise TypeError("source must be a SourceSpec instance.")

        unknown = set(source.options) - self._SUPPORTED_OPTIONS
        if unknown:
            raise ValueError(
                f"Unsupported JSON source option(s): {sorted(unknown)}."
            )

        encoding = source.options.get("encoding", "utf-8-sig")
        mode = source.options.get("mode", "jsonl")
        chunk_size = source.options.get("chunk_size", 65536)
        max_record_bytes = source.options.get("max_record_bytes", MAX_RECORD_BYTES)
        max_nesting = source.options.get("max_nesting", MAX_JSON_NESTING)

        if not isinstance(encoding, str) or not encoding.strip():
            raise ValueError("JSON encoding must be a non-empty string.")
        if not isinstance(mode, str) or mode not in {"jsonl", "array"}:
            raise ValueError("JSON mode must be 'jsonl' or 'array'.")
        if (
            isinstance(chunk_size, bool)
            or not isinstance(chunk_size, int)
            or chunk_size < 1
        ):
            raise ValueError("JSON chunk_size must be a positive integer.")

        return iter_json_records(
            source.uri,
            encoding=encoding,
            mode=mode,
            chunk_size=chunk_size,
            max_record_bytes=max_record_bytes,
            max_nesting=max_nesting,
        )
