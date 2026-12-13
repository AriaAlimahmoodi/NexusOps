from __future__ import annotations

import json
from pathlib import Path
import sys


ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "benchmarks" / "analysis_reasoning_cases.json"
sys.path.insert(0, str(ROOT))
from scripts.compare_analysis_models import (
    _successful_key, _write_report, analysis_schema_valid, build_report, forbidden_assertion_hits,
    select_models,
)
from scripts.rescore_analysis_report import rescore


def test_reasoning_suite_contains_six_distinct_analytical_scenarios():
    payload = json.loads(SUITE.read_text(encoding="utf-8"))
    cases = payload["cases"]
    ids = [case["id"] for case in cases]
    assert len(cases) >= 6
    assert len(ids) == len(set(ids))
    assert {"R01", "R02", "R03", "R04", "R05", "R06"} <= set(ids)


def test_comparison_supports_one_model_without_duplicate_calls():
    assert select_models("qwen3:8b") == ["qwen3:8b"]
    assert select_models("qwen3:8b", "qwen3:14b") == ["qwen3:8b", "qwen3:14b"]
    try:
        select_models("qwen3:8b", "qwen3:8b")
    except ValueError as exc:
        assert "distinct" in str(exc)
    else:
        raise AssertionError("Duplicate model calls must be rejected.")


def test_each_scenario_has_evidence_and_expected_insights():
    payload = json.loads(SUITE.read_text(encoding="utf-8"))
    for case in payload["cases"]:
        evidence_ids = {row["id"] for row in case["evidence"]}
        assert evidence_ids
        assert case["expected_insights"]
        assert case["forbidden_claims"]
        assert case["question"]


def test_model_comparison_runner_checks_phase7_claim_kinds():
    valid = {
        "answer": "Result interpretation.",
        "claims": [{"kind": "verified_fact", "text": "A cited value.", "evidence_ids": ["m1"]}],
        "limitations": [], "insufficient_evidence": False,
    }
    assert analysis_schema_valid(valid)
    valid["claims"][0].pop("kind")
    assert not analysis_schema_valid(valid)
    valid["claims"][0] = {"kind": "verified_fact", "text": "A cited value.", "evidence_ids": [["m1"]]}
    assert not analysis_schema_valid(valid)


def test_all_evidence_packets_are_explicitly_synthetic_fixtures():
    payload = json.loads(SUITE.read_text(encoding="utf-8"))
    assert "synthetic test fixtures" in payload["purpose"]


def test_report_checkpoint_tracks_partial_progress_and_summary():
    payload = json.loads(SUITE.read_text(encoding="utf-8"))
    row = {"case_id": "R01", "run": 1, "model": "qwen3:8b", "latency_ms": 1234,
           "schema_valid": True, "citations_valid": True, "forbidden_phrase_hits": []}
    report = build_report(payload, ["qwen3:4b", "qwen3:8b"], 1, [row], 12, False, {})
    assert report["progress"] == {"completed_calls": 1, "planned_calls": 12, "complete": False}
    assert report["summary"]["qwen3:8b"]["schema_valid_rate"] == 1.0
    assert _successful_key(row) == ("R01", 1, "qwen3:8b")
    assert _successful_key({**row, "status": "error"}) is None


def test_checkpoint_writer_replaces_atomically_and_can_be_read(tmp_path):
    target = tmp_path / "comparison.json"
    _write_report(target, {"progress": {"complete": False}, "results": []})
    assert json.loads(target.read_text(encoding="utf-8"))["progress"]["complete"] is False
    assert not target.with_suffix(".json.tmp").exists()


def test_negated_forbidden_phrase_is_not_counted_as_a_false_claim():
    phrase = "demand is increasing"
    assert forbidden_assertion_hits(
        "There is insufficient evidence to determine if demand is increasing.", [phrase]
    ) == []
    assert forbidden_assertion_hits("Demand is increasing.", [phrase]) == [phrase]


def test_r06_counterfactual_expected_order_matches_the_fixture():
    payload = json.loads(SUITE.read_text(encoding="utf-8"))
    case = next(row for row in payload["cases"] if row["id"] == "R06")
    gaps = {row["skill"]: round(row["market_share_pct"] - (3.60 if row["skill"] == "linux" else row["coverage_pct"]), 2)
            for row in case["evidence"]}
    assert gaps == {"git": 4.82, "sql server": 3.56, "linux": round(3.92 - 3.60, 2)}
    assert gaps["sql server"] > gaps["linux"]


def test_existing_report_can_be_rescored_without_calling_models(tmp_path):
    source = tmp_path / "old-report.json"
    output = tmp_path / "rescored.json"
    source.write_text(json.dumps({
        "models": ["qwen3:8b"], "repeat": 1,
        "settings": {"case_ids": ["R05"]},
        "progress": {"planned_calls": 1, "complete": True},
        "results": [{"model": "qwen3:8b", "case_id": "R05", "run": 1,
                     "latency_ms": 10, "schema_valid": True, "citations_valid": True,
                     "forbidden_phrase_hits": ["demand is increasing"],
                     "response": {"answer": "Insufficient evidence to determine if demand is increasing."}}],
    }), encoding="utf-8")
    updated = rescore(source, output)
    assert updated["summary"]["qwen3:8b"]["forbidden_phrase_hits"] == 0
    assert json.loads(output.read_text(encoding="utf-8"))["suite_version"] == "1.1"


def test_offline_rescore_detects_numeric_claims_absent_from_cited_evidence(tmp_path):
    source = tmp_path / "numeric-report.json"
    output = tmp_path / "numeric-rescored.json"
    source.write_text(json.dumps({
        "models": ["qwen3:8b"], "repeat": 1,
        "settings": {"case_ids": ["R05"]},
        "progress": {"planned_calls": 1, "complete": True},
        "results": [{"model": "qwen3:8b", "case_id": "R05", "run": 1,
                     "latency_ms": 10, "schema_valid": True, "citations_valid": True,
                     "response": {"answer": "Demand score is 999.", "claims": [
                         {"kind": "verified_fact", "text": "Demand score is 999.", "evidence_ids": ["t1"]}
                     ], "limitations": ["no time series"], "insufficient_evidence": False}}],
    }), encoding="utf-8")
    updated = rescore(source, output)
    result = updated["results"][0]
    assert result["numeric_grounding_valid"] is False
    assert result["full_contract_valid"] is False
    assert updated["summary"]["qwen3:8b"]["numeric_grounding_valid_rate"] == 0
