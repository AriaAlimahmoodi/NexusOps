import copy
import csv
import io
from types import SimpleNamespace

import pytest

import os
import tempfile
from pathlib import Path

_TEST_STATE_DIR = tempfile.TemporaryDirectory(prefix="nexusops-ui-test-", dir=Path.cwd())
os.environ["NEXUSOPS_UI_STATE_FILE"] = str(Path(_TEST_STATE_DIR.name) / "state.sqlite3")

from fastapi.testclient import TestClient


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

from tools.dataset_registry import canonical_mapping, get_dataset_index
from tools.persian_ui import datasets, synthetic_postings as postings


POSTING = dict(
    posting_id="p1", posting_title="Developer", job_field="Software", country="IR",
    raw_skill_labels='["Python","پایتون"]', skills='["Python","پایتون"]', skill_count="2",
    activation_month="2020-12", time_granularity="month", data_classification="synthetic",
    collection_batch="pilot", source="scenario", generator="fixture", generation_version="1",
    observed_at="2026-12-10T00:00:00Z", published_at="2020-12-20",
    valid_from="2020-12-20", valid_until="2021-01-03",
)


def preview(client, row, schema):
    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=list(row))
    writer.writeheader()
    writer.writerow(row)
    return client.post("/api/intake/file", params={"kind": "csv", **schema},
                       content=text.getvalue().encode(),
                       headers={"Content-Type": "application/octet-stream"})


@pytest.mark.parametrize("change", [{"valid_until": "2020-12-20"}, {"skills": '"Python"'}])
def test_bad_posting_is_rejected(change):
    with pytest.raises(ValueError, match="Posting row 1"):
        postings.review_postings({"rows": [{**POSTING, **change}], "source": {}},
                                 postings.IRAN_CE_POSTINGS_ID, "Pilot")


def test_preview_and_review_keep_postings_and_legacy_compatible(monkeypatch, authenticated_client):
    from tools.persian_ui.app import create_app
    from tools.adapters import registry

    def unexpected_snapshot(*args):
        pytest.fail("An internally owned posting or legacy upload was snapshotted")
    monkeypatch.setattr(registry, "_snapshot_file", unexpected_snapshot)

    monkeypatch.delenv("NEXUSOPS_N8N_CHAT_URL", raising=False)
    client = authenticated_client(create_app())
    schema = {"schema_id": postings.SCHEMA}
    response = preview(client, POSTING, schema)
    assert response.status_code == 200
    sample = response.json()["sample"][0]
    assert set(sample) == set(POSTING)
    assert sample["skills"] == ["python"] and sample["skill_count"] == 1
    assert sample["raw_skill_labels"] == ["Python", "پایتون"]
    reviewed = client.post("/api/review", json={"draft_id": response.json()["draft_id"],
                          "dataset_id": postings.IRAN_CE_POSTINGS_ID, "title": "Pilot"})
    assert reviewed.status_code == 200 and reviewed.json()["sample"] == [sample]
    assert sample["valid_until"] == "2021-01-03"
    legacy = preview(client, {"skill": "Python", "course": "Intro"}, {})
    reviewed = client.post("/api/review", json={"draft_id": legacy.json()["draft_id"],
                          "dataset_id": "legacy", "title": "Legacy",
                          "skill_field": "skill", "course_field": "course"})
    assert reviewed.status_code == 200
    assert reviewed.json()["sample"] == [{"source_row": 1, "skill": "python", "course": "Intro"}]
    assert datasets.MAX_BYTES == 524288000
    assert not hasattr(datasets, "MAX_ROWS")


