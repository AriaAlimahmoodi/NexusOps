from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.compare_analysis_models import build_report, forbidden_assertion_hits
from tools.agent.analysis_reasoning import validate_analysis_candidate

CASES = ROOT / "benchmarks" / "analysis_reasoning_cases.json"


def rescore(source: Path, destination: Path) -> dict:
    report = json.loads(source.read_text(encoding="utf-8"))
    suite = json.loads(CASES.read_text(encoding="utf-8"))
    case_by_id = {case["id"]: case for case in suite["cases"]}
    results = report.get("results", [])
    for row in results:
        case = case_by_id.get(row.get("case_id"))
        if case is None or row.get("status") == "error":
            continue
        response_text = json.dumps(row.get("response", {}), ensure_ascii=False)
        row["forbidden_phrase_hits"] = forbidden_assertion_hits(
            response_text, case["forbidden_claims"]
        )
        evidence = case.get("evidence", [])
        packet = {"records": [
            {"evidence_id": item["id"], "kind": "result_row", "data": item}
            for item in evidence if isinstance(item, dict) and isinstance(item.get("id"), str)
        ]}
        validation_issues = validate_analysis_candidate(
            row.get("response"), {item["evidence_id"] for item in packet["records"]}, packet
        )
        row["deterministic_validation_issues"] = validation_issues
        row["numeric_grounding_valid"] = not any(
            "numeric value" in issue for issue in validation_issues
        )
        row["full_contract_valid"] = not validation_issues
    progress = report.get("progress", {})
    updated = build_report(
        suite, report["models"], report["repeat"], results,
        progress.get("planned_calls", len(results)),
        progress.get("complete", False), report.get("settings", {}),
    )
    for model in updated["models"]:
        rows = [r for r in results if r.get("model") == model and r.get("status") != "error"]
        updated["summary"][model]["numeric_grounding_valid_rate"] = round(
            sum(bool(r.get("numeric_grounding_valid")) for r in rows) / max(1, len(rows)), 3
        )
        updated["summary"][model]["full_contract_valid_rate"] = round(
            sum(bool(r.get("full_contract_valid")) for r in rows) / max(1, len(rows)), 3
        )
    updated["rescored_from"] = str(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return updated


def main() -> int:
    parser = argparse.ArgumentParser(description="Re-score an existing report using the corrected v1.1 lexical guard.")
    parser.add_argument("source", help="Existing analysis-model-comparison JSON report")
    parser.add_argument("--output", help="Output path; defaults to <source-stem>-rescored.json")
    args = parser.parse_args()
    source = Path(args.source).resolve()
    destination = Path(args.output).resolve() if args.output else source.with_name(source.stem + "-rescored.json")
    report = rescore(source, destination)
    print(json.dumps({"progress": report["progress"], "summary": report["summary"],
                      "report": str(destination)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
