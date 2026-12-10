import copy
import csv
import io
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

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


def test_preview_and_review_keep_postings_and_legacy_compatible(monkeypatch):
    from tools.persian_ui.app import create_app

    monkeypatch.delenv("NEXUSOPS_N8N_CHAT_URL", raising=False)
    client = TestClient(create_app())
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
    assert datasets.MAX_BYTES == 2097152 and datasets.MAX_ROWS == 10000


@pytest.mark.parametrize("corrupt", [False, True])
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
        for action in actions:
            assert action["_op_type"] == "create"
            stored[action["_id"]] = action["_source"]
        events.append("bulk")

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
    document = postings.review_postings({"rows": [POSTING], "source": {}}, alias, "Pilot")
    if corrupt:
        with pytest.raises(RuntimeError, match="readback"):
            postings.publish_postings(client, alias, document)
        assert events == ["stage", "bulk", "refresh", "readback"]
    else:
        postings.publish_postings(client, alias, document)
        assert events == ["stage", "bulk", "refresh", "readback", "promote"]
