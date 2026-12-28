"""Configurable HTTP API source adapter.

Supports streaming JSONL/array responses, GET/POST, bounded retries, explicit
pagination, and JSON envelope extraction. It emits raw JSON objects only.
"""
from __future__ import annotations

import io
import hashlib
import json
import time
from collections.abc import Iterator, Mapping
from numbers import Real
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
from urllib.request import Request
from typing import Any

from tools.adapters.base import (
    MAX_JSON_NESTING,
    MAX_RECORD_BYTES,
    MAX_SOURCE_BYTES,
    SourceReceipt,
    SourceSpec,
)
from tools.adapters.json_adapter import (
    JSONSourceError,
    _unique_object,
    _iter_json_array,
    _iter_json_lines,
    _validate_depth,
)
from tools.source_engine.safe_http import DestinationPolicy, safe_urlopen


def urlopen(request, timeout, *, policy):
    """Compatibility seam for tests; all production calls use pinned transport."""
    return safe_urlopen(request, timeout=timeout, policy=policy)


class APISourceError(ValueError):
    """Raised when an HTTP API source cannot be read as raw records."""


class _ByteBudget:
    def __init__(self, limit: int = MAX_SOURCE_BYTES):
        self.limit = limit
        self.size = 0
        self.digest = hashlib.sha256()

    def consume(self, block: bytes) -> None:
        self.size += len(block)
        if self.size > self.limit:
            raise APISourceError(f"API response exceeds the configured {self.limit}-byte limit.")
        self.digest.update(block)

    def receipt(self) -> dict[str, Any]:
        return {"bytes": self.size, "sha256": self.digest.hexdigest()}


def _update_receipt(receipt: dict[str, Any] | SourceReceipt, budget: _ByteBudget,
                    *, complete: bool, page_count: int | None = None) -> None:
    values = budget.receipt()
    status = "completed" if complete else "partial"
    if isinstance(receipt, dict):
        receipt.update(values)
        receipt.update({"status": status})
        if page_count is not None:
            receipt["pages_completed_total"] = page_count
        return
    receipt.bytes_processed = values["bytes"]
    receipt.sha256 = values["sha256"]
    receipt.status = status
    receipt.complete = complete
    receipt.page_count = page_count


class _BoundedRawReader(io.RawIOBase):
    """Incrementally meter API response bytes while existing parsers consume them."""
    def __init__(self, response: Any, budget: _ByteBudget):
        self.response = response
        self.budget = budget

    def readable(self) -> bool:
        return True

    def readinto(self, buffer: Any) -> int:
        remaining = self.budget.limit - self.budget.size
        block = self.response.read(min(len(buffer), max(1, remaining + 1)))
        if not block:
            return 0
        self.budget.consume(block)
        buffer[:len(block)] = block
        return len(block)


