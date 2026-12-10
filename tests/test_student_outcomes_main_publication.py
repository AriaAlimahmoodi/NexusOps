"""Capacity checks against the exact generated main file (set the file env var)."""
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from scripts import publish_student_outcomes_iran_ce as publisher
from tools.persian_ui import student_outcomes_chat as chat
from tests.test_student_outcomes_publication import QUESTIONS, fake_scan


@pytest.fixture
def main_file():
    path = os.getenv("NEXUSOPS_MAIN_OUTCOMES_TEST_FILE")
    if not path:
        pytest.skip("Set NEXUSOPS_MAIN_OUTCOMES_TEST_FILE to the exact reviewed main JSONL.")
    return Path(path)


class DiskCluster:
    def __init__(self, path, fault):
        self.db = sqlite3.connect(path)
        self.db.execute("CREATE TABLE docs (id TEXT PRIMARY KEY, body TEXT)")
        self.active = publisher.PILOT_INDEX
        self.fault = fault
        self.pilot = publisher._pilot_expected()
        self.staged = None
        self.writes = self.reads = self.promotions = 0
        self.indices = SimpleNamespace(
            exists_alias=lambda **kw: True, get_alias=self.get_alias, create=self.create,
            refresh=lambda **kw: None, get_mapping=self.get_mapping,
            update_aliases=self.promote,
        )

    def get_alias(self, name):
        return {self.active: {"aliases": {name: {"is_write_index": False}}}}

    def create(self, index, mappings):
        assert self.staged is None and mappings == publisher.outcomes_mapping()
        self.staged = index
        return {"acknowledged": True}

    def get_mapping(self, index):
        return {index: {"mappings": publisher.outcomes_mapping()}}

    def scan(self, *, index, **kwargs):
        assert index == publisher.PILOT_INDEX
        yield from ({"_id": k, "_index": index, "_source": v} for k,v in self.pilot.items())

    def count(self, index):
        assert index == self.staged
        return {"count": self.db.execute("SELECT COUNT(*) FROM docs").fetchone()[0],
                "_shards": {"failed": 0}}

    def flush(self, actions):
        assert len(actions) <= 200 and all(a["_op_type"] == "create" and a["_index"] == self.staged
                                           for a in actions)
        for action in actions:
            self.db.execute("INSERT INTO docs VALUES (?,?)",
                            (action["_id"], json.dumps(action["_source"])))
            self.writes += 1
            if self.fault == "partial" and self.writes == 401:
                raise RuntimeError("Injected partial bulk write")
        return len(actions)

    def mget(self, index, ids):
        assert index == self.staged and len(ids) <= 200
        hits = []
        for id in ids:
            body, = self.db.execute("SELECT body FROM docs WHERE id=?", (id,)).fetchone()
            row = json.loads(body)
            self.reads += 1
            if self.fault == "mismatch" and self.reads == 136055:
                row["data_classification"] = "real"
            hits.append({"_index": index, "_id": id, "found": True, "_source": row})
        return {"docs": hits}

    def promote(self, actions):
        assert self.active == publisher.PILOT_INDEX and self.reads == 136055
        assert actions == [
            {"remove": {"alias": publisher.DATASET_ID, "index": self.active, "must_exist": True}},
            {"add": {"alias": publisher.DATASET_ID, "index": self.staged, "is_write_index": False}},
        ]
        self.active = self.staged
        self.promotions += 1
        return {"acknowledged": True}


@pytest.mark.parametrize("fault", [None, "partial", "mismatch", "late_invalid"])
def test_main_publisher_full_contract(main_file, tmp_path, monkeypatch, fault):
    db = DiskCluster(tmp_path / "fake.sqlite", fault)
    monkeypatch.setattr(publisher, "scan", lambda c, **kw: c.scan(**kw))
    monkeypatch.setattr(publisher, "_flush_actions", lambda c, actions: c.flush(actions))
    path = main_file
    if fault == "late_invalid":
        path = tmp_path / "invalid.jsonl"
        with main_file.open("rb") as source, path.open("wb") as target:
            for n,line in enumerate(source, 1):
                if n == 136055:
                    row = json.loads(line)
                    row["observed_on"] = "2026-01-01"
                    line = (json.dumps(row, ensure_ascii=False) + "\n").encode()
                target.write(line)
        with path.open("rb") as stream:
            # Exercise row validation independently of the already-tested digest guard.
            monkeypatch.setattr(publisher, "MAIN_SHA256", hashlib.file_digest(stream, "sha256").hexdigest())
    try:
        if fault is None:
            result = publisher.publish_main(db, path)
            assert result["records"] == db.writes == db.reads == 136055
            assert db.promotions == 1
            assert Counter(json.loads(r[0])["record_type"] for r in db.db.execute(
                "SELECT body FROM docs")) == publisher.MAIN_COUNTS
            assert publisher.publish_main(db, path)["status"] == "already_present"
            assert db.promotions == 1 and len(db.pilot) == 1317
        else:
            error = {"partial": "partial bulk", "mismatch": "readback", "late_invalid": "chronology"}[fault]
            with pytest.raises((ValueError, RuntimeError), match=error):
                publisher.publish_main(db, path)
            assert db.active == publisher.PILOT_INDEX and db.promotions == 0
            assert db.writes == {"partial": 401, "mismatch": 136055, "late_invalid": 0}[fault]
            if fault == "late_invalid":
                assert db.staged is None
    finally:
        db.db.close()


def test_main_persian_analytics_and_unobserved_horizon(main_file, monkeypatch):
    with main_file.open(encoding="utf-8") as stream:
        rows = [json.loads(s) for s in stream]
    scan = fake_scan(rows)

    def scoped_scan(client, *, index, query, **kwargs):
        if index == "curriculum_catalog_national_real":
            assert query["query"] == {"term": {"course_id": "SCI-102"}}
            yield {"_source": {"program_id": chat.BSC, "course_id": "SCI-102"}}
        else:
            yield from scan(client, index=index, query=query, **kwargs)

    monkeypatch.setattr(chat, "scan", scoped_scan)
    status, satisfaction, employment = [chat.answer_selected(object(), q)["evidence"] for q in QUESTIONS]
    assert status["distinct_people"] == 11332
    assert (satisfaction["respondents"], satisfaction["mean_satisfaction_1_to_5"]) == (6069, 3.4281)
    assert len({(r["program_id"],r["course_id"]) for r in rows if r["record_type"] == "course_feedback"}) == 6
    empty = chat.answer_selected(object(), "رضایت درس SCI-102 چقدر است؟")
    assert empty["evidence"]["respondents"] == 0
    assert empty["evidence"]["mean_satisfaction_1_to_5"] is None
    assert "هیچ بازخوردی ثبت نشده" in empty["answer"]
    for h, expected in ((6, (1715,1408,603,805,307)), (12, (1715,1328,994,334,387))):
        assert tuple(employment["employment"][h][k] for k in (
            "eligible","observed","employed","no_job_observed","missing")) == expected
    later = chat.answer_selected(object(), "وضعیت اشتغال فارغ‌التحصیلان سال ۲۰۲۵ چگونه است؟")
    assert later["evidence"]["not_yet_eligible"][12] == 1898
    assert later["evidence"]["employment"][12]["eligible"] == 0
    assert later["evidence"]["employment_rate_pct_among_observed"][12] is None
    assert "نرخ اشتغال قابل محاسبه نیست" in later["answer"]
