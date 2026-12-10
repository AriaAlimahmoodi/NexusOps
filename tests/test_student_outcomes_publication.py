import copy
import hashlib
import json
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from scripts import generate_student_outcomes_iran_ce as generator
from scripts import publish_student_outcomes_iran_ce as publisher
from tools.dataset_registry import canonical_mapping, get_dataset_index
from tools.persian_ui import student_outcomes_chat as chat


@pytest.fixture
def pilot():
    return list(generator.generate(generator.load_config()))


@pytest.fixture
def pilot_file(pilot, tmp_path):
    p = tmp_path / "pilot.jsonl"
    content = "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in pilot).encode()
    assert hashlib.sha256(content).hexdigest() == publisher.PILOT_SHA256
    p.write_bytes(content)
    return p


def test_bad_digest_rejected(pilot_file):
    pilot_file.write_bytes(pilot_file.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="SHA-256"):
        publisher.load_pilot(pilot_file)


@pytest.mark.parametrize("corrupt", [False, True])
def test_publish_exact_readback_before_alias(pilot_file, monkeypatch, corrupt):
    alias = publisher.DATASET_ID
    docs, mappings = {}, {}
    actions_seen = []

    def create(index, mappings):
        create.mapping = mappings
        assert mappings["dynamic"] == "strict"
        docs[index] = {}
        return {"acknowledged": True}

    def flush(client, actions):
        assert len(actions) <= 200
        for a in actions:
            assert a["_op_type"] == "create" and a["_id"] == a["_source"]["record_id"]
            docs[a["_index"]][a["_id"]] = a["_source"]

    def scan(client, *, index, **kwargs):
        for i, (id, row) in enumerate(docs[index].items()):
            source = copy.deepcopy(row)
            if corrupt and i == 1316:
                source["data_classification"] = "real"
            yield {"_id": id, "_index": index, "_source": source}

    def promote(actions):
        index = actions[0]["add"]["index"]
        assert len(docs[index]) == 1317 and actions[0]["add"]["is_write_index"] is False
        actions_seen.extend(actions)
        return {"acknowledged": True}

    client = SimpleNamespace(indices=SimpleNamespace(
        exists_alias=lambda **kw: bool(actions_seen), exists=lambda **kw: False,
        create=create, refresh=lambda **kw: None, update_aliases=promote,
        get_mapping=lambda index: {index: {"mappings": create.mapping}},
        get_alias=lambda name: {actions_seen[0]["add"]["index"]: {
            "aliases": {alias: {"is_write_index": False}}}},
    ))
    monkeypatch.setattr(publisher, "_flush_actions", flush)
    monkeypatch.setattr(publisher, "scan", scan)
    if corrupt:
        with pytest.raises(RuntimeError, match="readback"):
            publisher.publish_pilot(client, pilot_file)
        assert not actions_seen
    else:
        assert publisher.publish_pilot(client, pilot_file)["status"] == "published"
        assert publisher.publish_pilot(client, pilot_file)["status"] == "already_present"
        assert len(actions_seen) == 1
        assert canonical_mapping(alias) == create.mapping
        assert get_dataset_index(alias, "synthetic") == alias
        with pytest.raises(ValueError):
            get_dataset_index(alias, "real")


def fake_scan(rows):
    def scan(client, *, index, query, **kwargs):
        assert index == chat.DATASET_ID
        def matches(row, f):
            op, operands = next(iter(f.items()))
            field, value = next(iter(operands.items()))
            x = row.get(field)
            if op == "term":
                return x == value
            if op == "terms":
                return x in value
            return x is not None and ("gte" not in value or x >= value["gte"]) and (
                "lte" not in value or x <= value["lte"])
        for row in rows:
            if all(matches(row, f) for f in query["query"]["bool"]["filter"]):
                yield {"_source": row}
    return scan


QUESTIONS = [
    "تا پایان ۳۱ دسامبر ۲۰۲۴ چند نفر در داده‌ها وضعیت ثبت‌شده دارند؟ به تفکیک مقطع و وضعیت تحصیلی بگو.",
    "میانگین رضایت درس CSE-112 و تعداد پاسخ‌دهندگان چقدر است؟",
    "اشتغال فارغ‌التحصیلان سال ۲۰۲۴ در پیگیری ۶ و ۱۲ ماهه چگونه است؟",
]


def test_explicit_chat_route_matches_generation_summary(pilot, monkeypatch):
    from tools.persian_ui.app import create_app

    monkeypatch.delenv("NEXUSOPS_N8N_CHAT_URL", raising=False)
    monkeypatch.setattr(chat, "scan", fake_scan(pilot))
    client = TestClient(create_app(client_factory=lambda: nullcontext(object())))
    expected = generator.query_examples(pilot)
    results = [client.post("/api/chat", json={"question": q, "dataset_id": chat.DATASET_ID})
               for q in QUESTIONS]
    assert all(r.status_code == 200 and "مصنوعی" in r.json()["answer"] for r in results)
    a, b, c = [r.json()["evidence"] for r in results]
    assert a["distinct_people"] == expected["distinct_people"] == 116
    assert a["degree_status"] == expected["degree_status"]
    assert b["respondents"] == 65 and b["mean_satisfaction_1_to_5"] == 3.0923
    assert b["program_id"] == chat.BSC and b["course_id"] == "CSE-112"
    assert c["employment"] == {str(k): v for k, v in expected["employment"].items()}


def test_feedback_deduplicates_and_requires_exact_program(pilot, monkeypatch):
    row = next(r for r in pilot if r.get("course_id") == "CSE-112")
    duplicate = {**row, "observed_on": "2025-12-31", "satisfaction_score": 5}
    wrong_scope = {**row, "program_id": "unrelated", "person_id": "other"}
    monkeypatch.setattr(chat, "scan", fake_scan([*pilot, duplicate, wrong_scope]))
    result = chat.answer_selected(object(), QUESTIONS[1])["evidence"]
    assert result["respondents"] == 65
    expected = round((201 - row["satisfaction_score"] + 5) / 65, 4)
    assert result["mean_satisfaction_1_to_5"] == expected
