from datetime import datetime, timezone
import hashlib
from fastapi.testclient import TestClient
import os
import tempfile
from pathlib import Path

import pytest

_TEST_STATE_DIR = tempfile.TemporaryDirectory(prefix="nexusops-ui-test-", dir=Path.cwd())
os.environ["NEXUSOPS_UI_STATE_FILE"] = str(Path(_TEST_STATE_DIR.name) / "state.sqlite3")


@pytest.fixture
def authenticated_client():
    from contextlib import ExitStack

    with ExitStack() as stack:
        def connect(app):
            token = app.state.intake_owners.provision()
            client = stack.enter_context(TestClient(app))
            client.headers.update({"Authorization": f"Bearer {token}"})
            return client

        yield connect


def test_intake_requires_authentication_and_drafts_are_owner_bound():
    from fastapi.testclient import TestClient
    from tools.persian_ui.app import create_app

    app = create_app()
    anonymous = TestClient(app)
    payload = b"program_id,course_id,term_status,skill_id,source_phrase\np1,c1,not_stated,python,Python\n"
    denied = anonymous.post("/api/gateway/intake?kind=csv", content=payload,
                            headers={"content-type": "application/octet-stream"})
    assert denied.status_code == 401

    owner_a = app.state.intake_owners.provision()
    owner_b = app.state.intake_owners.provision()
    client_a = TestClient(app, headers={"Authorization": f"Bearer {owner_a}"})
    client_b = TestClient(app, headers={"Authorization": f"Bearer {owner_b}"})
    accepted = client_a.post("/api/gateway/intake?kind=csv", content=payload,
                             headers={"content-type": "application/octet-stream"})
    assert accepted.status_code == 200
    body = {"draft_id": accepted.json()["draft_id"], "dataset_id": "course_skill_evidence",
            "title": "test", "skill_field": "skill_id", "course_field": "course_id"}
    assert client_b.post("/api/review", json=body).status_code == 404


def test_legacy_api_intake_uses_shared_adapter_and_preserves_receipt(monkeypatch, authenticated_client):
    import hashlib
    from io import BytesIO
    from tools.adapters import api_adapter
    from tools.persian_ui.app import create_app

    payload = b'{"data":{"items":[{"skill":"Python","course":"Intro"}]}}'
    monkeypatch.setenv("NEXUSOPS_INGEST_API_ADMIN_TOKEN", "test-admin")
    monkeypatch.setattr(api_adapter, "urlopen", lambda request, timeout, **kwargs: BytesIO(payload))
    client = authenticated_client(create_app())
    added = client.post("/api/gateway/api-hosts", json={"host": "api.example.test"},
                        headers={"X-NexusOps-Admin-Token": "test-admin"})
    assert added.status_code == 200
    response = client.post("/api/intake/source", json={
        "url": "https://api.example.test/records", "records_path": "data.items",
    })

    assert response.status_code == 200, response.text
    assert response.json()["columns"] == ["course", "skill"]
    assert response.json()["row_count"] == 1
    assert response.json()["source"]["sha256"] == hashlib.sha256(payload).hexdigest()


def test_record_spool_charges_actual_bytes_and_releases_on_close(monkeypatch):
    import tools.temporary_storage as temporary_storage

    spool = gateway.RecordSpool()
    before = temporary_storage.usage()
    spool.append({"small": "value"})
    charged = temporary_storage.usage()
    assert charged > before
    monkeypatch.setattr(temporary_storage, "MAX_TEMPORARY_BYTES", charged)
    with pytest.raises(ValueError, match="Temporary staging storage"):
        spool.append({"larger": "value" * 100})
    spool.close()
    assert temporary_storage.usage() == before


def test_temporary_sqlite_drafts_share_an_aggregate_byte_ceiling(tmp_path, monkeypatch):
    from tools.persian_ui import temporary_items

    store = temporary_items.TemporaryItems(tmp_path / "state.sqlite3", "draft")
    monkeypatch.setattr(temporary_items, "MAX_PERSISTED_TEMPORARY_BYTES", 40)
    store.put({"value": "x" * 20}, owner="owner-a")
    with pytest.raises(temporary_items.TemporaryStorageFull):
        temporary_items.TemporaryItems(tmp_path / "state.sqlite3", "review").put(
            {"value": "y" * 20}, owner="owner-b"
        )


def test_expired_sqlite_drafts_are_pruned_on_access(tmp_path, monkeypatch):
    import sqlite3
    from tools.persian_ui import temporary_items

    now = [1000]
    monkeypatch.setattr(temporary_items, "time", lambda: now[0])
    path = tmp_path / "state.sqlite3"
    store = temporary_items.TemporaryItems(path, "draft")
    token = store.put({"value": "temporary"}, owner="owner-a")
    now[0] += 1801

    with pytest.raises(KeyError):
        store.get(token, owner="owner-a")
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT COUNT(*) FROM temporary_items").fetchone()[0] == 0


