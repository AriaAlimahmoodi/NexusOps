from copy import deepcopy
from types import SimpleNamespace

import pytest

from tools import national_witness_publisher as publisher


def build_case(monkeypatch, fault=None, readonly=False):
    old, catalog = "evidence-old", "catalog-old"
    active = {publisher.ALIAS: old, publisher.CATALOG: catalog}
    docs = {old: {}, catalog: {}}
    options = {publisher.ALIAS: {"is_write_index": False} if readonly else {}, publisher.CATALOG: {}}
    promotions = []
    calls = []
    sha = "a" * 64
    phrase = "آشنایی بااسیلسکوپ"
    constraint = "انتخاب با توجه به امکانات موجود"
    unity = "کار عملی با موتور یونیتی"

    def hit(index, id, source, seq=0):
        return {"_index": index, "_id": id, "_source": source, "_seq_no": seq, "_primary_term": 1}

    def row(course, skill):
        return dict(zip(publisher.FIELDS, (publisher.PROGRAM, course, skill)))

    courses = ["CSE-331"] + [f"C-{i}" for i in range(316)]
    for i, course in enumerate(courses + ["SCI-107"] + [f"unmatched-{i}" for i in range(18)]):
        text = f"{phrase} {constraint}" if course == "SCI-107" else unity
        docs[catalog][course] = hit(catalog, course, {
            "program_id": publisher.PROGRAM, "course_id": course, "syllabus_text_fa": text,
            "source_document": "bs-cse.pdf", "source_document_sha256": sha,
            "syllabus_source_pages": [38] if course == "SCI-107" else [191],
        }, i)
    citation = {"source_phrase": "bibliography", "matched_literal": "unity",
                "pdf_page_start": 191, "pdf_page_end": 193, "syllabus_source_pages": 3}
    for i in range(853):
        id = publisher.CORRECT_ID if i == 0 else f"opaque-{i}"
        source = row(courses[i % 317], "unity" if i == 0 else f"skill-{i}")
        source["extra_unregistered_source"] = {"data": [None, False, 0]}
        if i == 0:
            source.update(citation)
        docs[old][id] = hit(old, id, source, i)

    def scan(client, *, index, **kwargs):
        calls.append(("scan", index))
        for doc in docs[index].values():
            item = deepcopy(doc)
            if fault == "readback" and index not in (old, catalog) and item["_id"] == "opaque-10":
                item["_source"]["extra_unregistered_source"] = "corrupted"
            yield item

    def init(index, mappings):
        docs[index] = {}
        calls.append(("stage", index))
        return {"acknowledged": True}

    def create(index, id, document):
        if id in docs[index] or fault == "conflict":
            raise RuntimeError("create conflict")
        docs[index][id] = hit(index, id, deepcopy(document))

    def bulk(client, actions):
        for action in actions:
            assert action["_op_type"] == "create"
            index, id = action["_index"], action["_id"]
            assert id not in docs[index]
            docs[index][id] = hit(index, id, deepcopy(action["_source"]))

    def update(index, id, doc):
        docs[index][id]["_source"].update(deepcopy(doc))
        if fault == "source_during_stage":
            docs[old]["opaque-10"]["_source"]["extra_unregistered_source"] = "drift"
        if fault == "option_drift":
            options[publisher.ALIAS] = {}
        if fault == "alias_during_stage":
            active[publisher.ALIAS] = "unexpected-target"

    def promote(actions):
        remove, add = actions
        assert remove["remove"] == {"index": old, "alias": publisher.ALIAS, "must_exist": True}
        active[publisher.ALIAS] = add["add"]["index"]
        options[publisher.ALIAS] = {k: v for k, v in add["add"].items() if k not in ("index", "alias")}
        promotions.append(actions)
        return {"acknowledged": True}

    client = SimpleNamespace(
        indices=SimpleNamespace(
            exists_alias=lambda name: name in active,
            get_alias=lambda name: {active[name]: {"aliases": {name: options[name]}}},
            get_mapping=lambda index: {index: {"mappings": {"dynamic": "strict"}}},
            create=init, refresh=lambda index: None, update_aliases=promote,
        ), create=create, update=update,
    )
    manifest = {
        "target_alias": publisher.ALIAS, "active_index": old, "baseline_count": 853,
        "expected_after_approved_addition_and_correction": 854,
        "expected_course_pairs": {"before": 317, "after": 318, "national_catalog_total": 336},
        "addition": {"key": row("SCI-107", "oscilloscope_operation"),
                     "proposed_id": publisher.ADD_ID, "current_values": None,
                     "catalog_identity": publisher._version(docs[catalog]["SCI-107"]),
                     "scope_constraint": constraint,
                     "proposed_values": {**row("SCI-107", "oscilloscope_operation"),
                         "data_classification": "real", "source_document": "bs-cse.pdf",
                         "source_document_sha256": sha, "source_phrase": phrase,
                         "pdf_page_start": 38, "pdf_page_end": 38, "syllabus_source_pages": [38]}},
        "corrections": [{"key": row("CSE-331", "unity"),
                         "identity": publisher._version(docs[old][publisher.CORRECT_ID]),
                         "current_values": citation,
                         "proposed_values": {"source_phrase": unity, "matched_literal": "یونیتی",
                                             "pdf_page_start": 191, "pdf_page_end": 191,
                                             "syllabus_source_pages": [191]}}],
    }
    if fault == "precondition":
        docs[old][publisher.CORRECT_ID]["_seq_no"] += 1
    if fault == "duplicate_key":
        docs[old]["opaque-10"]["_source"].update(manifest["addition"]["key"])
    monkeypatch.setattr(publisher, "scan", scan)
    monkeypatch.setattr(publisher, "_flush_actions", bulk)
    return client, manifest, docs, active, promotions, calls


