import json
from pathlib import Path

from scripts.run_v1_diverse_live import DATASET, check_count


def test_diverse_manifest_has_valid_unique_cases_and_prior_parents():
    manifest = json.loads((Path(__file__).resolve().parents[1] /
                           "configs/acceptance/v1_diverse_live.json").read_text(encoding="utf-8"))
    seen = set()
    for case in manifest["cases"]:
        assert case["id"] not in seen
        assert case.get("parent") is None or case["parent"] in seen
        assert case["kind"] in {"count", "followup", "clarify", "isolation", "rank", "memory"}
        if case["kind"] in {"count", "followup"}:
            assert case["skill"]
        if case["kind"] == "followup":
            assert case["parent"] and isinstance(case["year"], int)
        seen.add(case["id"])
    assert len(seen) >= 8


def test_count_acceptance_rejects_incomplete_or_wrong_scope():
    evidence = dict(dataset=DATASET, scope="operational", classification="synthetic",
                    complete=True, trace_id="trace", data={"total_documents": 42})
    assert check_count({"status": "verified", "evidence": [evidence]}, 42)
    for change in ({"complete": False}, {"classification": "real"}, {"trace_id": ""}):
        assert not check_count({"status": "verified", "evidence": [{**evidence, **change}]}, 42)
    assert not check_count({"status": "verified", "evidence": [evidence]}, 41)
