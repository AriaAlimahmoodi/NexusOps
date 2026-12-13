from __future__ import annotations

import hashlib
import json
import socket
import tracemalloc
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import pytest
from openpyxl import Workbook

from tools.adapters.base import MAX_RECORD_BYTES, SourceSpec
from tools.adapters.csv_adapter import CSVSourceError, MAX_CSV_COLUMNS
from tools.adapters.json_adapter import JSONSourceError, iter_json_records
from tools.adapters.pdf_adapter import PDFSourceError, PDFSourceAdapter
from tools.adapters.registry import create_default_adapter_registry
from tools.adapters.xlsx_adapter import XLSXSourceError, iter_xlsx_records
from tools.source_engine import safe_http
from tools.source_engine.safe_http import DestinationPolicy, DestinationPolicyError


def _resolver(*addresses):
    return lambda host, port, type: [
        (socket.AF_INET6 if ":" in address else socket.AF_INET,
         socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (address, port))
        for address in addresses
    ]


def test_source_spec_and_registry_produce_bounded_file_receipt(tmp_path):
    path = tmp_path / "facts.csv"
    payload = b"item,value\na,1\nb,2\n"
    path.write_bytes(payload)
    source = SourceSpec(str(path), source_name="facts.csv")

    records = list(create_default_adapter_registry().iter_records("csv", source))

    assert records == [{"item": "a", "value": "1"}, {"item": "b", "value": "2"}]
    receipt = source.receipt
    assert receipt.source_kind == "file"
    assert receipt.source_name == "facts.csv"
    assert receipt.source_location == "facts.csv"
    assert receipt.declared_format == "csv"
    assert receipt.detected_format == "csv"
    assert receipt.bytes_processed == len(payload)
    assert receipt.sha256 == hashlib.sha256(payload).hexdigest()
    assert receipt.record_count == 2
    assert receipt.status == "completed" and receipt.complete is True
    assert receipt.started_at and receipt.completed_at


def test_acquisition_receipt_redacts_url_credentials_and_query(tmp_path):
    source = SourceSpec("https://user:secret@example.test/a?token=hidden")
    assert source.receipt.source_location == "https://example.test/a"
    assert "secret" not in source.receipt.source_location
    assert "hidden" not in source.receipt.source_location


def test_file_acquisition_rejects_declared_format_mismatch_and_records_diagnostic(tmp_path):
    path = tmp_path / "payload.csv"
    path.write_text('[{"id":1}]', encoding="utf-8")
    source = SourceSpec(str(path))

    with pytest.raises(ValueError, match="does not match detected content"):
        list(create_default_adapter_registry().iter_records("csv", source))

    assert source.receipt.status == "failed"
    assert source.receipt.complete is False
    assert source.receipt.diagnostics


def test_file_acquisition_enforces_byte_limit_before_parser(tmp_path):
    path = tmp_path / "payload.jsonl"
    path.write_bytes(b'{"id":1}\n')
    source = SourceSpec(str(path), max_bytes=path.stat().st_size - 1)

    with pytest.raises(ValueError, match="configured .* limit"):
        list(create_default_adapter_registry().iter_records("json", source))

    assert source.receipt.bytes_processed == path.stat().st_size
    assert source.receipt.status == "failed"


@pytest.mark.parametrize("payload", [b"", b"\xff\xfe\xff", b"{\"id\":1\n"])
def test_invalid_or_empty_inputs_fail_with_bounded_receipt(tmp_path, payload):
    path = tmp_path / "records.jsonl"
    path.write_bytes(payload)
    source = SourceSpec(str(path))

    with pytest.raises((ValueError, UnicodeError)):
        list(create_default_adapter_registry().iter_records("json", source))

    assert source.receipt.status == "failed"
    assert len(source.receipt.diagnostics) <= 20
    assert all(len(item) <= 240 for item in source.receipt.diagnostics)