class _JSONCursor:
    """Small-buffer cursor for extracting one JSON array from an envelope."""
    def __init__(self, stream: Any, chunk_size: int = 65536):
        self.stream = stream
        self.chunk_size = chunk_size
        self.max_record_bytes = MAX_RECORD_BYTES
        self.max_nesting = MAX_JSON_NESTING
        self.buffer = ""
        self.position = 0
        self.eof = False
        self.decoder = json.JSONDecoder(object_pairs_hook=_unique_object)

    def _fill(self) -> None:
        if self.position:
            self.buffer = self.buffer[self.position:]
            self.position = 0
        block = self.stream.read(self.chunk_size)
        if block:
            self.buffer += block
        else:
            self.eof = True

    def _peek(self) -> str:
        while self.position >= len(self.buffer) and not self.eof:
            self._fill()
        return self.buffer[self.position] if self.position < len(self.buffer) else ""

    def whitespace(self) -> None:
        while self._peek() and self._peek().isspace():
            self.position += 1

    def take(self, expected: str) -> None:
        self.whitespace()
        if self._peek() != expected:
            raise APISourceError(f"Invalid JSON API envelope; expected '{expected}'.")
        self.position += 1

    def decode(self) -> Any:
        self.whitespace()
        while True:
            try:
                start = self.position
                value, end = self.decoder.raw_decode(self.buffer, self.position)
                raw_value = self.buffer[start:end]
                _validate_depth(raw_value, self.max_nesting)
                if len(raw_value.encode("utf-8")) > self.max_record_bytes:
                    raise APISourceError(
                        f"API JSON value exceeds the {self.max_record_bytes}-byte record limit."
                    )
                self.position = end
                return value
            except json.JSONDecodeError as exc:
                if self.eof:
                    raise APISourceError(f"Invalid JSON API envelope: {exc.msg}.") from exc
                if len(self.buffer[self.position:].encode("utf-8")) > self.max_record_bytes:
                    raise APISourceError(
                        f"API JSON value exceeds the {self.max_record_bytes}-byte record limit."
                    ) from None
                self._fill()
            except RecursionError:
                raise APISourceError(
                    f"API JSON nesting exceeds the {self.max_nesting}-level limit."
                ) from None

    def skip_value(self) -> None:
        self.whitespace()
        first = self._peek()
        if not first:
            raise APISourceError("Invalid JSON API envelope; expected a value.")
        if first == "{":
            self.position += 1
            self.whitespace()
            if self._peek() == "}":
                self.position += 1
                return
            names = set()
            while True:
                key = self.decode()
                if not isinstance(key, str):
                    raise APISourceError("Invalid JSON API envelope object key.")
                if key in names:
                    raise APISourceError("JSON API object contains duplicate field names.")
                names.add(key)
                self.take(":")
                self.skip_value()
                self.whitespace()
                separator = self._peek()
                self.position += 1
                if separator == "}":
                    return
                if separator != ",":
                    raise APISourceError("Invalid JSON API envelope object separator.")
        if first == "[":
            self.position += 1
            self.whitespace()
            if self._peek() == "]":
                self.position += 1
                return
            while True:
                self.skip_value()
                self.whitespace()
                separator = self._peek()
                self.position += 1
                if separator == "]":
                    return
                if separator != ",":
                    raise APISourceError("Invalid JSON API array separator.")
        self.decode()

    def seek(self, path: list[str]) -> None:
        if not path:
            return
        self.whitespace()
        if self._peek() == "{":
            self.position += 1
            self.whitespace()
            if self._peek() == "}":
                raise APISourceError("Configured records_path does not exist.")
            while True:
                key = self.decode()
                if not isinstance(key, str):
                    raise APISourceError("Invalid JSON API envelope object key.")
                self.take(":")
                if key == path[0]:
                    self.seek(path[1:])
                    return
                self.skip_value()
                self.whitespace()
                separator = self._peek()
                self.position += 1
                if separator == "}":
                    raise APISourceError("Configured records_path does not exist.")
                if separator != ",":
                    raise APISourceError("Invalid JSON API envelope object separator.")
        elif self._peek() == "[" and path[0].isdigit():
            self.position += 1
            target = int(path[0])
            for index in range(target + 1):
                self.whitespace()
                if self._peek() in "]":
                    raise APISourceError("Configured records_path does not exist.")
                if index == target:
                    self.seek(path[1:])
                    return
                self.skip_value()
                self.whitespace()
                separator = self._peek()
                self.position += 1
                if separator != ",":
                    raise APISourceError("Configured records_path does not exist.")
        else:
            raise APISourceError("Configured records_path does not exist.")

    def records(self, path: str, *, object_values: bool = False) -> Iterator[dict[str, Any]]:
        target = path.split(".")
        found = False
        record_index = 0

        def walk(parts):
            nonlocal found, record_index
            self.whitespace()
            if parts == target:
                found = True
                self.take("{" if object_values else "[")
                self.whitespace()
                closing = "}" if object_values else "]"
                names = set()
                if self._peek() == closing:
                    self.position += 1
                    return
                while True:
                    if object_values:
                        key = self.decode()
                        if not isinstance(key, str):
                            raise APISourceError("API object_values keys must be strings.")
                        if key in names:
                            raise APISourceError("JSON API object contains duplicate field names.")
                        names.add(key)
                        self.take(":")
                    record_index += 1
                    record = self.decode()
                    if not isinstance(record, Mapping):
                        raise APISourceError(f"API record at envelope item {record_index} must be an object.")
                    yield dict(record)
                    self.whitespace()
                    separator = self._peek()
                    self.position += 1
                    if separator == closing:
                        return
                    if separator != ",":
                        raise APISourceError("Invalid JSON API records array separator.")
            elif parts != target[:len(parts)]:
                self.skip_value()
            elif self._peek() == "{":
                self.position += 1
                self.whitespace()
                if self._peek() == "}":
                    self.position += 1
                    return
                names = set()
                while True:
                    key = self.decode()
                    if not isinstance(key, str):
                        raise APISourceError("Invalid JSON API envelope object key.")
                    if key in names:
                        raise APISourceError("JSON API object contains duplicate field names.")
                    names.add(key)
                    self.take(":")
                    yield from walk(parts + [key])
                    self.whitespace()
                    separator = self._peek()
                    self.position += 1
                    if separator == "}":
                        return
                    if separator != ",":
                        raise APISourceError("Invalid JSON API envelope object separator.")
            elif self._peek() == "[":
                self.position += 1
                self.whitespace()
                if self._peek() == "]":
                    self.position += 1
                    return
                index = 0
                while True:
                    yield from walk(parts + [str(index)])
                    index += 1
                    self.whitespace()
                    separator = self._peek()
                    self.position += 1
                    if separator == "]":
                        return
                    if separator != ",":
                        raise APISourceError("Invalid JSON API array separator.")
            else:
                self.skip_value()

        yield from walk([])
        if not found:
            raise APISourceError("Configured records_path does not exist.")
        self.whitespace()
        if self._peek():
            raise APISourceError("Unexpected content after the JSON API response.")

    def value_at(self, path: str) -> Any:
        target = path.split(".")
        found = False
        selected = None

        def walk(parts):
            nonlocal found, selected
            self.whitespace()
            if parts == target:
                found = True
                selected = self.decode()
            elif parts != target[:len(parts)]:
                self.skip_value()
            elif self._peek() == "{":
                self.position += 1
                self.whitespace()
                if self._peek() == "}":
                    self.position += 1
                    return
                names = set()
                while True:
                    key = self.decode()
                    if not isinstance(key, str):
                        raise APISourceError("Invalid JSON API envelope object key.")
                    if key in names:
                        raise APISourceError("JSON API object contains duplicate field names.")
                    names.add(key)
                    self.take(":")
                    walk(parts + [key])
                    self.whitespace()
                    separator = self._peek()
                    self.position += 1
                    if separator == "}":
                        return
                    if separator != ",":
                        raise APISourceError("Invalid JSON API envelope object separator.")
            elif self._peek() == "[":
                self.position += 1
                self.whitespace()
                if self._peek() == "]":
                    self.position += 1
                    return
                index = 0
                while True:
                    walk(parts + [str(index)])
                    index += 1
                    self.whitespace()
                    separator = self._peek()
                    self.position += 1
                    if separator == "]":
                        return
                    if separator != ",":
                        raise APISourceError("Invalid JSON API array separator.")
            else:
                self.skip_value()

        walk([])
        if not found:
            raise APISourceError("Configured API response path does not exist.")
        self.whitespace()
        if self._peek():
            raise APISourceError("Unexpected content after the JSON API response.")
        return selected