def invoke(client, manifest):
    return publisher.publish_national_witness_manifest(
        client, manifest, collection_batch="review-test", observed_at="2026-12-11T00:00:00Z")


def test_exact_snapshot_and_atomic_promotion(monkeypatch):
    client, manifest, docs, aliases, promotions, _ = build_case(monkeypatch)
    before = deepcopy(docs["evidence-old"])
    result = invoke(client, manifest)
    assert result["documents"] == 854 and result["covered_national_courses"] == 318
    assert len(promotions) == 1 and aliases[publisher.ALIAS] == result["index"]
    assert docs["evidence-old"] == before
    staged = docs[result["index"]]
    assert set(staged) - set(before) == {publisher.ADD_ID}
    assert [id for id in before if before[id]["_source"] != staged[id]["_source"]] == [publisher.CORRECT_ID]
    assert staged[publisher.CORRECT_ID]["_source"] == {
        **before[publisher.CORRECT_ID]["_source"], **manifest["corrections"][0]["proposed_values"]}
    assert "با توجه به امکانات موجود" in staged[publisher.ADD_ID]["_source"]["source_phrase"]


@pytest.mark.parametrize(("fault", "error"), [
    ("precondition", "document drifted"),
    ("duplicate_key", "already exists"),
    ("conflict", "create conflict"),
    ("readback", "readback mismatch"),
    ("source_during_stage", "source changed"),
    ("alias_during_stage", "alias or options drifted"),
])
def test_failure_never_promotes(monkeypatch, fault, error):
    client, manifest, _, aliases, promotions, calls = build_case(monkeypatch, fault)
    with pytest.raises(RuntimeError, match=error):
        invoke(client, manifest)
    assert promotions == []
    assert aliases[publisher.ALIAS] == ("unexpected-target" if fault == "alias_during_stage" else "evidence-old")
    if fault in {"precondition", "duplicate_key"}:
        assert not any(action == "stage" for action, _ in calls)


def test_explicit_readonly_alias_is_preserved(monkeypatch):
    client, manifest, _, aliases, promotions, _ = build_case(monkeypatch, readonly=True)
    invoke(client, manifest)
    add = promotions[0][1]["add"]
    assert add["is_write_index"] is False
    assert client.indices.get_alias(name=publisher.ALIAS)[aliases[publisher.ALIAS]] == {
        "aliases": {publisher.ALIAS: {"is_write_index": False}}}


def test_readonly_option_drift_prevents_promotion(monkeypatch):
    client, manifest, _, aliases, promotions, _ = build_case(
        monkeypatch, fault="option_drift", readonly=True
    )
    with pytest.raises(RuntimeError, match="alias or options drifted"):
        invoke(client, manifest)
    assert not promotions and aliases[publisher.ALIAS] == "evidence-old"
