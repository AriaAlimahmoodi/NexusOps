"""Run independent evidence and style projections without a language provider."""
import argparse
import hashlib
import json
from pathlib import Path

from scripts.phase4_an_memory import evidence
from tools.agent.evidence_presentation import render_outcome
from tools.agent.semantic_execution import ExecutionOutcome, StepOutcome

DEFAULT = Path("tests/phase4_an_presentation_v1.json")


def evaluate(path):
    fixture = json.loads(path.read_text(encoding="utf-8-sig"))
    rows = []
    identifiers = set()
    for case_id, language, style, status, steps, required, prohibited in fixture["cases"]:
        if case_id in identifiers:
            raise ValueError(f"Duplicate acceptance identifier {case_id}")
        identifiers.add(case_id)
        reads = tuple(StepOutcome(index,evidence(operation,data,
                                                 classification=data.get("_classification","synthetic"),
                                                 scope=data.get("_scope","operational")))
                      for index,(operation,data) in enumerate(steps))
        outcome = ExecutionOutcome("fixture-request","fixture-session","fixture-trace",status,reads,
                                   complete=status=="success",requests=len(reads))
        actual = render_outcome(outcome,language=language,style=style)
        missing = [part for part in required if part not in actual]
        unexpected = [part for part in prohibited if part in actual]
        rows.append(dict(id=case_id, language=language, style=style, required=required, prohibited=prohibited,
                         actual=actual, missing=missing, unexpected=unexpected, passed=not missing and not unexpected))
    return dict(suite_version=fixture["version"], mode="controlled execution outcome",
                fixture_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                passed=sum(row["passed"] for row in rows), observed=len(rows), results=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", type=Path, default=DEFAULT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    evidence_rows = evaluate(args.fixture)
    print(f'{evidence_rows["passed"]}/{evidence_rows["observed"]} presentation cases passed.')
    if args.output:
        args.output.write_text(json.dumps(evidence_rows,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    raise SystemExit(0 if evidence_rows["passed"] == evidence_rows["observed"] else 1)