@pytest.mark.parametrize("corrupt", [False, True, "bulk"])
def test_publication_verifies_readback_before_dedicated_promotion(monkeypatch, corrupt):
    alias = postings.IRAN_CE_POSTINGS_ID
    events, stored = [], {}
    expected_mapping = canonical_mapping("job_postings")
    assert canonical_mapping(alias) == expected_mapping
    assert get_dataset_index(alias, "synthetic") == alias
    assert get_dataset_index("job_postings", "synthetic") == "job_postings_synthetic"

    def stage(index, mappings):
        assert index.startswith(alias + "__v_") and mappings == expected_mapping
        events.append("stage")
        return {"acknowledged": True}

    def flush(client, actions):
        events.append("bulk")
        for action in actions:
            assert action["_op_type"] == "create"
            stored[action["_id"]] = action["_source"]
            if corrupt == "bulk" and events.count("bulk") == 2:
                raise RuntimeError("partial bulk failure")

    def get(index, ids):
        events.append("readback")
        hits = [{"_id": k, "_source": copy.deepcopy(stored[k]), "found": True} for k in ids]
        if corrupt:
            hits[0]["_source"]["skill_count"] = 99
        return {"docs": hits}

    def promote(actions):
        old = alias + "__v_previous"
        assert actions[0] == {"remove": {"index": old, "alias": alias, "must_exist": True}}
        assert actions[1]["add"]["alias"] == alias
        events.append("promote")
        return {"acknowledged": True}

    client = SimpleNamespace(indices=SimpleNamespace(
        create=stage, refresh=lambda **kw: events.append("refresh"), update_aliases=promote,
        exists_alias=lambda name: name == alias,
        get_alias=lambda name: {alias + "__v_previous": {"aliases": {alias: {}}}},
    ), count=lambda **kw: {"count": len(stored)}, mget=get)
    monkeypatch.setattr(postings, "_flush_actions", flush)
    rows = ([dict(POSTING, posting_id=f"p{i}") for i in range(202)]
            if corrupt == "bulk" else [POSTING])
    document = postings.review_postings({"rows": rows, "source": {}}, alias, "Pilot")
    if corrupt == "bulk":
        with pytest.raises(RuntimeError, match="partial bulk"):
            postings.publish_postings(client, alias, document)
        assert events == ["stage", "bulk", "bulk"] and len(stored) == 201
    elif corrupt:
        with pytest.raises(RuntimeError, match="readback"):
            postings.publish_postings(client, alias, document)
        assert events == ["stage", "bulk", "refresh", "readback"]
    else:
        postings.publish_postings(client, alias, document)
        assert events == ["stage", "bulk", "refresh", "readback", "promote"]

def _large_csv(*, invalid=None):
    """Generate the capacity fixture directly to disk."""
    from tempfile import TemporaryFile

    raw = TemporaryFile(mode="w+b")
    text = io.TextIOWrapper(raw, encoding="utf-8", newline="")
    writer = csv.DictWriter(text, fieldnames=list(POSTING))
    writer.writeheader()
    for i in range(100_000):
        year = 2020 + i % 5
        row = dict(POSTING, posting_id=f"p{i}", job_field=f"field-{i % 12}")
        row.update(activation_month=f"{year}-12", published_at=f"{year}-12-20",
                   valid_from=f"{year}-12-20", valid_until=f"{year + 1}-01-03")
        if i == 99_999:
            row.update(invalid or {})
        writer.writerow(row)
    text.flush()
    text.detach()
    raw.seek(0)
    return raw


