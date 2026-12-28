from io import BytesIO

import pytest

from tools.adapters.base import SourceReceipt, SourceSpec
from tools.adapters.registry import (
    SourceAdapterRegistry,
    create_default_adapter_registry,
)


def test_source_spec_always_has_an_acquisition_receipt():
    file_source = SourceSpec("example.csv")
    api_source = SourceSpec("https://example.test/items?private=value", source_kind="api")

    assert file_source.receipt.source_location == "example.csv"
    assert api_source.receipt.source_location == "https://example.test/items"
    assert isinstance(api_source.receipt, SourceReceipt)
    assert SourceSpec(api_source.uri, receipt=api_source.receipt).receipt is api_source.receipt


def test_default_registry_registers_all_builtin_adapters():
    registry = create_default_adapter_registry()

    assert registry.formats == (
        "csv", "json", "api", "api_config", "xlsx", "pdf"
    )
    assert registry.get_adapter("csv").format_name == "csv"
    assert registry.get_adapter("JSON").format_name == "json"
    assert registry.get_adapter("api").format_name == "api"
    assert registry.get_adapter("api_config").format_name == "api_config"
    assert registry.get_adapter("xlsx").format_name == "xlsx"
    assert registry.get_adapter("pdf").format_name == "pdf"


def test_default_registry_instances_are_independent():
    first = create_default_adapter_registry()
    second = create_default_adapter_registry()

    first.register(type("CustomAdapter", (), {
        "format_name": "custom",
        "iter_records": lambda self, source: iter(()),
    })())

    assert "custom" in first.formats
    assert "custom" not in second.formats


def test_registry_dispatches_csv_records_without_transforming_them(tmp_path):
    path = tmp_path / "source.csv"
    path.write_text("External_ID,Raw_Title\n001,Backend Developer\n", encoding="utf-8")

    records = list(
        create_default_adapter_registry().iter_records("csv", SourceSpec(str(path)))
    )

    assert records == [
        {"External_ID": "001", "Raw_Title": "Backend Developer"}
    ]


@pytest.mark.parametrize("size", [5, 11, 19, 20])
def test_file_source_budget_accepts_small_through_exact_inclusive_limit(tmp_path, size):
    path = tmp_path / f"source-{size}.csv"
    payload = (b"a\n" + b"x" * (size - 3) + b"\n")
    assert len(payload) == size
    path.write_bytes(payload)
    source = SourceSpec(str(path), max_bytes=20)

    assert list(create_default_adapter_registry().iter_records("csv", source)) == [
        {"a": "x" * (size - 3)}
    ]
    assert source.receipt.bytes_processed == size


def test_empty_file_fails_content_validation_without_violating_byte_budget(tmp_path):
    path = tmp_path / "empty.csv"
    path.write_bytes(b"")
    source = SourceSpec(str(path), max_bytes=20)

    with pytest.raises(ValueError, match="does not match detected content"):
        list(create_default_adapter_registry().iter_records("csv", source))

    assert source.receipt.bytes_processed == 0
    assert source.receipt.status == "failed"


def test_file_source_budget_rejects_one_byte_over_scaled_maximum(tmp_path):
    path = tmp_path / "source.csv"
    path.write_bytes(b"a\n" + b"x" * 18 + b"\n")
    source = SourceSpec(str(path), max_bytes=20)

    with pytest.raises(ValueError, match="configured 20-byte limit"):
        list(create_default_adapter_registry().iter_records("csv", source))


def test_registry_dispatches_json_records_with_adapter_options(tmp_path):
    path = tmp_path / "source.json"
    path.write_text('[{"id":1},{"id":2}]', encoding="utf-8")

    records = list(
        create_default_adapter_registry().iter_records(
            "json", SourceSpec(str(path), options={"mode": "array"})
        )
    )

    assert records == [{"id": 1}, {"id": 2}]


