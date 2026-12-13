from datetime import datetime, timezone
import hashlib
from fastapi.testclient import TestClient
import os
import tempfile
from pathlib import Path

import pytest

_TEST_STATE_DIR = tempfile.TemporaryDirectory(prefix="nexusops-ui-test-", dir=Path.cwd())
os.environ["NEXUSOPS_UI_STATE_FILE"] = str(Path(_TEST_STATE_DIR.name) / "state.sqlite3")


def authenticated_client(app):
    token = app.state.intake_owners.provision()
    client = TestClient(app)
    client.headers.update({"Authorization": f"Bearer {token}"})
    return client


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


def test_legacy_api_intake_uses_shared_adapter_and_preserves_receipt(monkeypatch):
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


def test_file_intake_caps_concurrent_uploads(monkeypatch):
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


def test_intake_and_duplicate_approval_are_idempotently_rejected(monkeypatch):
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

    monkeypatch.setattr(gateway, "publish_review", lambda client, review: {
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
    assert second.status_code == 409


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
def test_gateway_file_adapters_dispatch_and_infer(kind, payload):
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


def test_gateway_xlsx_and_pdf_existing_adapters_and_extraction():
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


def test_gateway_exact_shared_byte_limit_and_one_byte_over(monkeypatch):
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


def test_empty_file_is_in_range_but_has_no_publishable_records():
    from fastapi.testclient import TestClient
    from tools.persian_ui.app import create_app

    response = authenticated_client(create_app()).post("/api/gateway/intake?kind=csv&filename=empty.csv", content=b"",
                                             headers={"content-type": "application/octet-stream"})
    assert response.status_code == 422
    assert "رکورد قابل انتشار ندارد" in response.json()["detail"]


def test_gateway_ambiguous_route_keeps_exact_contract_gaps_blocked():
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


def test_student_outcome_gateway_uses_active_academic2_mapping_and_blocks_generic_publish():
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


def test_gateway_api_adapter_detects_json_and_enforces_shared_response_budget(monkeypatch, tmp_path):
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


def test_gateway_api_envelope_streams_more_than_10000_records(monkeypatch, tmp_path):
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


def test_api_hosts_are_registered_in_ui_and_persist_without_compose_changes(tmp_path, monkeypatch):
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


def test_gateway_100k_synthetic_market_upload_reviews_and_publishes_to_fake_target(monkeypatch):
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


def test_upload_and_parsed_spool_share_temporary_budget(monkeypatch):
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


def test_gateway_upload_avoids_duplicate_snapshot_under_scaled_quota(monkeypatch):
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


def test_legacy_upload_avoids_duplicate_snapshot(monkeypatch):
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


def test_gateway_discovers_unseen_nested_schema_without_publication():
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
    ("collection_bc�8�[h��춻�q�^tریت دامنه‌های API معتبر نیست.")

    @app.get("/api/gateway/api-hosts")
    def list_api_hosts():
        return {"hosts": api_hosts.list(),
                "management_enabled": bool(os.getenv("NEXUSOPS_INGEST_API_ADMIN_TOKEN", ""))}

    @app.post("/api/gateway/api-hosts")
    def add_api_host(request: Request, change: ApiHostChange):
        require_api_host_admin(request)
        try:
            host = api_hosts.add(change.host)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return {"host": host, "hosts": api_hosts.list()}

    @app.delete("/api/gateway/api-hosts/{host}")
    def remove_api_host(request: Request, host: str):
        require_api_host_admin(request)
        try:
            normalized = normalize_host(host)
            removed = api_hosts.remove(normalized)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return {"host": normalized, "removed": removed, "hosts": api_hosts.list()}

    def save_draft(source_spec, kind, source, schema_id, owner, *, upload=None):
        try:
            from tools.adapters.registry import create_default_adapter_registry
            registry = create_default_adapter_registry()
            records = (registry.iter_finalized_upload(kind, source_spec, upload)
                       if upload is not None else registry.iter_records(kind, source_spec))
            with closing(records):
                rows = [dict(row) for row in records]
            if not rows:
                raise ValueError("ورودی رکورد قابل انتشار ندارد.")
            receipt = source_spec.receipt
            draft = {"rows": rows, "columns": sorted({key for row in rows for key in row}),
                     "source": {"kind": source_spec.source_kind, "name": source,
                                "sha256": receipt.sha256}}
            draft["schema_id"] = schema_id
            if schema_id == synthetic_postings.SCHEMA:
                reviewed = synthetic_postings.review_postings(
                    draft, synthetic_postings.IRAN_CE_POSTINGS_ID, "Preview"
                )
                draft["rows"] = reviewed["data"]["records"]
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return {"draft_id": drafts.put(draft, owner=owner), "columns": draft["columns"], "row_count": len(draft["rows"]),
                "sample": draft["rows"][:3], "source": draft["source"]}

    @app.post("/api/intake/file")
    async def intake_file(request: Request, kind: Literal["csv", "json"], records_path: str = "", filename: str = "",
                          schema_id: IntakeSchema = datasets.SCHEMA,
                          owner: str = Depends(intake_owner),
                          _upload_slot: None = Depends(intake_upload_slot)):
        if request.headers.get("content-type") != "application/octet-stream":
            raise HTTPException(415, "فایل را از بخش دریافت داده انتخاب کنید.")
        if schema_id == synthetic_postings.SCHEMA and kind == "csv":
            if not POSTING_UPLOADS.acquire(blocking=False):
                raise HTTPException(429, "Posting upload capacity is busy.")
            try:
                with FinalizedUpload("csv") as upload:
                    total = 0
                    async for chunk in request.stream():
                        total += len(chunk)
                        if total > posting_stage.MAX_BYTES:
                            raise HTTPException(413, "حداکثر اندازهٔ فایل ۵۰۰ مگابایت (۵۲۴٬۲۸۸٬۰۰۰ بایت) است.")
                        upload.write(chunk)
                    safe_name = filename.replace(chr(92), "/").rsplit("/", 1)[-1][:200]
                    source_spec = upload.finalize(source_name=safe_name)
                    raw_rows = create_default_adapter_registry().iter_finalized_upload("csv", source_spec, upload)
                    with closing(raw_rows):
                        try:
                            first = next(raw_rows)
                        except StopIteration:
                            raise ValueError("Input contains no publishable records.") from None
                        source = {"kind": "csv", "name": safe_name, "sha256": source_spec.receipt.sha256}
                        from itertools import chain
                        stage = await run_in_threadpool(
                            posting_stage.PostingStage.from_records,
                            chain((first,), raw_rows), source, columns=first.keys(),
                        )
                        if not source_spec.receipt.complete or source_spec.receipt.sha256 != upload.fingerprint:
                            raise ValueError("File acquisition did not complete with verified content.")
            except (ValueError, csv.Error) as exc:
                raise HTTPException(422, str(exc)) from None
            finally:
                POSTING_UPLOADS.release()
            draft = {"schema_id": schema_id, "stage": stage}
            return {"draft_id": posting_drafts.put(draft, owner=owner), "columns": stage.columns, "row_count": stage.count,
                    "sample": stage.sample[:3], "source": stage.source, **stage.totals()}
        safe_name = filename.replace("\\", "/").rsplit("/", 1)[-1][:200]
        try:
            with FinalizedUpload(kind) as upload:
                total = 0
                async for chunk in request.stream():
                    total += len(chunk)
                    if total > datasets.MAX_BYTES:
                        raise HTTPException(413, "حداکثر اندازهٔ فایل ۵۰۰ مگابایت (۵۲۴٬۲۸۸٬۰۰۰ بایت) است.")
                    upload.write(chunk)
                options = {"mode": "array"} if kind == "json" else {}
                if kind == "json" and records_path:
                    options["records_path"] = records_path[:200]
                source_spec = upload.finalize(options=options, source_name=safe_name)
                return save_draft(source_spec, kind, safe_name, schema_id, owner, upload=upload)
        except HTTPException:
            raise
        except TemporaryStorageFull as exc:
            raise HTTPException(507, str(exc)) from None
        except (ValueError, KeyError, csv.Error, OSError) as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/api/intake/source")
    def intake_source(request: ApiSource, http_request: Request):
        owner = intake_owner(http_request)
        try:
            host = datasets.validate_api_url(request.url, allowed_hosts=api_hosts.list())
            from tools.adapters.base import SourceSpec
            source_spec = SourceSpec(
                request.url,
                options={"mode": "array", **({"records_path": request.records_path} if request.records_path else {})},
                source_kind="api", source_name=host,
                allowed_hosts=tuple(api_hosts.list()),
            )
            return save_draft(source_spec, "api", host, request.schema_id, owner)
        except TemporaryStorageFull as exc:
            raise HTTPException(507, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/api/gateway/intake")
    async def gateway_intake(request: Request, kind: Literal["csv", "json", "xlsx", "pdf"], filename: str = "",
                             owner: str = Depends(intake_owner),
                             _upload_slot: None = Depends(intake_upload_slot)):
        if request.headers.get("content-type") != "application/octet-stream":
            raise HTTPException(415, "فایل را از بخش دریافت داده انتخاب کنید.")
        safe_name = filename.replace("\\", "/").rsplit("/", 1)[-1][:200]
        try:
            with FinalizedUpload(kind) as upload:
                total = 0
                async for chunk in request.stream():
                    for offset in range(0, len(chunk), 64 * 1024):
                        block = chunk[offset:offset + 64 * 1024]
                        total += len(block)
                        try:
                            data_gateway.enforce_byte_budget(total)
                        except ValueError:
                            raise HTTPException(413, "حداکثر اندازهٔ فایل ۵۰۰ مگابایت (۵۲۴٬۲۸۸٬۰۰۰ بایت) است.") from None
                        upload.write(block)
                if total == 0:
                    raise HTTPException(422, "ورودی در محدودهٔ اندازه است اما رکورد قابل انتشار ندارد.")
                source_spec = upload.finalize(source_name=safe_name)
                actual = data_gateway.sniff_file_format(source_spec.uri)
                if actual != kind:
                    raise HTTPException(415, f"قالب انتخاب‌شده {kind} با محتوای فایل ({actual}) سازگار نیست.")
                raw_rows = create_default_adapter_registry().iter_finalized_upload(kind, source_spec, upload)
                extraction_errors = []
                with closing(raw_rows):
                    if kind == "pdf":
                        from tools.persian_ui.pdf_templates import extract_pdf_templates
                        rows, extraction_errors = extract_pdf_templates(
                            raw_rows, source_name=safe_name, source_sha256=upload.fingerprint
                        )
                    else:
                        rows = data_gateway.RecordSpool()
                        try:
                            for row in raw_rows:
                                rows.append(dict(row))
                        except BaseException:
                            rows.close()
                            raise
                if not source_spec.receipt.complete:
                    rows.close()
                    raise ValueError("File acquisition did not complete with verified content.")
                fingerprint = source_spec.receipt.sha256
            if not len(rows) and kind != "pdf":
                raise ValueError("Input is within the byte limit but contains no publishable records.")
            columns = sorted(rows.columns)
            source = {"kind": kind, "name": safe_name, "sha256": fingerprint}
            schema_discovery = await run_in_threadpool(data_gateway.discover_intake_schema, rows)
            inference = data_gateway.infer_dataset_type(columns, rows)
            dataset_id = inference.get("dataset_type")
            mapping = data_gateway.suggested_mapping(dataset_id, columns)
            synthetic_stage = None
            if dataset_id == "job_postings_synthetic_iran_ce":
                synthetic_stage = await run_in_threadpool(posting_stage.PostingStage.from_records, rows, source)
            draft = {"gateway": True, "rows": rows, "columns": columns, "source": source,
                     "actual_format": kind, "inference": inference, "mapping": mapping,
                     "schema_discovery": schema_discovery,
                     "extraction_errors": extraction_errors, "posting_stage": synthetic_stage}
            draft_id = gateway_drafts.put(draft, owner=owner)
        except HTTPException:
            raise
        except (ValueError, KeyError, csv.Error, OSError) as exc:
            raise HTTPException(422, str(exc)) from None
        missing_fields = data_gateway.contract_missing_fields(dataset_id, mapping) if dataset_id else []
        return {"draft_id": draft_id, "columns": columns, "row_count": len(rows),
                "sample": rows.sample, "source": source, "actual_format": kind,
                "schema_discovery": schema_discovery,
                "inference_status": inference["status"], "dataset_type": dataset_id,
                "classification": inference.get("classification"),
                "destination_alias": data_gateway.SUPPORTED_DATASETS.get(dataset_id),
                "semantic_mapping_available": inference["status"] == "detected" and dataset_id in data_gateway.SEMANTIC_MAPPING_DATASETS,
                "mapping": mapping, "missing_fields": missing_fields,
                "conflicting_fields": inference.get("conflicting_fields", []),
                "diagnostics": inference.get("diagnostics", []),
                "extraction_errors": extraction_errors}

    @app.post("/api/gateway/source")
    def gateway_source(request: GatewayApiSource, http_request: Request):
        owner = intake_owner(http_request)
        try:
            host = datasets.validate_api_url(request.url, allowed_hosts=api_hosts.list())
            from tools.adapters.base import SourceSpec
            from tools.adapters.registry import create_default_adapter_registry
            receipt = {}
            options = {"mode": "array" if request.records_path else "auto",
                       "source_receipt": receipt}
            if request.records_path:
                options["records_path"] = request.records_path
            rows = data_gateway.RecordSpool()
            for row in create_default_adapter_registry().iter_records(
                "api", SourceSpec(request.url, options=options,
                                  source_kind="api", source_name=host,
                                  allowed_hosts=tuple(api_hosts.list()))
            ):
                rows.append(dict(row))
            if not len(rows):
                raise ValueError("API response contains no publishable records.")
            source = {"kind": "api", "name": host,
                      "url": SourceSpec(request.url, source_kind="api").receipt.source_location,
                      **receipt}
            columns = sorted(rows.columns)
            schema_discovery = data_gateway.discover_intake_schema(rows)
            inference = data_gateway.infer_dataset_type(columns, rows)
            dataset_id = inference.get("dataset_type")
            mapping = data_gateway.suggested_mapping(dataset_id, columns)
            draft = {"gateway": True, "rows": rows, "columns": columns, "source": source,
                     "actual_format": "json", "inference": inference, "mapping": mapping,
                     "schema_discovery": schema_discovery,
                     "extraction_errors": [], "posting_stage": None}
            if dataset_id == "job_postings_synthetic_iran_ce":
                draft["posting_stage"] = posting_stage.PostingStage.from_records(rows, source)
            draft_id = gateway_drafts.put(draft, owner=owner)
        except (ValueError, KeyError) as exc:
            if "byte limit" in str(exc).casefold():
                raise HTTPException(413, "پاسخ API از سقف مشترک ۵۰۰ مگابایت (۵۲۴٬۲۸۸٬۰۰۰ بایت) بیشتر است.") from None
            raise HTTPException(422, str(exc)) from None
        missing_fields = data_gateway.contract_missing_fields(dataset_id, mapping) if dataset_id else []
        return {"draft_id": draft_id, "columns": columns, "row_count": len(rows),
                "sample": rows.sample, "source": source, "actual_format": "json",
                "schema_discovery": schema_discovery,
                "inference_status": inference["status"], "dataset_type": dataset_id,
                "classification": inference.get("classification"),
                "destination_alias": data_gateway.SUPPORTED_DATASETS.get(dataset_id),
                "semantic_mapping_available": inference["status"] == "detected" and dataset_id in data_gateway.SEMANTIC_MAPPING_DATASETS,
                "mapping": mapping, "missing_fields": missing_fields,
                "conflicting_fields": inference.get("conflicting_fields", []),
                "diagnostics": inference.get("diagnostics", []), "extraction_errors": []}

    @app.post("/api/gateway/semantic-mapping")
    async def gateway_semantic_mapping(request: GatewaySemanticMappingRequest, http_request: Request):
        owner = intake_owner(http_request)
        draft = gateway_drafts.get(request.draft_id, owner=owner)
        if not draft.get("gateway"):
            raise HTTPException(422, "این ورودی از مسیر دریافت قراردادمحور نیامده است.")
        inference = draft.get("inference", {})
        dataset_id = inference.get("dataset_type")
        if inference.get("status") != "detected" or dataset_id not in data_gateway.SEMANTIC_MAPPING_DATASETS:
            raise HTTPException(409, "برای این ورودی قرارداد ثبت‌شدهٔ یکتا تشخیص داده نشده است.")
        discovery = draft.get("schema_discovery")
        physical_schema = discovery.get("physical_schema") if isinstance(discovery, dict) else None
        if not isinstance(physical_schema, dict) or not physical_schema.get("complete"):
            raise HTTPException(409, "کشف ساختار کامل نیست؛ پیشنهاد معنایی در دسترس نیست.")
        try:
            report = await run_in_threadpool(
                data_gateway.analyze_intake_semantics,
                discovery,
                dataset_id,
                source_name="user supplied source",
            )
        except (ValueError, KeyError) as exc:
            raise HTTPException(422, str(exc)) from None
        draft["semantic_mapping_report"] = report
        return report

    @app.post("/api/gateway/review")
    def gateway_review(request: GatewayReviewRequest, http_request: Request):
        owner = intake_owner(http_request)
        draft = gateway_drafts.get(request.draft_id, owner=owner)
        if not draft.get("gateway"):
            raise HTTPException(422, "این ورودی از مسیر دریافت قراردادمحور نیامده است.")
        inference = draft["inference"]
        if inference.get("status") != "detected":
            return {"status": inference.get("status"), "dataset_type": None,
                    "destination_alias": None, "row_count": len(draft["rows"]),
                    "mapping": draft.get("mapping", {}), "errors": [],
                    "diagnostics": inference.get("diagnostics", []),
                    "extraction_errors": draft.get("extraction_errors", []),
                    "publication_blocked": "Dataset contract is not uniquely established from parsed content."}
        if draft.get("extraction_errors"):
            return {"status": "failed", "dataset_type": inference["dataset_type"],
                    "destination_alias": data_gateway.SUPPORTED_DATASETS.get(inference["dataset_type"]),
                    "row_count": len(draft["rows"]), "mapping": draft["mapping"],
                    "error_count": len(draft["extraction_errors"]), "errors": [],
                    "extraction_errors": draft["extraction_errors"],
                    "publication_blocked": "PDF template extraction was incomplete."}
        dataset_id = inference["dataset_type"]
        classification = inference.get("classification") or "real"
        mapping = draft["mapping"]
        if request.field_mapping is not None:
            try:
                mapping = data_gateway.merge_semantic_mapping(
                    mapping, request.field_mapping,
                    draft.get("semantic_mapping_report"), dataset_id=dataset_id,
                )
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
        if data_gateway.contract_missing_fields(dataset_id, mapping):
            missing = data_gateway.contract_missing_fields(dataset_id, mapping)
            return {"status": "failed", "dataset_type": dataset_id,
                    "destination_alias": data_gateway.SUPPORTED_DATASETS[dataset_id],
                    "row_count": len(draft["rows"]), "mapping": mapping,
                    "missing_fields": missing,
                    "errors": [{"code": "MISSING_CONTRACT_FIELDS", "fields": missing}],
                    "publication_blocked": "Required registered fields are not present in the parsed source."}
        try:
            if draft.get("posting_stage") is not None:
                document = draft["posting_stage"].review(
                    dataset_id, "Persian UI intake", collection_batch=request.collection_batch,
                )
                result = {"status": "ready_for_review", "dataset_type": dataset_id,
                          "classification": "synthetic", "destination_alias": dataset_id,
                          "backing_index": None, "source": draft["source"],
                          "mapping": mapping, "row_count": draft["posting_stage"].count,
                          "collection_batch": request.collection_batch,
                          "retrieved_at": datetime.now().astimezone().isoformat(),
                          "sample": draft["posting_stage"].sample,
                          "errors": [], "error_count": 0,
                          "posting_document": document}
            else:
                result = data_gateway.review_records(
                    draft["rows"], dataset_id=dataset_id,
                    field_mapping=mapping, source=draft["source"],
                    collection_batch=request.collection_batch, classification=classification,
                    columns=draft["columns"],
                )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        result["actual_format"] = draft["actual_format"]
        result["extraction_errors"] = draft.get("extraction_errors", [])
        result["retrieved_at"] = datetime.now().astimezone().isoformat()
        if result["status"] == "contract_validated_blocked":
            try:
                with client_factory() as client:
                    result["backing_index"] = data_gateway.resolve_backing_index(client, result["destination_alias"])
            except Exception:
                result["backing_index"] = None
            return {key: value for key, value in result.items() if key != "records"}
        if result["status"] != "ready_for_review":
            return {key: value for key, value in result.items() if key not in {"records", "posting_document"}}
        if result["status"] == "ready_for_review" and dataset_id == "course_skill_evidence":
            try:
                with client_factory() as client:
                    reference_report = data_gateway.reference_report(client, result)
            except (ApiError, TransportError, OSError, ValueError):
                raise HTTPException(502, "بررسی کلیدهای مرجع از کاتالوگ ملی انجام نشد؛ انتشار متوقف شد.") from None
            if reference_report["error_count"]:
                result["status"] = "failed"
                result["errors"] = reference_report["errors"]
                result["error_count"] = reference_report["error_count"]
                result["errors_truncated"] = reference_report["errors_truncated"]
                close = getattr(result["records"], "close", None)
                if callable(close):
                    close()
                result["records"] = []
                return {key: value for key, value in result.items() if key != "records"}
        if result.get("error_count"):
            return {key: value for key, value in result.items() if key not in {"records", "posting_document"}}
        try:
            with client_factory() as client:
                result["backing_index"] = data_gateway.resolve_backing_index(client, result["destination_alias"])
        except Exception:
            result["backing_index"] = None
        result["artifact_digest"] = data_gateway.review_artifact_digest(result)
        review_id = gateway_reviews.put((dataset_id, result), owner=owner)
        return {"review_id": review_id, **{key: value for key, value in result.items() if key not in {"records", "posting_document"}}}

    @app.post("/api/gateway/publish")
    def gateway_publish(request: GatewayApproval, http_request: Request):
        owner = intake_owner(http_request)
        dataset_id, review = gateway_reviews.get(request.review_id, owner=owner)
        try:
            current_digest = data_gateway.review_artifact_digest(review)
        except (ValueError, RuntimeError, OSError, TypeError) as exc:
            raise HTTPException(409, "Reviewed artifact is no longer valid; review again.") from exc
        if not (hmac.compare_digest(request.artifact_digest, review["artifact_digest"])
                and hmac.compare_digest(current_digest, review["artifact_digest"])):
            raise HTTPException(409, "Approval artifact does not match the reviewed content.")
        from tools.persian_ui.publication_ledger import PublicationInProgress
        try:
            prior_receipt = publication_ledger.claim(owner, current_digest)
        except PublicationInProgress:
            raise HTTPException(409, "این انتشار در حال انجام یا نیازمند بازیابی است.") from None
        if prior_receipt is not None:
            return prior_receipt
        try:
            with client_factory() as client:
                if review.get("posting_document"):
                    document = review["posting_document"]
                    synthetic_postings.publish_postings(client, dataset_id, document)
                    alias = dataset_id
                    targets = client.indices.get_alias(name=alias)
                    targets = getattr(targets, "body", targets)
                    if len(targets) != 1:
                        raise RuntimeError("Synthetic market alias must resolve to one backing index.")
                    backing = next(iter(targets))
                    count_result = client.count(index=alias)
                    count_result = getattr(count_result, "body", count_result)
                    if int(count_result.get("count", -1)) != review["row_count"]:
                        raise RuntimeError("Synthetic market alias readback count failed.")
                    from itertools import islice
                    iterator = iter(document["data"]["stage"].records())
                    while batch := list(islice(iterator, 200)):
                        expected = {synthetic_postings._document_id(row): row for row in batch}
                        response = client.mget(index=alias, ids=list(expected))
                        response = getattr(response, "body", response)
                        docs = response.get("docs", [])
                        if (len(docs) != len(expected) or any(
                            not doc.get("found") or doc.get("_index") != backing
                            or doc.get("_source") != expected.get(doc.get("_id"))
                            for doc in docs
                        )):
                            raise RuntimeError("Synthetic market alias record readback failed.")
                    receipt = {"status": "published", "source_file": review["source"].get("name"),
                               "source_sha256": review["source"].get("sha256"),
                               "dataset_type": dataset_id, "classification": "synthetic",
                               "alias": alias, "backing_index": backing,
                               "verified_record_count": review["row_count"]}
                else:
                    if dataset_id == "course_skill_evidence":
                        reference_report = data_gateway.reference_report(client, review)
                        if reference_report["error_count"]:
                            raise HTTPException(409, "کلیدهای مرجع تغییر کرده‌اند؛ بازبینی دوباره لازم است.")
                    receipt = data_gateway.publish_review(client, review)
            receipt["artifact_digest"] = current_digest
            publication_ledger.complete(owner, current_digest, receipt)
            return receipt
        except (ApiError, TransportError, RuntimeError, OSError, ValueError) as exc:
            raise HTTPException(502, f"انتشار تأیید نشد: {str(exc)[:240]}") from None

    @app.post("/api/review")
    def review_mapping(request: MappingReview, http_request: Request):
        owner = intake_owner(http_request)
        try:
            draft = posting_drafts.get(request.draft_id, owner=owner)
        except HTTPException:
            draft = get_temporary_item(drafts, request.draft_id, owner=owner)
        try:
            if "stage" in draft:
                document = draft["stage"].review(request.dataset_id, request.title)
            elif draft["schema_id"] == synthetic_postings.SCHEMA:
                document = synthetic_postings.review_postings(draft, request.dataset_id, request.title)
            else:
                document = datasets.review(draft, request.dataset_id, request.title,
                                           request.skill_field, request.course_field)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        stage = draft.get("stage")
        if document["schema"] == synthetic_postings.SCHEMA:
            with PUBLICATION_LOCK:
                document["approval_generation"] = posting_generation
                review_id = posting_reviews.put((request.dataset_id, document), owner=owner)
        else:
            review_id = reviews.put((request.dataset_id, document), owner=owner)
        return {"review_id": review_id, "row_count": document["row_count"],
                "mapping": document["data"]["mapping"],
                "sample": stage.sample if stage else document["data"]["records"][:5],
                **(stage.totals() if stage else {})}

    @app.post("/api/publish")
    def publish_dataset(request: Approval, http_request: Request):
        nonlocal posting_generation
        owner = intake_owner(http_request)
        try:
            dataset_id, document = posting_reviews.get(request.review_id, owner=owner)
        except HTTPException:
            dataset_id, document = get_temporary_item(reviews, request.review_id, owner=owner)
        try:
            with client_factory() as client, PUBLICATION_LOCK:
                if document["schema"] == synthetic_postings.SCHEMA:
                    if document["approval_generation"] != posting_generation:
                        raise HTTPException(409, "A newer publication attempt superseded this review.")
                    posting_reviews.get(request.review_id, owner=owner, consume=True)
                    posting_generation += 1
                    synthetic_postings.publish_postings(client, dataset_id, document)
                    return {"dataset_id": dataset_id, "row_count": document["row_count"]}
                datasets.publish(client, dataset_id, document)
        except ConflictError:
            raise HTTPException(409, "این شناسه قبلاً منتشر شده است. برای نسخهٔ تازه شناسهٔ دیگری انتخاب کنید.") from None
        except (ApiError, TransportError, RuntimeError, OSError, ValueError):
            raise HTTPException(502, "انتشار در Elasticsearch تأیید نشد. وضعیت اتصال و دسترسی را بررسی کنید.") from None
        return {"dataset_id": dataset_id, "row_count": document["row_count"]}

    if v1_conversation_service is not None:
        def history_owner(http_request: Request):
            scheme, _, credential = http_request.headers.get("Authorization", "").partition(" ")
            if scheme.casefold() != "bearer" or not credential:
                raise HTTPException(401, "Authentication required.")
            try:
                return credential, v1_conversation_service.owners.authenticate(credential)
            except PermissionError:
                raise HTTPException(401, "Authentication required.") from None

        @app.get("/api/v1/chat/history")
        def list_v1_history(http_request: Request, response: Response):
            response.headers["Cache-Control"] = "no-store"
            _, memory = history_owner(http_request)
            return {"conversations": memory.list_transcripts()}

        @app.post("/api/v1/chat/history/{session_id}")
        def archive_v1_history(session_id: str, http_request: Request, response: Response):
            response.headers["Cache-Control"] = "no-store"
            credential, _ = history_owner(http_request)
            try:
                return v1_conversation_service.archive_transcript(credential, session_id)
            except PermissionError:
                raise HTTPException(403, "Persistent memory is disabled or unavailable.") from None
            except LookupError:
                raise HTTPException(404, "Conversation unavailable.") from None
            except BlockingIOError:
                raise HTTPException(409, "Conversation is busy.") from None
            except ValueError:
                raise HTTPException(422, "No eligible transcript or transcript too large.") from None

        @app.get("/api/v1/chat/history/{session_id}")
        def read_v1_history(session_id: str, http_request: Request, response: Response):
            response.headers["Cache-Control"] = "no-store"
            _, memory = history_owner(http_request)
            result = memory.read_transcript(session_id)
            if result is None:
                raise HTTPException(404, "Conversation unavailable.")
            return result

        @app.delete("/api/v1/chat/history/{session_id}")
        def delete_v1_history(session_id: str, http_request: Request, response: Response):
            response.headers["Cache-Control"] = "no-store"
            _, memory = history_owner(http_request)
            if not memory.forget_transcript(session_id):
                raise HTTPException(404, "Conversation unavailable.")
            return {"deleted": True}

        @app.get("/api/v1/chat/capabilities")
        def chat_v1_capabilities(response: Response):
            response.headers["Cache-Control"] = "no-store"
            return {"available": True, "authentication": "bearer"}

        if v1_n8n_relay is not None:
            @app.post("/api/v1/chat/relay", status_code=204)
            def redeem_v1_relay(body: V1RelayGrant):
                try:
                    v1_n8n_relay.redeem(body.grant)
                except LookupError:
                    raise HTTPException(404, "Staging grant unavailable.") from None
                return Response(status_code=204, headers={"Cache-Control": "no-store"})

        @app.post("/api/v1/chat")
        def chat_v1(request: ChatQuestion, http_request: Request, response: Response):
            response.headers["Cache-Control"] = "no-store"
            authorization = http_request.headers.get("Authorization", "")
            scheme, _, credential = authorization.partition(" ")
            if scheme.casefold() != "bearer" or not credential:
                raise HTTPException(401, "Authentication required.")
            if request.dataset_id:
                raise HTTPException(422, "Select the dataset in the question.")
            from tools.persian_ui.v1_n8n_relay import RelayUnavailable
            service = v1_n8n_relay or v1_conversation_service
            try:
                reply = service.respond(credential, request.question, request.session_id)
            except PermissionError:
                raise HTTPException(401, "Authentication required.") from None
            except RelayUnavailable:
                raise HTTPException(502, "The V1 staging workflow is unavailable.") from None
            except LookupError:
                raise HTTPException(404, "Conversation unavailable.") from None
            except BlockingIOError:
                raise HTTPException(409, "Conversation is busy.") from None
            except OverflowError:
                raise HTTPException(503, "Conversation capacity reached.") from None
            except ValueError:
                raise HTTPException(422, "Invalid conversation request.") from None
            turn = reply.turn
            if turn.rate_limited:
                from math import ceil
                response.status_code = 429
                if turn.retry_after_seconds is not None:
                    response.headers["Retry-After"] = str(ceil(turn.retry_after_seconds))
            evidence = [dict(dataset=step.read.dataset, scope=step.read.scope,
                             classification=step.read.classification, trace_id=step.read.trace_id,
                             count_unit=step.read.count_unit, status=step.read.status,
                             complete=step.read.complete, source=step.read.source, limitations=step.read.limitations, data=step.read.data if step.read.status == "success" else {})
                        for step in reply.execution.steps] if reply.execution else []
            if turn.evidence:
                result = turn.evidence
                evidence.append(dict(dataset=result.dataset, scope=result.scope, classification=result.classification,
                                     trace_id=result.trace_id, count_unit=result.count_unit, status=result.status,
                                     complete=result.complete, source=result.source, limitations=result.limitations, data=result.data if result.status == "success" else {}))
            retrieval_context = None
            if reply.retrieval_context is not None and reply.retrieval_context.data_json:
                import json
                retrieval_context = json.loads(reply.retrieval_context.data_json)
            return {"session_id":turn.conversation_id, "request_id":turn.request_id, "status":turn.status,
                    "answer":turn.response, "source_request_id":reply.source_request_id, "evidence":evidence,
                    "retrieval_context":retrieval_context,
                    "generation_models":list(reply.generation),
                    "model": ({"provider": turn.model_call.provider, "model": turn.model_call.model,
                               "routing_reason": turn.model_call.routing_reason}
                              if turn.model_call and reply.source_request_id is None else None)}

    @app.post("/api/chat")
    def chat(request: ChatQuestion, http_request: Request):
        question = request.question.strip()
        if not question:
            raise HTTPException(422, "متن سؤال را وارد کنید.")
        if not n8n_url:
            raise HTTPException(503, "مسیر گفت‌وگوی n8n تنظیم نشده است.")
        return ask_n8n(n8n_url, question, request.dataset_id.strip(), request.session_id.strip())

    return app


def create_v1_app():
    """Compose the authenticated V1 route using existing application state."""
    from tools.agent.conversation_service import ConversationService
    from tools.agent.llm_settings import load_v1_settings, load_v1_fallback_settings
    from tools.agent.model_quota import QuotaSchedule
    from tools.analytical_access import AnalyticalAccess
    from tools.conversation_memory import ConversationOwners

    state_setting = os.getenv("NEXUSOPS_UI_STATE_FILE")
    quota_setting = os.getenv("NEXUSOPS_V1_QUOTA_CHECKPOINT")
    if not state_setting or not Path(state_setting).is_file() or not quota_setting:
        raise ValueError("Configure existing UI state and the scoped V1 quota checkpoint before enabling V1.")
    settings = load_v1_settings()
    reasoning_settings = load_v1_settings("reasoning")
    quota = QuotaSchedule(Path(quota_setting))
    owners = ConversationOwners(Path(state_setting))
    mcp_endpoint = os.getenv("NEXUSOPS_V1_MCP_URL")
    if mcp_endpoint:
        from tools.agent.v1_mcp_access import MCPAnalyticalAccess
        access = MCPAnalyticalAccess(mcp_endpoint, os.getenv("NEXUSOPS_V1_MCP_SERVICE_TOKEN", ""))
    else:
        access = AnalyticalAccess()
    try:
        gateway = build_v1_model_gateway(settings, quota=quota,
                                         fallback_settings=load_v1_fallback_settings())
        analysis_gateway = build_v1_model_gateway(
            reasoning_settings, quota=quota,
            fallback_settings=load_v1_fallback_settings("reasoning"))
        service = ConversationService(owners, access=access, gateway=gateway,
                                      analysis_gateway=analysis_gateway)
        relay = None
        if relay_url := os.getenv("NEXUSOPS_V1_N8N_RENDEZVOUS_URL"):
            from tools.persian_ui.v1_n8n_relay import V1N8NRelay
            if not mcp_endpoint:
                raise ValueError("Configure V1 MCP before enabling the n8n rendezvous.")
            relay = V1N8NRelay(service, relay_url)
        app = create_app(v1_conversation_service=service, v1_n8n_relay=relay)
    except Exception:
        access.close()
        raise
    app.add_event_handler("shutdown", access.close)
    return app


def build_v1_model_gateway(settings=None, *, task="understanding", quota=None, fallback_settings=None):
    """Build one task's existing quota-governed primary/fallback gateway."""
    from tools.agent.llm_settings import load_v1_settings, load_v1_fallback_settings
    from tools.conversation_gateway import ModelGateway

    settings = settings or load_v1_settings(task)
    primary = ModelGateway(settings, quota=quota)
    if settings.provider != "groq":
        return primary
    from tools.agent.model_failover import HybridModelGateway
    fallback = ModelGateway(fallback_settings or load_v1_fallback_settings(task))
    return HybridModelGateway(primary, fallback)
