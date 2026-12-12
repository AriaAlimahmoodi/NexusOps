"""Execute independently labeled temporal interpretation cases without a model."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path

from tools.conversation_semantics import interpret_period

DEFAULT = Path("tests/phase4_an_temporal_v1.json")


def evaluate(path):
    fixture = json.loads(path.read_text(encoding="utf-8-sig"))
    now = datetime.fromisoformat(fixture["clock"])
    results = []
    identifiers = set()
    for case_id, language, text, expected in fixture["cases"]:
        if case_id in identifiers:
            raise ValueError(f"Duplicate acceptance identifier {case_id}")
        identifiers.add(case_id)
        try:
            period = interpret_period(text, now)
            actual = [value.isoformat() if value else None
                      for value in (period.start, period.end_exclusive)] if period else None
        except ValueError:
            actual = None
        results.append(dict(id=case_id, language=language, expression=text, expected=expected,
                            actual=actual, passed=expected==actual))
    return dict(
        suite_version=fixture["version"],
        fixture_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        mode="deterministic",
        clock=fixture["clock"],
        passed=sum(row["passed"] for row in results),
        observed=len(results),
        results=results,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", type=Path, default=DEFAULT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    evidence = evaluate(args.fixture)
    print(f'{evidence["passed"]}/{evidence["observed"]} deterministic temporal cases passed.')
    if args.output:
        args.output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    raise SystemExit(0 if evidence["passed"] == evidence["observed"] else 1)
