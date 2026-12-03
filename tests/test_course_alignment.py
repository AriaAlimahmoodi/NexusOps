import pytest

from tools.computational_engine.course_alignment import evaluate


def course(skills):
    return dict(program_id="CE", course_id="01", course_name="Programming",
                major="Computer Engineering", collection_batch="c", skills=skills)


def test_alignment_keeps_snapshots_separate_and_counts_unique_skills():
    jobs = [dict(collection_batch=b, skills=s) for b, s in
            [("a", ["python", "python"]), ("a", []), ("b", ["sql"])]]
    a, b = evaluate([course(["python", "net", "python"])], jobs)
    assert (a["observed_alignment_percent"], b["observed_alignment_percent"]) == (50, 0)
    assert (a["result"], b["result"]) == (None, None)
    assert a["postings_by_course_skill"] == {"net": 0, "python": 1}
    assert a["total_postings"] == 2


def test_unknown_and_out_of_scope():
    assert evaluate([course([])], [dict(collection_batch="a", skills=["x"])])[0]["result"] is None
    assert evaluate([course(["x"])], [dict(collection_batch="a", skills=[])])[0]["result"] is None
    assert evaluate([course(["x"])], [])[0]["result"] is None
    assert evaluate([dict(course([]), major="Computer Science")], []) == []


@pytest.mark.parametrize("major", [
    "نرم‌افزار", "مهندسی نرم افزار", "مهندسی كامپيوتر", "کامپیوتر",
    "شبكه", "هوش مصنوعی", "معماری سیستم‌های کامپیوتری",
    "مهندسی کامپیوتر – گرایش هوش مصنوعی",
    "Software Engineering", "Computer Networks", "Artificial Intelligence",
    "Computer Engineering (Software Engineering track)",
])
def test_computing_specializations_are_in_scope(major):
    rows = evaluate([dict(course(["python"]), major=major)], [
        dict(collection_batch="j", skills=["python"]),
    ])
    assert len(rows) == 1
    assert rows[0]["major"] == major
    assert rows[0]["observed_alignment_percent"] == 100


@pytest.mark.parametrize("major", [
    None, "", "Mechanical Engineering", "Civil Engineering - Network Structures",
    "مهندسی صنایع", "پزشکی شبکه", "Digital marketing with AI",
])
def test_unrelated_fields_are_not_admitted_by_substring(major):
    assert evaluate([dict(course(["python"]), major=major)], []) == []


def test_undated_specialization_evidence_is_visible_without_becoming_a_score():
    subject = dict(course([]), major="نرم‌افزار")
    statement = dict(program_id="CE", course_id="01", skill_id="graph_theory", term_status="undated")
    row, = evaluate([subject], [dict(collection_batch="j", skills=["graph_theory"])],
                    statements=[statement])
    assert row["course_evidence"] == [{**statement, "term": None}]
    assert row["documented_skills"] == []
    assert row["status"] == "insufficient_evidence"
    assert row["result"] is None
    assert row["limitation"] == "course_skill_evidence_requires_term_verification"


@pytest.mark.parametrize("recorded_term, expected_term", [
    (None, None), ("", None), ("  ", None), ("1403-01", "1403-01"),
])
def test_course_evidence_preserves_real_terms_and_returns_null_for_missing(recorded_term, expected_term):
    statement = dict(program_id="CE", course_id="01", skill_id="python", term_status="verified",
                     term=recorded_term)
    row, = evaluate([course([])], [dict(collection_batch="j", skills=["python"])],
                    statements=[statement])
    assert row["course_evidence"][0]["term"] == expected_term
    assert row["result"] == 0


@pytest.mark.parametrize("market_skills, numerator, percentage", [
    (["graph_theory", "graph_theory", "python"], 2, 100),
    (["graph_theory", "graph_theory"], 1, 50),
    (["sql"], 0, 0),
    ([], None, None),
])
def test_content_alignment_deduplicates_and_keeps_undated_evidence_out_of_formal_score(
    market_skills, numerator, percentage
):
    statements = [
        dict(program_id="CE", course_id="01", skill_id=skill, term_status="undated",
             source_phrase=f"Documented course topic: {skill}")
        for skill in ("graph_theory", "graph_theory", "python")
    ]
    row, = evaluate([dict(course([]), major="نرم‌افزار")],
                    [dict(collection_batch="j", skills=market_skills)], statements=statements)
    metric = row["content_alignment"]
    assert (metric["numerator"], metric["denominator"], metric["result"]) == (numerator, 2, percentage)
    assert metric["status"] == ("computed" if percentage is not None else "missing_market_skills")
    assert row["status"] == "insufficient_evidence"
    assert row["result"] is None
    assert all(item["term"] is None and item["term_status"] == "undated"
               for item in row["course_evidence"])


def test_live_report_queries_all_batches_and_keeps_legacy_evidence_separate():
    from unittest.mock import MagicMock, patch
    from tools.computational_engine.course_alignment import live_report
    import sys
    docs = {"curriculum_catalog_real": [dict(course(["python"]), major="نرم‌افزار")],
            "job_postings_real": [dict(collection_batch="j", skills=["python"])],
            "course_skill_evidence_real": [],
            "labor_market": [dict(skill="python")]}
    client = MagicMock()
    client.indices.exists.side_effect = lambda index: index in docs
    client.count.side_effect = lambda index: {"count": len(docs[index]), "_shards": {"failed": 0}}
    helpers = MagicMock()
    helpers.scan.side_effect = lambda client, index, **kw: ({"_source": doc} for doc in docs[index])
    with patch.dict(sys.modules, {"elasticsearch.helpers": helpers}):
        report = live_report(client)
    assert report["courses"][0]["result"] == 0
    assert report["courses"][0]["assessable_postings"] == 1
    assert report["courses"][0]["major"] == "نرم‌افزار"
    catalog_scans = [call for call in helpers.scan.call_args_list
                     if call.kwargs["index"] == "curriculum_catalog_real"]
    assert catalog_scans[0].kwargs["query"]["query"] == {"match_all": {}}
    assert report["auxiliary_evidence"]["labor_market"]["matching_documents_by_canonical_skill"] == {"python": 1}
    assert report["inventory"]["labor_market"]["used_in_score"] is False