class APISourceAdapter:
    """Read raw JSON objects from HTTP APIs with opt-in pagination and retries."""

    format_name = "api"
    _SUPPORTED_OPTIONS = frozenset({
        "headers", "timeout", "mode", "encoding", "chunk_size", "method",
        "body", "content_type", "retries", "retry_backoff_seconds",
        "retry_statuses", "retry_post", "pagination", "records_path",
        "source_receipt",
    })
    _DEFAULT_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})

    @staticmethod
    def _validate_url(uri: str) -> None:
        try:
            parsed = urlsplit(uri)
            _ = parsed.port
        except ValueError:
            raise ValueError("API source URI must be a valid HTTP(S) URL.") from None
        if (parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.fragment):
            raise ValueError(
                "API source URI must be an HTTP(S) URL without embedded credentials or fragments."
            )

    @staticmethod
    def _resolve_path(value: Any, path: str, option_name: str) -> Any:
        current = value
        for part in path.split("."):
            if isinstance(current, Mapping) and part in current:
                current = current[part]
            elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
                current = current[int(part)]
            else:
                raise APISourceError(
                    f"Configured {option_name} '{path}' does not exist."
                )
        return current

    @staticmethod
    def _same_origin(first: str, second: str) -> bool:
        a, b = urlsplit(first), urlsplit(second)
        return (
            a.scheme.lower(), a.hostname.lower() if a.hostname else None, a.port
        ) == (
            b.scheme.lower(), b.hostname.lower() if b.hostname else None, b.port
        )

    @staticmethod
    def _with_query_param(url: str, name: str, value: Any) -> str:
        parsed = urlsplit(url)
        query = [(k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k != name]
        query.append((name, str(value)))
        return urlunsplit((parsed.scheme, parsed.netloc, parsed.path, urlencode(query), parsed.fragment))

    def _request(
        self, url: str, *, method: str, headers: Mapping[str, str], body: Any,
        content_type: str, timeout: float, retries: int, backoff: float,
        retry_statuses: frozenset[int], retry_allowed: bool,
        policy: DestinationPolicy,
    ):
        payload = json.dumps(body).encode("utf-8") if method == "POST" else None
        request_headers = dict(headers)
        if method == "POST":
            request_headers.setdefault("Content-Type", content_type)
        attempts = retries + 1 if retry_allowed else 1
        for attempt in range(attempts):
            request = Request(url, data=payload, headers=request_headers, method=method)
            try:
                return urlopen(request, timeout=timeout, policy=policy)
            except HTTPError as exc:
                status = exc.code
                if exc.fp is not None:
                    exc.close()
                if status not in retry_statuses or attempt + 1 >= attempts:
                    raise APISourceError(f"API source returned HTTP status {status}.") from None
            except (URLError, TimeoutError, OSError) as exc:
                if attempt + 1 >= attempts:
                    raise APISourceError(
                        f"API source request failed ({type(exc).__name__})."
                    ) from None
            time.sleep(backoff * (2 ** attempt))
        raise APISourceError("API source request failed after retry attempts.")

    def _read_stream(
        self, response: Any, *, mode: str, encoding: str, chunk_size: int,
        budget: _ByteBudget, receipt: dict[str, Any] | SourceReceipt,
    ) -> Iterator[dict[str, Any]]:
        with response:
            buffered = io.BufferedReader(_BoundedRawReader(response, budget))
            object_sequence = False
            if mode == "auto":
                probe = buffered.peek(8192).lstrip()
                if probe.startswith(b"\xef\xbb\xbf"):
                    probe = probe[3:].lstrip()
                object_sequence = probe.startswith(b"{")
                mode = "array" if probe.startswith(b"[") else "jsonl"

            def set_format(detected: str) -> None:
                if isinstance(receipt, SourceReceipt):
                    receipt.detected_format = detected
                else:
                    receipt["detected_format"] = detected

            set_format("json_object" if object_sequence else
                       "json_array" if mode == "array" else "jsonl")
            with io.TextIOWrapper(buffered, encoding=encoding, newline="") as stream:
                try:
                    if object_sequence:
                        # A JSON object may span lines. Multiple objects must be
                        # separated by a newline, as in JSON Lines.
                        cursor = _JSONCursor(stream, chunk_size)
                        index = 0
                        while True:
                            cursor.whitespace()
                            if not cursor._peek():
                                break
                            if cursor._peek() != "{":
                                raise APISourceError("API JSON record must be an object.")
                            record = cursor.decode()
                            index += 1
                            if index > 1:
                                set_format("jsonl")
                            yield dict(record)
                            newline = False
                            while cursor._peek() and cursor._peek().isspace():
                                newline |= cursor._peek() in "\r\n"
                                cursor.position += 1
                            if cursor._peek() and not newline:
                                raise APISourceError("JSON Lines records must be separated by a newline.")
                    elif mode == "jsonl":
                        yield from _iter_json_lines(stream)
                    else:
                        yield from _iter_json_array(stream, chunk_size=chunk_size)
                except JSONSourceError as exc:
                    raise APISourceError(str(exc)) from exc
                except UnicodeError as exc:
                    raise APISourceError(
                        "API response could not be decoded with the configured encoding."
                    ) from exc

    def _read_page(
        self, response: Any, *, encoding: str, records_path: str,
        next_url_path: str | None, budget: _ByteBudget,
    ) -> tuple[list[dict[str, Any]], Any]:
        with response:
            with io.TextIOWrapper(io.BufferedReader(_BoundedRawReader(response, budget)), encoding=encoding, newline="") as stream:
                try:
                    document = json.load(stream, object_pairs_hook=_unique_object)
                except json.JSONDecodeError as exc:
                    raise APISourceError(f"Invalid JSON API envelope: {exc.msg}.") from exc
                except UnicodeError as exc:
                    raise APISourceError(
                        "API response could not be decoded with the configured encoding."
                    ) from exc
        records = self._resolve_path(document, records_path, "records_path")
        if not isinstance(records, list):
            raise APISourceError("The configured records_path must resolve to a JSON array.")
        output: list[dict[str, Any]] = []
        for index, record in enumerate(records, start=1):
            if not isinstance(record, Mapping):
                raise APISourceError(f"API record at envelope item {index} must be an object.")
            output.append(dict(record))
        next_url = (
            self._resolve_path(document, next_url_path, "next_url_path")
            if next_url_path else None
        )
        if next_url is not None and not isinstance(next_url, str):
            raise APISourceError("The configured next_url_path must resolve to a string or null.")
        return output, next_url

    def iter_records(self, source: SourceSpec) -> Iterator[dict[str, Any]]:
        if not isinstance(source, SourceSpec):
            raise TypeError("source must be a SourceSpec instance.")
        options = source.options
        budget = _ByteBudget(min(source.max_bytes, MAX_SOURCE_BYTES))
        receipt = options.get("source_receipt", source.receipt)
        if not isinstance(receipt, (dict, SourceReceipt)):
            raise ValueError("API source_receipt must be an acquisition receipt or dictionary.")
        unknown = set(options) - self._SUPPORTED_OPTIONS
        if unknown:
            raise ValueError(f"Unsupported API source option(s): {sorted(unknown)}.")
        self._validate_url(source.uri)
        policy = DestinationPolicy(
            trust=source.trust_policy,
            allowed_hosts=source.allowed_hosts,
        )

        headers = options.get("headers", {})
        if not isinstance(headers, Mapping):
            raise ValueError("API headers must be a mapping of strings.")
        request_headers = {"Accept": "application/x-ndjson, application/json"}
        for name, value in headers.items():
            if not isinstance(name, str) or not name.strip() or not isinstance(value, str):
                raise ValueError("API header names and values must be strings.")
            request_headers[name] = value

        timeout = options.get("timeout", 30)
        if isinstance(timeout, bool) or not isinstance(timeout, Real) or timeout <= 0:
            raise ValueError("API timeout must be a positive number.")
        mode = options.get("mode", "jsonl")
        if not isinstance(mode, str) or mode not in {"jsonl", "array", "auto"}:
            raise ValueError("API mode must be 'jsonl', 'array', or 'auto'.")
        encoding = options.get("encoding", "utf-8-sig")
        if not isinstance(encoding, str) or not encoding.strip():
            raise ValueError("API encoding must be a non-empty string.")
        chunk_size = options.get("chunk_size", 65536)
        if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size < 1:
            raise ValueError("API chunk_size must be a positive integer.")

        method = options.get("method", "GET")
        if not isinstance(method, str) or method not in {"GET", "POST"}:
            raise ValueError("API method must be 'GET' or 'POST'.")
        if method == "POST" and "body" not in options:
            raise ValueError("API POST requests require an explicit body option.")
        if method == "GET" and "body" in options:
            raise ValueError("API body is supported only with POST.")
        if method == "POST":
            try:
                json.dumps(options["body"])
            except (TypeError, ValueError) as exc:
                raise ValueError("API POST body must be JSON serializable.") from exc
        content_type = options.get("content_type", "application/json")
        if not isinstance(content_type, str) or not content_type.strip():
            raise ValueError("API content_type must be a non-empty string.")

        retries = options.get("retries", 0)
        if isinstance(retries, bool) or not isinstance(retries, int) or retries < 0:
            raise ValueError("API retries must be a non-negative integer.")
        backoff = options.get("retry_backoff_seconds", 0.5)
        if isinstance(backoff, bool) or not isinstance(backoff, Real) or backoff < 0:
            raise ValueError("API retry_backoff_seconds must be non-negative.")
        statuses = options.get("retry_statuses", self._DEFAULT_RETRY_STATUSES)
        if not isinstance(statuses, (list, tuple, set, frozenset)) or any(
            isinstance(code, bool) or not isinstance(code, int) or not 100 <= code <= 599
            for code in statuses
        ):
            raise ValueError("API retry_statuses must contain HTTP status integers.")
        statuses = frozenset(statuses)
        retry_post = options.get("retry_post", False)
        if not isinstance(retry_post, bool):
            raise ValueError("API retry_post must be a boolean.")

        records_path = options.get("records_path")
        if records_path is not None and (
            not isinstance(records_path, str) or not records_path.strip()
        ):
            raise ValueError("API records_path must be a non-empty dotted path.")
        pagination = options.get("pagination")
        if pagination is not None and not isinstance(pagination, Mapping):
            raise ValueError("API pagination must be a mapping.")
        page_config = dict(pagination or {})
        strategy = page_config.get("strategy")
        next_path = None
        if pagination is not None:
            if not records_path:
                raise ValueError("API pagination requires records_path.")
            if mode not in {"array", "auto"}:
                raise ValueError("API pagination and envelope extraction require mode='array'.")
            if strategy == "page":
                allowed = {"strategy", "page_param", "start_page", "max_pages",
                           "page_size_param", "page_size"}
                if set(page_config) - allowed:
                    raise ValueError("Unsupported API page-pagination options.")
                page_param = page_config.get("page_param", "page")
                start_page = page_config.get("start_page", 1)
                max_pages = page_config.get("max_pages", 100)
                size_param, page_size = page_config.get("page_size_param"), page_config.get("page_size")
                if not isinstance(page_param, str) or not page_param.strip():
                    raise ValueError("API pagination page_param must be a non-empty string.")
                if isinstance(start_page, bool) or not isinstance(start_page, int) or start_page < 0:
                    raise ValueError("API pagination start_page must be a non-negative integer.")
                if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
                    raise ValueError("API pagination max_pages must be a positive integer.")
                if (size_param is None) != (page_size is None):
                    raise ValueError("page_size_param and page_size must be configured together.")
                if size_param is not None and (
                    not isinstance(size_param, str) or not size_param.strip()
                    or isinstance(page_size, bool) or not isinstance(page_size, int) or page_size < 1
                ):
                    raise ValueError("API pagination page size settings are invalid.")
                if page_size is None:
                    raise ValueError("Page pagination requires page_size to detect the final page.")
            elif strategy == "next_url":
                allowed = {"strategy", "next_url_path", "max_pages"}
                if set(page_config) - allowed:
                    raise ValueError("Unsupported API next-URL pagination options.")
                next_path = page_config.get("next_url_path")
                max_pages = page_config.get("max_pages", 100)
                if not isinstance(next_path, str) or not next_path.strip():
                    raise ValueError("API next-URL pagination requires next_url_path.")
                if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
                    raise ValueError("API pagination max_pages must be a positive integer.")
            else:
                raise ValueError("API pagination strategy must be 'page' or 'next_url'.")
        elif records_path is not None:
            if mode not in {"array", "auto"}:
                raise ValueError("API records_path requires mode='array'.")
            if method == "POST" and not isinstance(options.get("body"), (Mapping, list)):
                raise ValueError("API POST body must be a JSON object or array.")

        retry_allowed = method == "GET" or retry_post
        if pagination is None:
            response = self._request(
                source.uri, method=method, headers=request_headers,
                body=options.get("body"), content_type=content_type,
                timeout=float(timeout), retries=retries,
                backoff=float(backoff), retry_statuses=statuses,
                retry_allowed=retry_allowed,
                policy=policy,
            )
            if records_path is not None:
                with response:
                    with io.TextIOWrapper(
                        io.BufferedReader(_BoundedRawReader(response, budget)), encoding=encoding, newline=""
                    ) as stream:
                        yield from _JSONCursor(stream, chunk_size).records(records_path)
            else:
                yield from self._read_stream(
                    response, mode=mode, encoding=encoding, chunk_size=chunk_size,
                    budget=budget, receipt=receipt,
                )
            _update_receipt(receipt, budget, complete=True, page_count=1)
            return

        if records_path is None:
            raise ValueError("API pagination requires records_path.")
        current_url = source.uri
        seen: set[str] = set()
        pages_completed = 0
        for page_index in range(max_pages):
            if strategy == "page":
                current_url = self._with_query_param(
                    source.uri, page_param, start_page + page_index
                )
                if size_param:
                    current_url = self._with_query_param(current_url, size_param, page_size)
            if current_url in seen:
                raise APISourceError("API pagination encountered a repeated page URL.")
            seen.add(current_url)
            response = self._request(
                current_url, method=method, headers=request_headers,
                body=options.get("body"), content_type=content_type,
                timeout=float(timeout), retries=retries,
                backoff=float(backoff), retry_statuses=statuses,
                retry_allowed=retry_allowed,
                policy=policy,
            )
            records, next_url = self._read_page(
                response, encoding=encoding, records_path=records_path,
                next_url_path=next_path, budget=budget,
            )
            pages_completed += 1
            yield from records
            if strategy == "page":
                if len(records) < page_size:
                    _update_receipt(receipt, budget, complete=True, page_count=pages_completed)
                    return
            else:
                if not next_url:
                    _update_receipt(receipt, budget, complete=True, page_count=pages_completed)
                    return
                resolved = urljoin(current_url, next_url)
                self._validate_url(resolved)
                if not self._same_origin(source.uri, resolved):
                    raise APISourceError(
                        "API pagination next URL must remain on the original origin."
                    )
                current_url = resolved
        _update_receipt(receipt, budget, complete=False, page_count=pages_completed)
        raise APISourceError(
            f"API pagination exceeded the configured max_pages limit ({max_pages})."
        )