def test_file_intake_caps_concurrent_uploads(monkeypatch, authenticated_client):
    from threading import BoundedSemaphore
    from tools.persian_ui import app as ui
    from tools.persian_ui.app import create_app

    monkeypatch.setattr(ui, "INTAKE_UPLOADS", BoundedSemaphore(1))
    assert ui.INTAKE_UPLOADS.acquire(blocking=False)
    try:
        client = authenticated_client(create_app())
        response = client.post("/api/gateway/intake?kind=csv", content=b"a\n1\n",
                               headers={"content-type": "application/octet-stream"})
    finally:
        ui.INTAKE_UPLOADS.release()

    assert response.status_code == 429

from tools.persian_ui import data_gateway as gateway


@pytest.mark.parametrize("dataset_id, row, mapping", [
    ("national_curriculum_catalog", {
        "program_id": "p1", "major": "CE", "study_level": "bachelor", "course_id": "c1",
        "course_name": "Networks", "course_category": "required", "credits": "3",
        "syllabus_text_fa": "متن", "source_document_sha256": "a" * 64,
    }, {key: key for key in ("program_id", "major", "study_level", "course_id", "course_name",
                             "course_category", "credits", "syllabus_text_fa", "source_document_sha256")}),
    ("national_curriculum_program_rules", {
        "record_type": "program_rule", "program_id": "p1", "degree_level": "phd",
        "fixed_course_catalog": "false", "source_document_sha256": "b" * 64,
    }, {key: key for key in ("record_type", "program_id", "degree_level", "fixed_course_catalog",
                             "source_document_sha256")}),
    ("course_skill_evidence", {
        "program_id": "p1", "course_id": "c1", "term_status": "not_stated",
        "skill_id": "python", "source_phrase": "Python programming",
    }, {key: key for key in ("program_id", "course_id", "term_status", "skill_id", "source_phrase")}),
    ("job_postings", {
        "posting_id": "j1", "job_field": "software", "activation_month": "2026-01",
        "skills": "python", "skill_count": "1",
    }, {key: key for key in ("posting_id", "job_field", "activation_month", "skills", "skill_count")}),
])
def test_registered_operational_contracts_review_to_server_resolved_alias(dataset_id, row, mapping):
    result = gateway.review_records(
        [row], dataset_id=dataset_id, field_mapping=mapping,
        source={"name": "fixture.csv", "sha256": "c" * 64},
        collection_batch="gateway-fixture-v1", classification="real",
    )
    assert result["status"] == "ready_for_review"
    assert result["destination_alias"] == gateway.SUPPORTED_DATASETS[dataset_id]
    assert result["records"][0]["data_classification"] == "real"
    assert result["records"][0]["collection_batch"] == "gateway-fixture-v1"


def test_ambiguous_headers_require_user_confirmation():
    result = gateway.infer_dataset_type(["program_id"])
    assert result["status"] == "ambiguous"
    assert result["dataset_type"] is None
    assert len(result["candidates"]) > 1


def test_unknown_mapping_is_rejected_without_records():
    with pytest.raises(ValueError, match="outside the registered contract"):
        gateway.review_records(
            [{"program_id": "p1"}], dataset_id="course_skill_evidence",
            field_mapping={"program_id": "unregistered_field"},
            source={"name": "bad.csv"}, collection_batch="batch", classification="real",
        )


def test_duplicate_submission_keys_remain_in_review():
    row = {"program_id": "p1", "course_id": "c1", "term_status": "not_stated",
           "skill_id": "python", "source_phrase": "Python"}
    result = gateway.review_records(
        [row, row], dataset_id="course_skill_evidence", field_mapping={key: key for key in row},
        source={"name": "duplicate.csv"}, collection_batch="batch", classification="real",
    )
    assert result["status"] == "failed"
    assert result["records"] == []
    assert any(issue["code"] == "DUPLICATE_REFERENCE_KEY" for issue in result["errors"])


def test_course_skill_evidence_requires_a_registered_catalog_reference():
    row = {"program_id": "missing", "course_id": "missing-course", "term_status": "not_stated",
           "skill_id": "python", "source_phrase": "Python"}
    reviewed = gateway.review_records(
        [row], dataset_id="course_skill_evidence", field_mapping={key: key for key in row},
        source={"name": "evidence.csv"}, collection_batch="batch", classification="real",
    )

    class Client:
        def search(self, **kwargs):
            return {"aggregations": {"course_refs": {"buckets": {
                key: {"doc_count": 0} for key in kwargs["aggregations"]["course_refs"]["filters"]["filters"]
            }}}}

    issues = gateway.reference_errors(Client(), reviewed)
    assert issues[0]["code"] == "UNRESOLVED_REFERENCE_KEY"


def test_student_outcomes_generic_upload_is_not_published_to_academic2():
    from scripts.publish_student_outcomes_iran_ce import academic_mapping

    required = {
        "record_id": "outcome-1", "person_id": "person-1", "record_type": "completed_course",
        "program_id": "ce-bsc", "degree": "bachelor", "data_classification": "synthetic",
        "collection_batch": "batch", "generator": "gateway-fixture", "generator_version": "1",
        "observed_on": "2026-01-01",
    }
    active_fields = academic_mapping()["properties"]
    required.update({field: "test" for field in active_fields if field.endswith("_provenance")})
    review = gateway.review_academic2_records(
        [required], field_mapping={field: field for field in required},
        source={"name": "outcomes.jsonl", "sha256": "a" * 64},
        collection_batch="batch", columns=list(required),
    )
    assert review["status"] == "contract_validated_blocked"
    assert review["destination_alias"] == "student_outcomes_synthetic_iran_ce"
    assert review["row_count"] == 1
    assert review["publication_blocked"]