def test_capacity_review_and_publication(monkeypatch, tmp_path):
    import json
    import sqlite3

    from tools.persian_ui.posting_stage import PostingStage

    with _large_csv() as raw:
        stage = PostingStage.parse(raw, {"name": "capacity only"})
    assert stage.count == 100_000 and len(stage.columns) == 18 and len(stage.sample) == 5
    assert stage.years == {str(y): 20_000 for y in range(2020, 2025)}
    assert stage.job_fields == {f"field-{i}": 8334 if i < 4 else 8333 for i in range(12)}
    alias = postings.IRAN_CE_POSTINGS_ID
    previous = alias + "__v_pilot"
    active = previous
    batches = 0
    indexed = 0
    with sqlite3.connect(tmp_path / "fake.sqlite") as db:
        db.execute("CREATE TABLE staging (id TEXT PRIMARY KEY, body TEXT)")
        def flush(client, actions):
            nonlocal batches, indexed
            batches += 1
            assert len(actions) == 200 and active == previous
            db.executemany("INSERT INTO staging VALUES (?, ?)", (
                (a["_id"], json.dumps(a["_source"])) for a in actions
            ))
            indexed += len(actions)

        def get(index, ids):
            return {"docs": [{"_id": k, "found": True, "_source": json.loads(
                db.execute("SELECT body FROM staging WHERE id=?", (k,)).fetchone()[0]
            )} for k in ids]}

        def promote(actions):
            nonlocal active
            assert actions[0]["remove"] == {"index": previous, "alias": alias, "must_exist": True}
            assert indexed == 100_000
            active = actions[1]["add"]["index"]
            return {"acknowledged": True}

        client = SimpleNamespace(indices=SimpleNamespace(
            create=lambda **kw: {"acknowledged": True}, refresh=lambda **kw: None,
            update_aliases=promote, exists_alias=lambda **kw: True,
            get_alias=lambda **kw: {active: {"aliases": {alias: {}}}},
        ), count=lambda **kw: {"count": indexed}, mget=get)
        monkeypatch.setattr(postings, "_flush_actions", flush)
        postings.publish_postings(client, alias, stage.review(alias, "Capacity"))
        assert batches == 500 and active != previous


@pytest.mark.parametrize(("invalid", "error"), [
    ({"posting_id": "p0"}, "duplicate posting_id"),
    ({"valid_until": "2019-01-01"}, "published_at <= valid_from"),
])
def test_capacity_rejects_last_row(invalid, error):
    from tools.persian_ui.posting_stage import PostingStage

    with _large_csv(invalid=invalid) as raw:
        with pytest.raises(ValueError, match=f"Posting row 100000:.*{error}"):
            PostingStage.parse(raw, {})

def test_expired_superseded_and_repeated_reviews_cannot_publish(monkeypatch, authenticated_client):
    from contextlib import nullcontext
    from tools.persian_ui import app as ui

    monkeypatch.delenv("NEXUSOPS_N8N_CHAT_URL", raising=False)
    client = authenticated_client(ui.create_app(client_factory=lambda: nullcontext(object())))
    called = []
    monkeypatch.setattr(postings, "publish_postings", lambda *args, **kwargs: called.append(args))
    monkeypatch.setattr(postings, "_posting_alias_target", lambda *args: "postings-index")
    draft = preview(client, POSTING, {"schema_id": postings.SCHEMA}).json()
    payload = {"draft_id": draft["draft_id"], "dataset_id": postings.IRAN_CE_POSTINGS_ID,
               "title": "Pilot"}
    approvals = [client.post("/api/review", json=payload).json() for _ in range(3)]

    def approve(review):
        return client.post("/api/publish", json={
            "review_id": review["review_id"],
            "artifact_digest": review["artifact_digest"], "approved": True,
        })

    now = ui.monotonic()
    monkeypatch.setattr(ui, "monotonic", lambda: now + 1801)
    assert approve(approvals[0]).status_code == 404
    monkeypatch.setattr(ui, "monotonic", lambda: now)
    assert approve(approvals[1]).status_code == 200
    assert approve(approvals[1]).status_code == 200
    assert approve(approvals[1]).json()["status"] == "published"
    assert approve(approvals[2]).status_code == 409
    assert len(called) == 1