def test_jsonl_duplicate_keys_nesting_and_record_size_limits(tmp_path):
    path = tmp_path / "one.jsonl"
    path.write_text('{"a":1,"a":2}\n', encoding="utf-8")
    with pytest.raises(JSONSourceError, match="duplicate field"):
        list(iter_json_records(path))

    path.write_text('{"a":{"b":1}}\n', encoding="utf-8")
    with pytest.raises(JSONSourceError, match="nesting"):
        list(iter_json_records(path, max_nesting=1))

    path.write_text('{"a":"123456"}\n', encoding="utf-8")
    with pytest.raises(JSONSourceError, match="byte limit"):
        list(iter_json_records(path, max_record_bytes=8))

    path.write_text('{"a":1}\n', encoding="utf-8")
    assert list(iter_json_records(path, max_record_bytes=7)) == [{"a": 1}]


def test_json_array_exact_record_boundary_and_one_byte_over(tmp_path):
    path = tmp_path / "array.json"
    path.write_text('[{"a":1}]', encoding="utf-8")
    assert list(iter_json_records(path, mode="array", max_record_bytes=7)) == [{"a": 1}]
    with pytest.raises(JSONSourceError, match="byte limit"):
        list(iter_json_records(path, mode="array", max_record_bytes=6))


def test_json_parser_rejects_excessive_nesting_before_decoder_recursion(tmp_path):
    path = tmp_path / "nested.jsonl"
    path.write_text('{"x":' * 140 + "0" + "}" * 140, encoding="utf-8")
    with pytest.raises(JSONSourceError, match="nesting"):
        list(iter_json_records(path))


def test_csv_rejects_single_oversized_field_at_parser_boundary(tmp_path, monkeypatch):
    import tools.adapters.csv_adapter as csv_adapter
    path = tmp_path / "field.csv"
    path.write_text("value\n12345\n", encoding="utf-8")
    monkeypatch.setattr(csv_adapter, "MAX_CSV_FIELD_BYTES", 4)
    with pytest.raises(CSVSourceError, match="field larger than field limit"):
        list(csv_adapter.iter_csv_records(path))


def test_csv_column_bound_is_configured():
    assert MAX_CSV_COLUMNS == 16_384


def test_large_jsonl_stream_has_bounded_python_memory(tmp_path):
    path = tmp_path / "large.jsonl"
    with path.open("w", encoding="utf-8") as stream:
        for index in range(20_000):
            stream.write(json.dumps({"id": index, "domain": "unseen"}) + "\n")

    tracemalloc.start()
    count = sum(1 for _ in create_default_adapter_registry().iter_records("json", SourceSpec(str(path))))
    _, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    assert count == 20_000
    assert peak < 4 * 1024 * 1024


def test_xlsx_archive_expansion_limit_and_corrupt_archive(tmp_path, monkeypatch):
    valid = tmp_path / "valid.xlsx"
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["id", "value"])
    sheet.append(["a", 1])
    workbook.save(valid)
    assert list(iter_xlsx_records(valid)) == [{
        "id": "a", "value": 1, "__nexusops_source_row_number__": 2
    }]

    monkeypatch.setattr("tools.adapters.xlsx_adapter.MAX_XLSX_EXPANDED_BYTES", 20)
    with pytest.raises(XLSXSourceError, match="expanded content"):
        list(iter_xlsx_records(valid))

    broken = tmp_path / "broken.xlsx"
    broken.write_bytes(b"PK\x03\x04truncated")
    with pytest.raises(XLSXSourceError, match="corrupted or truncated"):
        list(iter_xlsx_records(broken))


def test_xlsx_expansion_ratio_limit(tmp_path):
    path = tmp_path / "ratio.xlsx"
    import tools.adapters.xlsx_adapter as xlsx_adapter
    xlsx_adapter.MAX_XLSX_MEMBER_RATIO = 10
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types>" + "x" * 10_000 + "</Types>")
        archive.writestr("xl/workbook.xml", "<workbook/>")
    with pytest.raises(XLSXSourceError, match="compression ratio"):
        list(iter_xlsx_records(path))


@pytest.mark.parametrize("url", [
    "http://api.example.test/items",
    "https://api.example.test:8443/items",
    "https://api.example.test:0/items",
    "https://user:pass@api.example.test/items",
    "https://api.example.test/items#fragment",
    "https://127.0.0.1/items",
])
def test_untrusted_destination_requires_allowlisted_https_standard_port(url):
    policy = DestinationPolicy(trust="untrusted", allowed_hosts=("api.example.test",), resolver=_resolver("8.8.8.8"))
    with pytest.raises(DestinationPolicyError):
        policy.resolve(url)