def test_failed_readback_has_no_success_receipt(monkeypatch):
    row = {"program_id": "p1", "course_id": "c1", "term_status": "not_stated",
           "skill_id": "python", "source_phrase": "Python"}
    reviewed = gateway.review_records(
        [row], dataset_id="course_skill_evidence", field_mapping={key: key for key in row},
        source={"name": "evidence.csv", "sha256": "d" * 64},
        collection_batch="batch", classification="real",
    )

    class Indices:
        def get_alias(self, name):
            return {"course_skill_evidence_real__v_test": {"aliases": {name: {}}}}

    class Client:
        indices = Indices()

        def mget(self, **kwargs):
            return {"docs": [{"found": False}]}

    monkeypatch.setattr(gateway, "ingest_real_records", lambda *args, **kwargs: {
        "physical_index": "course_skill_evidence_real__v_test",
    }, raising=False)
    # publish_review imports the ingestion function inside its body.
    import tools.data_ingestion as ingestion
    monkeypatch.setattr(ingestion, "ingest_real_records", lambda *args, **kwargs: {
        "physical_index": "course_skill_evidence_real__v_test",
    })
    with pytest.raises(RuntimeError, match="readback verification"):
        gateway.publish_review(Client(), {
            **reviewed, "collection_batch": "batch",
            "retrieved_at": datetime.now(timezone.utc).isoformat(),
        })


def test_publisher_receipt_requires_alias_and_record_readback(monkeypatch):
    row = {"program_id": "p1", "course_id": "c1", "term_status": "not_stated",
           "skill_id": "python", "source_phrase": "Python"}
    reviewed = gateway.review_records(
        [row], dataset_id="course_skill_evidence", field_mapping={key: key for key in row},
        source={"name": "evidence.csv", "sha256": "e" * 64},
        collection_batch="batch", classification="real",
    )
    alias = gateway.SUPPORTED_DATASETS["course_skill_evidence"]
    backing = alias + "__v_verified"

    class Client:
        def __init__(self):
            self.stored = []
            self.indices = type("Indices", (), {"get_alias": lambda _, name: {
                backing: {"aliases": {name: {}}}
            }})()

        def mget(self, **kwargs):
            return {"docs": [{"found": True, "_index": backing, "_source": record}
                              for record in self.stored]}

    import tools.data_ingestion as ingestion

    def fake_ingest(client, dataset_id, records, manifest):
        client.stored.extend(records)
        return {"physical_index": backing}

    monkeypatch.setattr(ingestion, "ingest_real_records", fake_ingest)
    receipt = gateway.publish_review(Client(), {
        **reviewed, "collection_batch": "batch",
        "retrieved_at": datetime.now(timezone.utc).isoformat(),
    })
    assert receipt["status"] == "published"
    assert receipt["alias"] == alias
    assert receipt["backing_index"] == backing
    assert receipt["source_file"] == "evidence.csv"
    assert receipt["verified_record_count"] == 1


def test_intake_and_duplicate_approval_are_idempotently_rejected(monkeypatch, authenticated_client):
    from fastapi.testclient import TestClient
    from tools.persian_ui import app as ui

    class ClientContext:
        class Fake:
            def search(self, **kwargs):
                return {"aggregations": {"course_refs": {"buckets": {
                    key: {"doc_count": 1} for key in kwargs["aggregations"]["course_refs"]["filters"]["filters"]
                }}}}
        def __enter__(self): return self.Fake()
        def __exit__(self, *_): return False

    monkeypatch.setattr(gateway, "publish_review", lambda client, review, **kwargs: {
        "status": "published", "source_file": review["source"]["name"],
        "dataset_type": review["dataset_type"], "alias": review["destination_alias"],
        "backing_index": "course_skill_evidence_real__v_test",
        "verified_record_count": review["row_count"],
    })
    client = authenticated_client(ui.create_app(client_factory=ClientContext))
    payload = ("program_id,course_id,term_status,skill_id,source_phrase\n"
               "p1,c1,not_stated,python,Python programming\n").encode()
    intake = client.post("/api/gateway/intake?kind=csv&filename=evidence.csv",
                         content=payload, headers={"content-type": "application/octet-stream"})
    assert intake.status_code == 200
    reviewed = client.post("/api/gateway/review", json={
        "draft_id": intake.json()["draft_id"], "collection_batch": "app-test-v1",
    })
    assert reviewed.status_code == 200
    approval = {"review_id": reviewed.json()["review_id"],
                "artifact_digest": reviewed.json()["artifact_digest"], "approved": True}
    rejected = client.post("/api/gateway/publish", json={**approval, "artifact_digest": "0" * 64})
    assert rejected.status_code == 409
    first = client.post("/api/gateway/publish", json=approval)
    second = client.post("/api/gateway/publish", json=approval)
    assert first.status_code == 200
    assert first.json()["verified_record_count"] == 1
    assert second.status_code == 200
    assert second.json() == first.json()