def test_legacy_posting_publication_recovers_after_lost_alias_ack(monkeypatch, authenticated_client):
    from contextlib import nullcontext
    from tools.persian_ui import app as ui

    monkeypatch.delenv("NEXUSOPS_N8N_CHAT_URL", raising=False)
    alias = postings.IRAN_CE_POSTINGS_ID
    backing = {"index": alias + "__v_candidate"}
    es_client = SimpleNamespace(
        indices=SimpleNamespace(
            exists_alias=lambda name: name == alias,
            get_alias=lambda name: {backing["index"]: {"aliases": {name: {"is_write_index": True}}}},
        ),
        count=lambda index: {"count": 1},
    )
    client = authenticated_client(ui.create_app(client_factory=lambda: nullcontext(es_client)))
    draft = preview(client, POSTING, {"schema_id": postings.SCHEMA}).json()
    reviewed = client.post("/api/review", json={
        "draft_id": draft["draft_id"], "dataset_id": alias, "title": "Pilot",
    }).json()

    def publish_then_lose_ack(_client, dataset_id, document, *, on_candidate_ready=None):
        on_candidate_ready({
            "dataset_id": dataset_id, "alias": alias, "previous_index": alias + "__v_old",
            "candidate_index": backing["index"], "expected_count": document["row_count"],
            "incoming_count": document["row_count"],
        })
        raise RuntimeError("alias response was lost")

    monkeypatch.setattr(postings, "publish_postings", publish_then_lose_ack)
    approval = {"review_id": reviewed["review_id"],
                "artifact_digest": reviewed["artifact_digest"], "approved": True}
    assert client.post("/api/publish", json=approval).status_code == 502

    recovered = client.post("/api/publish/recover", json=approval)
    assert recovered.status_code == 200
    assert recovered.json()["recovered"] is True
    assert recovered.json()["backing_index"] == backing["index"]
    replay = client.post("/api/publish", json=approval)
    assert replay.status_code == 200
    assert replay.json() == recovered.json()


def test_legacy_dataset_publication_recovers_after_lost_document_ack(monkeypatch, authenticated_client):
    from contextlib import nullcontext
    from tools.persian_ui import app as ui

    monkeypatch.delenv("NEXUSOPS_N8N_CHAT_URL", raising=False)
    stored = {}
    es_client = SimpleNamespace(
        get=lambda index, id: {"_source": copy.deepcopy(stored[id])}
    )
    client = authenticated_client(ui.create_app(client_factory=lambda: nullcontext(es_client)))
    draft = preview(client, {"skill": "Python", "course": "Intro"}, {}).json()
    reviewed = client.post("/api/review", json={
        "draft_id": draft["draft_id"], "dataset_id": "legacy-recovery",
        "title": "Legacy", "skill_field": "skill", "course_field": "course",
    }).json()

    def publish_then_lose_ack(_client, dataset_id, document):
        stored[dataset_id] = copy.deepcopy(document)
        raise RuntimeError("document response was lost")

    monkeypatch.setattr(datasets, "publish", publish_then_lose_ack)
    approval = {"review_id": reviewed["review_id"],
                "artifact_digest": reviewed["artifact_digest"], "approved": True}
    assert client.post("/api/publish", json=approval).status_code == 502

    recovered = client.post("/api/publish/recover", json=approval)
    assert recovered.status_code == 200
    assert recovered.json()["recovered"] is True
    assert recovered.json()["backing_index"] == datasets.INDEX
    replay = client.post("/api/publish", json=approval)
    assert replay.status_code == 200
    assert replay.json() == recovered.json()


def test_changed_staged_content_is_rejected():
    from tools.persian_ui.posting_stage import PostingStage

    text = io.StringIO()
    writer = csv.DictWriter(text, fieldnames=list(POSTING))
    writer.writeheader()
    writer.writerow(POSTING)
    stage = PostingStage.parse(io.BytesIO(text.getvalue().encode()), {})
    stage._file.seek(0)
    line = stage._file.readline().replace(b"Developer", b"Developer changed")
    stage._file.seek(0)
    stage._file.write(line)
    stage._file.truncate()
    with pytest.raises(RuntimeError, match="content changed"):
        list(stage.records())


@pytest.mark.parametrize("batches,expected", [(["pilot"], "wrong"), (["pilot", "other"], "pilot")])
def test_di5_posting_review_rejects_mismatched_or_mixed_batch(batches, expected):
    from tools.persian_ui.posting_stage import PostingStage
    rows = [dict(POSTING, posting_id=f"p{i}", collection_batch=batch) for i, batch in enumerate(batches)]
    stage = PostingStage.from_records(rows, {}, columns=list(POSTING))
    try:
        with pytest.raises(ValueError, match="collection_batch"):
            stage.review(postings.IRAN_CE_POSTINGS_ID, "Pilot", collection_batch=expected)
        assert stage.review(postings.IRAN_CE_POSTINGS_ID, "Legacy")["row_count"] == len(rows)
    finally:
        stage._cleanup()