def test_file_receipt_hashes_the_immutable_snapshot_consumed_by_parser(tmp_path):
    import hashlib

    path = tmp_path / "source.csv"
    original = b"id,title\n1,Original\n"
    path.write_bytes(original)
    registry = create_default_adapter_registry()
    delegate = registry.get_adapter("csv")

    class MutatingAdapter:
        format_name = "csv"

        def iter_records(self, source):
            assert source.uri != str(path)
            path.write_bytes(b"id,title\n2,Replacement\n")
            return delegate.iter_records(source)

    registry.register(MutatingAdapter(), replace=True)
    source = SourceSpec(str(path))
    records = list(registry.iter_records("csv", source))

    assert records == [{"id": "1", "title": "Original"}]
    assert source.receipt.sha256 == hashlib.sha256(original).hexdigest()
    assert source.receipt.record_count == 1
    assert source.receipt.status == "completed"


def test_reused_source_receipt_clears_stale_evidence_before_retry(tmp_path):
    import hashlib

    path = tmp_path / "source.csv"
    path.write_text("id\n1\n", encoding="utf-8")
    source = SourceSpec(str(path))
    registry = create_default_adapter_registry()
    assert list(registry.iter_records("csv", source)) == [{"id": "1"}]
    assert source.receipt.sha256
    first_started = source.receipt.started_at

    path.write_text("id,id\n1,2\n", encoding="utf-8")
    with pytest.raises(ValueError):
        list(registry.iter_records("csv", source))

    assert source.receipt.status == "failed"
    assert source.receipt.sha256 != hashlib.sha256(b"id\n1\n").hexdigest()
    assert source.receipt.record_count == 0
    assert source.receipt.started_at != first_started
    assert source.receipt.diagnostics


def test_cancelled_file_acquisition_closes_parser_and_removes_snapshot(tmp_path, monkeypatch):
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    path = tmp_path / "source.csv"
    path.write_text("id\n1\n2\n", encoding="utf-8")
    source = SourceSpec(str(path))
    records = create_default_adapter_registry().iter_records("csv", source)

    assert next(records) == {"id": "1"}
    records.close()

    assert source.receipt.status == "cancelled"
    assert not list(tmp_path.glob("nexusops-source-snapshot-*"))


def test_registry_dispatches_api_adapter_without_making_a_request(monkeypatch):
    import tools.adapters.api_adapter as api_module

    calls = []

    def fake_urlopen(request, timeout, **kwargs):
        calls.append((request.full_url, timeout))
        return BytesIO(b'{"id":7}\n')

    monkeypatch.setattr(api_module, "urlopen", fake_urlopen)
    records = list(
        create_default_adapter_registry().iter_records(
            "api", SourceSpec("https://example.test/records")
        )
    )

    assert records == [{"id": 7}]
    assert calls == [("https://example.test/records", 30.0)]

def test_registry_rejects_duplicate_formats_unless_replace_is_explicit():
    registry = create_default_adapter_registry()
    original = registry.get_adapter("csv")

    class ReplacementAdapter:
        format_name = "csv"

        def iter_records(self, source):
            return iter(())

    replacement = ReplacementAdapter()
    with pytest.raises(ValueError, match="already registered"):
        registry.register(replacement)

    registry.register(replacement, replace=True)
    assert registry.get_adapter("csv") is replacement
    assert registry.get_adapter("csv") is not original


@pytest.mark.parametrize("format_name", ["", " ", None, 42])
def test_registry_rejects_invalid_format_names(format_name):
    registry = create_default_adapter_registry()

    with pytest.raises(ValueError, match="format_name"):
        registry.get_adapter(format_name)


def test_registry_reports_unknown_format_and_available_formats():
    registry = create_default_adapter_registry()

    with pytest.raises(
        KeyError, match="Available formats: csv, json, api, api_config, xlsx, pdf"
    ):
        registry.get_adapter("parquet")


def test_registry_rejects_incomplete_adapter():
    registry = SourceAdapterRegistry()

    class IncompleteAdapter:
        format_name = "broken"

    with pytest.raises(TypeError, match="iter_records"):
        registry.register(IncompleteAdapter())


def test_registry_requires_source_spec_before_dispatch():
    registry = create_default_adapter_registry()

    with pytest.raises(TypeError, match="SourceSpec"):
        registry.iter_records("csv", "records.csv")


def test_registry_rejects_empty_adapter_format_name():
    registry = SourceAdapterRegistry()

    class EmptyNameAdapter:
        format_name = " "

        def iter_records(self, source):
            return iter(())

    with pytest.raises(TypeError, match="format_name"):
        registry.register(EmptyNameAdapter())