def _tiny_pdf(text):
    from io import BytesIO
    from pypdf import PdfWriter
    from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

    writer = PdfWriter()
    page = writer.add_blank_page(width=612, height=792)
    font = DictionaryObject({
        NameObject("/Type"): NameObject("/Font"),
        NameObject("/Subtype"): NameObject("/Type1"),
        NameObject("/BaseFont"): NameObject("/Helvetica"),
    })
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font}),
    })
    content = DecodedStreamObject()
    segments = [line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
                for line in text.splitlines()]
    content.set_data(("BT /F1 12 Tf 50 700 Td (" + ") Tj T* (".join(segments) + ") Tj ET").encode())
    page[NameObject("/Contents")] = writer._add_object(content)
    output = BytesIO()
    writer.write(output)
    return output.getvalue()


@pytest.mark.parametrize("kind,payload", [
    ("csv", b"program_id,course_id,term_status,skill_id,source_phrase\np1,c1,not_stated,python,Python\n"),
    ("json", b'[{"program_id":"p1","course_id":"c1","term_status":"not_stated","skill_id":"python","source_phrase":"Python"}]'),
])
def test_gateway_file_adapters_dispatch_and_infer(kind, payload, authenticated_client):
    from fastapi.testclient import TestClient
    from tools.persian_ui.app import create_app

    response = authenticated_client(create_app()).post(
        f"/api/gateway/intake?kind={kind}&filename=source.{kind}", content=payload,
        headers={"content-type": "application/octet-stream"},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["actual_format"] == kind
    assert result["dataset_type"] == "course_skill_evidence"
    assert result["destination_alias"] == gateway.SUPPORTED_DATASETS["course_skill_evidence"]


def test_gateway_xlsx_and_pdf_existing_adapters_and_extraction(authenticated_client):
    from io import BytesIO
    from openpyxl import Workbook
    from fastapi.testclient import TestClient
    from tools.persian_ui.app import create_app

    workbook = Workbook()
    sheet = workbook.active
    fields = ["program_id", "course_id", "term_status", "skill_id", "source_phrase"]
    sheet.append(fields)
    sheet.append(["p1", "c1", "not_stated", "python", "Python"])
    xlsx = BytesIO()
    workbook.save(xlsx)
    client = authenticated_client(create_app())
    excel = client.post("/api/gateway/intake?kind=xlsx&filename=source.xlsx", content=xlsx.getvalue(),
                        headers={"content-type": "application/octet-stream"})
    assert excel.status_code == 200 and excel.json()["actual_format"] == "xlsx"
    assert excel.json()["dataset_type"] == "course_skill_evidence"

    pdf = _tiny_pdf("program_id: p1\ncourse_id: c1\nterm_status: not_stated\nskill_id: python\nsource_phrase: Python")
    response = client.post("/api/gateway/intake?kind=pdf&filename=source.pdf", content=pdf,
                           headers={"content-type": "application/octet-stream"})
    assert response.status_code == 200, response.text
    assert response.json()["actual_format"] == "pdf"
    assert response.json()["dataset_type"] == "course_skill_evidence"
    assert not response.json()["extraction_errors"]

    bad_pdf = _tiny_pdf("Unrecognized prose without labeled fields")
    invalid = client.post("/api/gateway/intake?kind=pdf&filename=unknown.pdf", content=bad_pdf,
                          headers={"content-type": "application/octet-stream"})
    assert invalid.status_code == 200
    review = client.post("/api/gateway/review", json={"draft_id": invalid.json()["draft_id"],
                                                       "collection_batch": "pdf-test"})
    assert review.json()["status"] in {"unknown", "ambiguous"}
    assert review.json()["publication_blocked"]


def test_gateway_exact_shared_byte_limit_and_one_byte_over(monkeypatch, authenticated_client):
    from fastapi.testclient import TestClient
    from tools.persian_ui import app as ui

    monkeypatch.setattr(gateway, "MAX_UPLOAD_BYTES", 10)
    client = authenticated_client(ui.create_app())
    exact = client.post("/api/gateway/intake?kind=csv&filename=exact.csv", content=b"a\n12345678",
                        headers={"content-type": "application/octet-stream"})
    over = client.post("/api/gateway/intake?kind=csv&filename=over.csv", content=b"a\n123456789",
                       headers={"content-type": "application/octet-stream"})
    assert exact.status_code == 200
    assert over.status_code == 413
    monkeypatch.setattr(gateway, "MAX_UPLOAD_BYTES", 524288000)
    gateway.enforce_byte_budget(524288000)
    with pytest.raises(ValueError, match="524288000-byte limit"):
        gateway.enforce_byte_budget(524288001)


def test_empty_file_is_in_range_but_has_no_publishable_records(authenticated_client):
    from fastapi.testclient import TestClient
    from tools.persian_ui.app import create_app

    response = authenticated_client(create_app()).post("/api/gateway/intake?kind=csv&filename=empty.csv", content=b"",
                                             headers={"content-type": "application/octet-stream"})
    assert response.status_code == 422
    assert "رکورد قابل انتشار ندارد" in response.json()["detail"]


def test_gateway_ambiguous_route_keeps_exact_contract_gaps_blocked(authenticated_client):
    from fastapi.testclient import TestClient
    from tools.persian_ui.app import create_app

    client = authenticated_client(create_app())
    upload = client.post("/api/gateway/intake?kind=csv&filename=partial.csv", content=b"program_id\np1\n",
                         headers={"content-type": "application/octet-stream"})
    assert upload.status_code == 200
    assert upload.json()["inference_status"] == "ambiguous"
    review = client.post("/api/gateway/review", json={"draft_id": upload.json()["draft_id"],
                                                       "collection_batch": "ambiguous-test"})
    assert review.json()["publication_blocked"]
    assert len(review.json()["diagnostics"]) > 1
    assert all("missing_fields" in item and "conflicting_fields" in item
               for item in review.json()["diagnostics"])


def test_student_outcome_gateway_uses_active_academic2_mapping_and_blocks_generic_publish(authenticated_client):
    from contextlib import AbstractContextManager
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from tools.persian_ui.app import create_app

    class ClientContext(AbstractContextManager):
        def __enter__(self):
            alias = "student_outcomes_synthetic_iran_ce"
            client = SimpleNamespace(indices=SimpleNamespace(get_alias=lambda name: {
                alias + "__v_active": {"aliases": {name: {}}}
            }))
            return client
        def __exit__(self, *_): return False

    row = {
        "record_id": "outcome-1", "person_id": "person-1", "record_type": "completed_course",
        "program_id": "ce-bsc", "degree": "bachelor", "data_classification": "synthetic",
        "collection_batch": "outcomes-batch", "generator": "fixture", "generator_version": "1",
        "observed_on": "2026-01-01",
    }
    payload = __import__("json").dumps([row]).encode()
    client = authenticated_client(create_app(client_factory=ClientContext))
    upload = client.post("/api/gateway/intake?kind=json&filename=outcomes.json", content=payload,
                         headers={"content-type": "application/octet-stream"})
    assert upload.status_code == 200, upload.text
    assert upload.json()["dataset_type"] == "student_outcomes_synthetic_iran_ce"
    review = client.post("/api/gateway/review", json={"draft_id": upload.json()["draft_id"],
                                                       "collection_batch": "outcomes-batch"})
    assert review.status_code == 200
    assert review.json()["status"] == "contract_validated_blocked"
    assert review.json()["backing_index"] == "student_outcomes_synthetic_iran_ce__v_active"
    assert review.json()["publication_blocked"]
    assert "review_id" not in review.json()


def test_gateway_api_adapter_detects_json_and_enforces_shared_response_budget(monkeypatch, tmp_path, authenticated_client):
    from io import BytesIO
    from fastapi.testclient import TestClient
    from tools.adapters import api_adapter
    from tools.persian_ui.app import create_app

    class Response(BytesIO):
        def __enter__(self): return self
        def __exit__(self, *_): self.close()

    monkeypatch.setenv("NEXUSOPS_UI_STATE_FILE", str(tmp_path / "ui.sqlite3"))
    monkeypatch.setenv("NEXUSOPS_INGEST_API_HOSTS", "api.example.test")
    monkeypatch.setattr(api_adapter, "MAX_SOURCE_BYTES", 9)
    payload = b'[{"a":1}]'
    monkeypatch.setattr(api_adapter, "urlopen", lambda *args, **kwargs: Response(payload))
    client = authenticated_client(create_app())
    exact = client.post("/api/gateway/source", json={"url": "https://api.example.test/items?token=hidden"})
    assert exact.status_code == 200, exact.text
    assert exact.json()["actual_format"] == "json"
    assert exact.json()["row_count"] == 1
    assert exact.json()["source"]["detected_format"] == "json_array"
    assert exact.json()["source"]["url"] == "https://api.example.test/items"
    assert "hidden" not in exact.text
    monkeypatch.setattr(api_adapter, "urlopen", lambda *args, **kwargs: Response(payload + b" "))
    over = client.post("/api/gateway/source", json={"url": "https://api.example.test/items"})
    assert over.status_code == 413


def test_gateway_api_envelope_streams_more_than_10000_records(monkeypatch, tmp_path, authenticated_client):
    import json
    from io import BytesIO
    from fastapi.testclient import TestClient
    from tools.adapters import api_adapter
    from tools.persian_ui.app import create_app

    class Response(BytesIO):
        def __enter__(self): return self
        def __exit__(self, *_): self.close()

    monkeypatch.setenv("NEXUSOPS_UI_STATE_FILE", str(tmp_path / "ui.sqlite3"))
    monkeypatch.setenv("NEXUSOPS_INGEST_API_HOSTS", "api.example.test")
    body = (b'{"data":{"items":[' + b",".join(
        json.dumps({"row_id": number}, separators=(",", ":")).encode()
        for number in range(10_001)
    ) + b"]}}")
    monkeypatch.setattr(api_adapter, "urlopen", lambda *args, **kwargs: Response(body))
    monkeypatch.setattr(api_adapter, "MAX_SOURCE_BYTES", 524288000)
    response = authenticated_client(create_app()).post(
        "/api/gateway/source", json={"url": "https://api.example.test/items", "records_path": "data.items"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["row_count"] == 10_001


def test_api_hosts_are_registered_in_ui_and_persist_without_compose_changes(tmp_path, monkeypatch, authenticated_client):
    from io import BytesIO
    from fastapi.testclient import TestClient
    from tools.adapters import api_adapter
    from tools.persian_ui.app import create_app

    class Response(BytesIO):
        def __enter__(self): return self
        def __exit__(self, *_): self.close()

    monkeypatch.setenv("NEXUSOPS_UI_STATE_FILE", str(tmp_path / "ui.sqlite3"))
    monkeypatch.setenv("NEXUSOPS_INGEST_API_ADMIN_TOKEN", "test-admin-secret")
    monkeypatch.delenv("NEXUSOPS_INGEST_API_HOSTS", raising=False)
    monkeypatch.setattr(api_adapter, "urlopen", lambda *args, **kwargs: Response(b'[{"id":1}]'))

    client = authenticated_client(create_app())
    url = "https://api.new-source.example/items"
    assert client.post("/api/gateway/source", json={"url": url}).status_code == 422

    denied = client.post("/api/gateway/api-hosts", json={"host": "api.new-source.example"})
    assert denied.status_code == 403
    added = client.post("/api/gateway/api-hosts", json={"host": "API.New-Source.Example."},
                        headers={"X-NexusOps-Admin-Token": "test-admin-secret"})
    assert added.status_code == 200
    assert added.json()["host"] == "api.new-source.example"
    assert client.post("/api/gateway/source", json={"url": url}).status_code == 200

    restarted_client = authenticated_client(create_app())
    assert restarted_client.get("/api/gateway/api-hosts").json()["hosts"] == ["api.new-source.example"]
    removed = restarted_client.delete("/api/gateway/api-hosts/api.new-source.example",
                                      headers={"X-NexusOps-Admin-Token": "test-admin-secret"})
    assert removed.status_code == 200
    assert removed.json()["hosts"] == []


@pytest.mark.parametrize("host", ["127.0.0.1", "localhost", "files.example.local", "https://example.com/path"])
def test_api_host_registry_rejects_non_public_or_malformed_hostnames(tmp_path, host):
    from tools.persian_ui.api_hosts import ApiHostRegistry

    registry = ApiHostRegistry(tmp_path / "hosts.sqlite3")
    with pytest.raises(ValueError):
        registry.add(host)


def test_gateway_100k_synthetic_market_upload_reviews_and_publishes_to_fake_target(monkeypatch, authenticated_client):
    import csv
    import io
    from contextlib import AbstractContextManager
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from tools.persian_ui import app as ui
    from tools.persian_ui.synthetic_postings import IRAN_CE_POSTINGS_ID, _document_id

    posting = {
        "posting_id": "seed", "posting_title": "Developer", "job_field": "Software",
        "country": "IR", "raw_skill_labels": '["Python","پایتون"]',
        "skills": '["Python","پایتون"]', "skill_count": "2", "activation_month": "2020-12",
        "time_granularity": "month", "data_classification": "synthetic", "collection_batch": "pilot",
        "source": "scenario", "generator": "fixture", "generation_version": "1",
        "observed_at": "2026-12-10T00:00:00Z", "published_at": "2020-12-20",
        "valid_from": "2020-12-20", "valid_until": "2021-01-03",
    }

    text = io.StringIO(newline="")
    writer = csv.DictWriter(text, fieldnames=list(posting))
    writer.writeheader()
    for number in range(100_000):
        writer.writerow({**posting, "posting_id": f"gateway-{number}"})
    stored = {}
    backing = IRAN_CE_POSTINGS_ID + "__test"

    class FakeClient:
        def __init__(self):
            self.indices = SimpleNamespace(get_alias=lambda name: {
                backing: {"aliases": {name: {}}}
            })

        def count(self, index):
            return {"count": len(stored)}

        def mget(self, index, ids):
            return {"docs": [{"_id": item, "_index": backing, "found": item in stored,
                              "_source": stored.get(item)} for item in ids]}

    class ClientContext(AbstractContextManager):
        def __enter__(self): return FakeClient()
        def __exit__(self, *_): return False

    def fake_publish(client, dataset_id, document):
        assert dataset_id == IRAN_CE_POSTINGS_ID
        for row in document["data"]["stage"].records():
            stored[_document_id(row)] = row

    monkeypatch.setattr(ui.synthetic_postings, "publish_postings", fake_publish)
    client = authenticated_client(ui.create_app(client_factory=ClientContext))
    intake = client.post("/api/gateway/intake?kind=csv&filename=market.csv",
                         content=text.getvalue().encode(),
                         headers={"content-type": "application/octet-stream"})
    assert intake.status_code == 200, intake.text
    assert intake.json()["row_count"] == 100_000
    assert intake.json()["dataset_type"] == IRAN_CE_POSTINGS_ID
    review = client.post("/api/gateway/review", json={"draft_id": intake.json()["draft_id"],
                                                       "collection_batch": "pilot"})
    assert review.status_code == 200, review.text
    assert review.json()["status"] == "ready_for_review"
    receipt = client.post("/api/gateway/publish", json={"review_id": review.json()["review_id"], "artifact_digest": review.json()["artifact_digest"],
                                                         "approved": True})
    assert receipt.status_code == 200, receipt.text
    assert receipt.json()["verified_record_count"] == 100_000


def test_upload_and_parsed_spool_share_temporary_budget(monkeypatch, authenticated_client):
    import tools.temporary_storage as temporary_storage
    from tools.persian_ui.app import create_app

    payload = b"column\nvalue\n"
    client = authenticated_client(create_app())
    before = temporary_storage.usage()
    monkeypatch.setattr(temporary_storage, "MAX_TEMPORARY_BYTES", before + len(payload))
    rejected = client.post("/api/gateway/intake?kind=csv", content=payload,
                           headers={"content-type": "application/octet-stream"})
    assert rejected.status_code == 422
    assert "Temporary staging storage is full" in rejected.json()["detail"]
    assert temporary_storage.usage() == before


def test_gateway_upload_avoids_duplicate_snapshot_under_scaled_quota(monkeypatch, authenticated_client):
    import tools.temporary_storage as storage
    from tools.adapters import registry
    from tools.persian_ui.app import create_app
    # Whitespace is part of the source bytes but not the parsed records.
    payload = b'[{"id":1}' + b" " * 4096 + b']'
    before = storage.usage()
    monkeypatch.setattr(storage, "MAX_TEMPORARY_BYTES", before + len(payload) + 128)
    def unexpected_snapshot(*args):
        pytest.fail("Gateway upload took external snapshot path")
    monkeypatch.setattr(registry, "_snapshot_file", unexpected_snapshot)
    client = authenticated_client(create_app())
    response = client.post("/api/gateway/intake?kind=json", content=payload,
                           headers={"content-type": "application/octet-stream"})
    assert response.status_code == 200, response.text
    assert response.json()["row_count"] == 1
    assert response.json()["source"]["sha256"] == hashlib.sha256(payload).hexdigest()


def test_legacy_upload_avoids_duplicate_snapshot(monkeypatch, authenticated_client):
    from tools.adapters import registry
    from tools.persian_ui.app import create_app
    def unexpected_snapshot(*args):
        pytest.fail("Legacy upload took external snapshot path")
    monkeypatch.setattr(registry, "_snapshot_file", unexpected_snapshot)
    client = authenticated_client(create_app())
    response = client.post("/api/intake/file?kind=csv", content=b"column\nvalue\n",
                           headers={"content-type": "application/octet-stream"})
    assert response.status_code == 200, response.text
    assert response.json()["row_count"] == 1


def test_gateway_discovers_unseen_nested_schema_without_publication(authenticated_client):
    from tools.persian_ui.app import create_app

    def no_database():
        pytest.fail("Schema discovery must not access Elasticsearch")

    client = authenticated_client(create_app(client_factory=no_database))
    payload = b'[{"station_code":"001","measurements":[{"temp_c":21.5}]},{"station_code":"002","measurements":[{"temp_c":null}]}]'
    uploaded = client.post("/api/gateway/intake?kind=json", content=payload,
                           headers={"content-type": "application/octet-stream"})
    assert uploaded.status_code == 200, uploaded.text
    result = uploaded.json()
    discovery = result["schema_discovery"]
    assert discovery["physical_schema"]["complete"]
    assert discovery["physical_schema"]["row_count"] == 2
    assert any(f["path"] == [{"field": "measurements"}, {"items": True}, {"field": "temp_c"}]
               and f["null_occurrences"] == 1 for f in discovery["physical_schema"]["fields"])
    assert discovery["contract_proposals"]["selected_dataset"] is None
    assert not discovery["contract_proposals"]["publication_authorized"]
    assert result["dataset_type"] is None
    review = client.post("/api/gateway/review", json={"draft_id": result["draft_id"],
                                                     "collection_batch": "di3-unknown"})
    assert review.status_code == 200, review.text
    assert review.json()["publication_blocked"]



def test_semantic_mapping_choices_must_be_reported_and_directly_projectable():
    report = {
        "semantic_mapping_schema_version": 1,
        "dataset_id": "course_skill_evidence",
        "fields": [{
            "source_field": "skill_label",
            "candidates": [{
                "dataset_id": "course_skill_evidence",
                "target_field": "skill_id",
                "direct_projection_eligible": True,
            }, {
                "dataset_id": "course_skill_evidence",
                "target_field": "source_phrase",
                "direct_projection_eligible": False,
            }],
        }],
    }
    merged = gateway.merge_semantic_mapping(
        {"program_id": "program_id", "skill_id": "skill_id"},
        {"skill_label": "skill_id"}, report, dataset_id="course_skill_evidence",
    )
    assert merged == {"program_id": "program_id", "skill_label": "skill_id"}
    with pytest.raises(ValueError, match="directly projectable"):
        gateway.merge_semantic_mapping(
            {}, {"skill_label": "source_phrase"}, report,
            dataset_id="course_skill_evidence",
        )
    with pytest.raises(ValueError, match="registered contract first"):
        gateway.merge_semantic_mapping(
            {}, {"skill_label": "skill_id"}, None,
            dataset_id="course_skill_evidence",
        )


def test_semantic_mapping_endpoint_is_owner_bound_and_receives_value_free_schema(monkeypatch):
    from fastapi.testclient import TestClient
    from tools.persian_ui import app as ui
    from tools.persian_ui.app import create_app

    app = create_app(lambda: None)
    token_a = app.state.intake_owners.provision()
    token_b = app.state.intake_owners.provision()
    client_a = TestClient(app, headers={"Authorization": f"Bearer {token_a}"})
    client_b = TestClient(app, headers={"Authorization": f"Bearer {token_b}"})
    payload = (b"program_id,course_id,term_status,skill_id,source_phrase\n"
               b"p1,c1,not_stated,python,Private skill value\n")
    uploaded = client_a.post(
        "/api/gateway/intake?kind=csv", content=payload,
        headers={"content-type": "application/octet-stream"},
    )
    assert uploaded.status_code == 200, uploaded.text
    physical_schema = uploaded.json()["schema_discovery"]["physical_schema"]
    assert physical_schema["complete"] is True
    draft_id = uploaded.json()["draft_id"]
    captured = {}

    def analyze(discovery, dataset_id, *, source_name):
        captured.update(discovery=discovery, dataset_id=dataset_id, source_name=source_name)
        return {"semantic_mapping_schema_version": 1, "dataset_id": dataset_id, "fields": []}

    monkeypatch.setattr(ui.data_gateway, "analyze_intake_semantics", analyze)
    denied = TestClient(app).post("/api/gateway/semantic-mapping", json={"draft_id": draft_id})
    assert denied.status_code == 401
    foreign = client_b.post("/api/gateway/semantic-mapping", json={"draft_id": draft_id})
    assert foreign.status_code == 404
    response = client_a.post("/api/gateway/semantic-mapping", json={"draft_id": draft_id})
    assert response.status_code == 200, response.text
    assert captured["dataset_id"] == "course_skill_evidence"
    assert "Private skill value" not in repr(captured["discovery"])
    assert "Private skill value" not in response.text


@pytest.mark.parametrize("extra, mapped, expected", [
    ({"data_classification": ["real"]}, {}, "CLASSIFICATION_CONFLICT"),
    ({"data_classification": "unknown"}, {}, "CLASSIFICATION_CONFLICT"),
    ({"classification_column": "synthetic"}, {"classification_column": "data_classification"}, "CLASSIFICATION_CONFLICT"),
    ({"collection_batch": "different"}, {}, "COLLECTION_BATCH_MISMATCH"),
    ({"batch_column": "different"}, {"batch_column": "collection_batch"}, "COLLECTION_BATCH_MISMATCH"),
])
def test_di5_review_rejects_contradictory_source_metadata(extra, mapped, expected):
    row = {"program_id": "p1", "course_id": "c1", "term_status": "not_stated",
           "skill_id": "python", "source_phrase": "Python"}
    mapping = {key: key for key in row}
    row.update(extra)
    mapping.update(mapped)
    result = gateway.review_records(
        [row], dataset_id="course_skill_evidence", field_mapping=mapping,
        source={"name": "fixture.csv"}, collection_batch="batch", classification="real",
    )
    assert result["status"] == "failed"
    assert not result["records"]
    assert any(issue["code"] == expected for issue in result["errors"])


@pytest.mark.parametrize("field,raw,alternate", [
    ("data_classification", "real", "synthetic"),
    ("collection_batch", "other", "batch"),
    ("record_id", ["outcome-1"], ["outcome-1"]),
])
def test_di5_academic2_raw_metadata_and_scalar_identity(field, raw, alternate):
    row = {"record_id": "outcome-1", "person_id": "person-1", "record_type": "completed_course",
           "program_id": "ce-bsc", "degree": "bachelor", "data_classification": "synthetic",
           "collection_batch": "batch", "generator": "fixture", "generator_version": "1",
           "observed_on": "2026-01-01"}
    mapping = {key: key for key in row}
    row[field] = raw
    if field != "record_id":
        del mapping[field]
        row["alternate"] = alternate
        mapping["alternate"] = field
    result = gateway.review_academic2_records([row], field_mapping=mapping,
        source={"name": "fixture"}, collection_batch="batch", columns=list(row))
    assert result["status"] == "failed"
    assert not result["records"]


def test_di5_gateway_rechecks_references_before_publication(monkeypatch, authenticated_client):
    from tools.persian_ui import app as ui

    lookups = []
    published = []

    class ClientContext:
        class Fake:
            def search(self, **kwargs):
                lookups.append(kwargs)
                return {"aggregations": {"course_refs": {"buckets": {
                    key: {"doc_count": 1 if len(lookups) == 1 else 0}
                    for key in kwargs["aggregations"]["course_refs"]["filters"]["filters"]
                }}}}
        def __enter__(self): return self.Fake()
        def __exit__(self, *_): return False

    monkeypatch.setattr(gateway, "publish_review", lambda *args, **kwargs: published.append(args))
    client = authenticated_client(ui.create_app(client_factory=ClientContext))
    payload = b"program_id,course_id,term_status,skill_id,source_phrase\np1,c1,not_stated,python,Python\n"
    intake = client.post("/api/gateway/intake?kind=csv&filename=fixture.csv", content=payload,
                         headers={"content-type": "application/octet-stream"})
    assert intake.status_code == 200
    review = client.post("/api/gateway/review", json={
        "draft_id": intake.json()["draft_id"], "collection_batch": "batch",
    })
    assert review.status_code == 200 and review.json()["review_id"]
    result = client.post("/api/gateway/publish", json={"review_id": review.json()["review_id"], "artifact_digest": review.json()["artifact_digest"], "approved": True})
    assert result.status_code == 409
    assert len(lookups) == 2 and not published