def _denied():
    from elastic_transport import ApiResponseMeta, HttpHeaders, NodeConfig
    from elasticsearch import AuthorizationException

    meta = ApiResponseMeta(403, "1.1", HttpHeaders(), 0, NodeConfig("https", "localhost", 9200))
    return AuthorizationException("forbidden", meta, {})


@pytest.mark.parametrize("operation", ["exists", "count"])
def test_optional_inventory_403_keeps_course_alignment_available(monkeypatch, operation):
    from unittest.mock import MagicMock
    from tools.computational_engine.course_alignment import live_report

    docs = {
        "curriculum_catalog_real": [course(["python"])],
        "job_postings_real": [dict(collection_batch="j", skills=["python"])],
        "course_skill_evidence_real": [],
    }
    blocked = "labor_market_real"
    client = MagicMock()

    def exists(index):
        if index == blocked and operation == "exists":
            raise _denied()
        return index in docs or index == blocked

    def count(index):
        if index == blocked:
            raise _denied()
        return {"count": len(docs[index]), "_shards": {"failed": 0}}

    client.indices.exists.side_effect = exists
    client.count.side_effect = count
    monkeypatch.setattr("elasticsearch.helpers.scan", lambda client, index, **kwargs: (
        {"_source": doc} for doc in docs[index]
    ))

    report = live_report(client)
    assert report["inventory_limitations"] == {blocked: "read_access_denied"}
    assert blocked not in report["inventory"]
    assert report["courses"][0]["result"] == 0


@pytest.mark.parametrize("target,operation", [
    ("curriculum_catalog_real", "exists"),
    ("curriculum_catalog_real", "count"),
    ("curriculum_catalog_real", "missing"),
    ("job_postings_real", "exists"),
    ("job_postings_real", "count"),
    ("job_postings_real", "missing"),
    ("course_skill_evidence_real", "exists"),
    ("course_skill_evidence_real", "count"),
])
def test_required_inventory_failure_stops_course_alignment(target, operation):
    from unittest.mock import MagicMock
    from tools.computational_engine.course_alignment import live_report

    client = MagicMock()

    def exists(index):
        if index == target and operation == "exists":
            raise _denied()
        return index != target or operation != "missing"

    def count(index):
        if index == target and operation == "count":
            raise _denied()
        return {"count": 1, "_shards": {"failed": 0}}

    client.indices.exists.side_effect = exists
    client.count.side_effect = count
    with pytest.raises(RuntimeError, match=target):
        live_report(client)


def test_reviewed_zero_and_skill_aliases():
    jobs = [dict(collection_batch="j", skills=["Verilog", "Python"])]
    review = dict(program_id="CE", course_id="01", market_batch="j", reference="review",
                  role_scope_checked=True, skill_capture_checked=True, assessed_skills=["systemverilog"])
    assert evaluate([course(["System Verilog"])], jobs, [review])[0]["result"] == 100
    assert evaluate([course(["پایتون"])], jobs)[0]["result"] == 0


def test_candidate_export_preserves_rows_and_ignores_target_skill_for_selection():
    import csv
    import json
    import tempfile
    from pathlib import Path
    from scripts.audit_hardware_roles import audit
    from tools.adapters.mapped_source import build
    from tools.source_ingestion_preflight import audit_source_ingestion_preflight
    with tempfile.TemporaryDirectory() as d:
        source = Path(d) / "raw.csv"
        dest = Path(d) / "subset.csv"
        with source.open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(["RowNumber", "Jobpost_RawTitle", "Jobpost_SoftwareSkills",
                        "Jobpost_MainJobCategory", "Jobpost_ActivationTime_YEAR_MONTH"])
            for i, title in enumerate(["Firmware engineer", "Software engineer"], 1):
                w.writerow([i, title, json.dumps([{"TitleEn": "System Verilog"}]), "Engineering", "2023-01"])
        report = audit(source, dest)
        assert report["counts"]["read"] == 2 and report["counts"]["candidates"] == 1
        assert report["posting_counts_by_skill"] == {"systemverilog": 1}
        cfg = json.loads(Path("configs/mappings/jobvision-hardware.json").read_text())
        batch, opts = build(cfg, dest, "2026-11-20T00:00:00Z")
        check = audit_source_ingestion_preflight(*batch, **opts)
        assert check["valid_records"] == 1, check


def test_title_evidence_counts_each_posting_once():
    jobs = [
        dict(collection_batch="j", skills=["FPGA"], posting_title="FPGA developer"),
        dict(collection_batch="j", skills=[], posting_title="FPGA and System-Verilog engineer"),
        dict(collection_batch="j", skills=["fpga"], posting_title="Engineer"),
        dict(collection_batch="legacy", skills=["fpga"]),
    ]
    current, legacy = evaluate([course(["fpga", "systemverilog"])], jobs)
    assert current["posting_evidence_by_skill"]["fpga"] == dict(
        structured_skills=2, posting_title=2, both=1, unique_postings=3)
    assert current["postings_by_course_skill"] == {"fpga": 3, "systemverilog": 1}
    assert current["titles_checked"] == 3
    assert legacy["posting_evidence_by_skill"]["fpga"]["posting_title"] is None