@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.1.2.3", "169.254.169.254", "192.168.1.20",
    "::1", "fe80::1", "fc00::1", "::ffff:127.0.0.1", "100.64.0.1",
    "0.0.0.0", "255.255.255.255", "224.0.0.1", "240.0.0.1",
    "2001:db8::1", "ff02::1", "::",
])
def test_untrusted_destination_blocks_private_reserved_and_mapped_addresses(address):
    policy = DestinationPolicy(trust="untrusted", allowed_hosts=("api.example.test",), resolver=_resolver(address))
    with pytest.raises(DestinationPolicyError, match="non-public"):
        policy.resolve("https://api.example.test/items")


def test_untrusted_destination_rejects_mixed_dns_answers():
    policy = DestinationPolicy(
        trust="untrusted", allowed_hosts=("api.example.test",),
        resolver=_resolver("8.8.8.8", "10.0.0.2"),
    )
    with pytest.raises(DestinationPolicyError, match="mixed"):
        policy.resolve("https://api.example.test/items")


def test_destination_host_allowlist_is_exact_and_checked_before_dns():
    calls = []
    policy = DestinationPolicy(
        trust="untrusted", allowed_hosts=("api.example.test",),
        resolver=lambda *args, **kwargs: calls.append(args) or _resolver("8.8.8.8")(*args, **kwargs),
    )
    with pytest.raises(DestinationPolicyError, match="not allowlisted"):
        policy.resolve("https://sub.api.example.test/items")
    assert calls == []


def test_validated_address_is_the_actual_connection_destination(monkeypatch):
    policy = DestinationPolicy(
        trust="untrusted", allowed_hosts=("api.example.test",), resolver=_resolver("8.8.8.8")
    )
    destination = policy.resolve("https://api.example.test/items")
    connected = []

    class FakeSocket:
        def close(self): pass

    monkeypatch.setattr(safe_http.socket, "create_connection", lambda address, *args: connected.append(address) or FakeSocket())
    connection = safe_http._PinnedHTTPConnection("api.example.test:443", destination, timeout=2)
    connection.connect()

    assert connected == [("8.8.8.8", 443)]
    connection.close()


def test_direct_api_adapter_enforces_destination_policy_before_transport(monkeypatch):
    monkeypatch.setattr(safe_http.socket, "getaddrinfo", _resolver("127.0.0.1"))
    source = SourceSpec(
        "https://api.example.test/items", source_kind="api",
        allowed_hosts=("api.example.test",), options={"mode": "array"},
    )
    with pytest.raises(DestinationPolicyError, match="non-public"):
        list(create_default_adapter_registry().iter_records("api", source))


def test_operator_configured_policy_pins_private_destination_without_user_override():
    policy = DestinationPolicy(trust="operator_configured", resolver=_resolver("10.0.0.8"))
    destination = policy.resolve("http://internal.example.test:8080/data")
    assert destination.address == "10.0.0.8"
    assert destination.port == 8080


def test_registry_bounds_concurrent_acquisitions(monkeypatch):
    import threading
    import time
    from tools.adapters.registry import SourceAdapterRegistry

    active = 0
    peak = 0
    lock = threading.Lock()
    semaphore = threading.BoundedSemaphore(2)
    monkeypatch.setattr("tools.adapters.registry._ACQUISITION_SLOTS", semaphore)

    class Adapter:
        format_name = "api"
        def iter_records(self, source):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            try:
                time.sleep(0.03)
                yield {"id": source.source_id}
            finally:
                with lock:
                    active -= 1

    registry = SourceAdapterRegistry()
    registry.register(Adapter())
    sources = [SourceSpec(f"https://api{i}.example.test/items", source_kind="api") for i in range(8)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda spec: list(registry.iter_records("api", spec)), sources))
    assert len(results) == 8
    assert peak == 2


def test_redirect_policy_blocks_cross_origin_and_allows_same_origin():
    handler = safe_http._SameOriginRedirectHandler()
    request = safe_http.Request("https://api.example.test/items")
    same = handler.redirect_request(request, None, 302, "Found", {}, "https://api.example.test/next")
    assert same.full_url == "https://api.example.test/next"
    with pytest.raises(DestinationPolicyError, match="original origin"):
        handler.redirect_request(request, None, 302, "Found", {}, "https://other.example.test/steal")
    with pytest.raises(DestinationPolicyError, match="original origin"):
        handler.redirect_request(request, None, 302, "Found", {}, "http://api.example.test/items")


def test_pdf_page_and_text_resource_limits_are_explicit(tmp_path):
    path = tmp_path / "options.pdf"
    path.write_bytes(b"not a parsed PDF; options validate first")
    with pytest.raises(ValueError, match="max_pages"):
        list(PDFSourceAdapter().iter_records(SourceSpec(str(path), options={"max_pages": 10_001})))
    with pytest.raises(ValueError, match="max_page_text_bytes"):
        list(PDFSourceAdapter().iter_records(SourceSpec(str(path), options={"max_page_text_bytes": MAX_RECORD_BYTES + 1})))


def test_finalized_upload_uses_one_reservation_and_preserves_receipt(monkeypatch):
    from tools.adapters import registry as module
    from tools.temporary_storage import usage
    import tools.temporary_storage as storage

    payload = b"item,value\na,1\nb,2\n"
    baseline = usage()
    monkeypatch.setattr(storage, "MAX_TEMPORARY_BYTES", baseline + len(payload))
    def unexpected_snapshot(*args):
        pytest.fail("Owned upload must not create another snapshot")
    monkeypatch.setattr(module, "_snapshot_file", unexpected_snapshot)
    with module.FinalizedUpload("csv", max_bytes=len(payload)) as upload:
        upload.write(payload)
        source = upload.finalize(source_name="facts.csv")
        with pytest.raises(RuntimeError):
            upload.write(b"x")
        assert list(module.create_default_adapter_registry().iter_finalized_upload(
            "csv", source, upload
        )) == [{"item": "a", "value": "1"}, {"item": "b", "value": "2"}]
        assert source.receipt.complete and source.receipt.sha256 == hashlib.sha256(payload).hexdigest()
        assert source.receipt.bytes_processed == len(payload)
        assert usage() == baseline + len(payload)
    assert usage() == baseline
    assert not Path(source.uri).exists()


def test_finalized_upload_rejects_mismatched_source_and_changed_content():
    from tools.adapters.registry import FinalizedUpload, create_default_adapter_registry
    import tools.temporary_storage as storage

    before = storage.usage()
    with FinalizedUpload("csv") as upload:
        upload.write(b"column\nvalue\n")
        source = upload.finalize()
        forged = SourceSpec(source.uri)
        registry = create_default_adapter_registry()
        with pytest.raises(ValueError, match="active finalized upload"):
            list(registry.iter_finalized_upload("csv", forged, upload))
        Path(source.uri).write_bytes(b"column\nother\n")
        with pytest.raises(ValueError, match="content changed"):
            list(registry.iter_finalized_upload("csv", source, upload))
        assert source.receipt.status == "failed" and not source.receipt.complete
    assert storage.usage() == before


def test_finalized_upload_cancellation_and_external_snapshot_are_distinct(monkeypatch, tmp_path):
    from tools.adapters import registry as module
    import tools.temporary_storage as storage

    payload = b"column\none\ntwo\n"
    before = storage.usage()
    snapshots = []
    original = module._snapshot_file
    def observed(*args):
        snapshots.append(args[1].uri)
        return original(*args)
    monkeypatch.setattr(module, "_snapshot_file", observed)
    external = tmp_path / "external.csv"
    external.write_bytes(payload)
    registry = module.create_default_adapter_registry()
    assert len(list(registry.iter_records("csv", SourceSpec(str(external))))) == 2
    assert snapshots == [str(external)]
    with module.FinalizedUpload("csv") as upload:
        upload.write(payload)
        source = upload.finalize()
        rows = registry.iter_finalized_upload("csv", source, upload)
        assert next(rows) == {"column": "one"}
        rows.close()
        assert source.receipt.status == "cancelled" and not source.receipt.complete
    assert snapshots == [str(external)]
    assert storage.usage() == before
