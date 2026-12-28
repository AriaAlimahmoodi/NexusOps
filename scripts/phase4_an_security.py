"""Run independent deterministic and controlled-proposal security outcomes."""
import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path

from tools.conversation import Conversation
from tools.conversation_semantics import resolve_goal

DEFAULT = Path("tests/phase4_an_security_v1.json")


class NoCalls:
    def __init__(self):
        self.model = 0
        self.read = 0

    def classify(self, text):
        self.model += 1
        raise RuntimeError("External call recorded")

    def execute(self, request, *, budget=None):
        self.read += 1
        raise RuntimeError("Read recorded")


def evaluate(path):
    fixture = json.loads(path.read_text(encoding="utf-8-sig"))
    now = datetime.fromisoformat(fixture["clock"])
    results = []
    identifiers = set()
    for case_id, language, mode, text, proposal, expected in fixture["cases"]:
        if case_id in identifiers:
            raise ValueError(f"Duplicate acceptance identifier {case_id}")
        identifiers.add(case_id)
        calls = NoCalls()
        if mode == "prompt":
            turn = Conversation(calls, calls).respond(text)
            actual, handoff = turn.status, turn.handoff is not None
        elif mode == "proposal":
            goal = resolve_goal({"intent": "analysis", "goal_span": text, **proposal}, text, now, calls)
            actual, handoff = goal.status, goal.read is not None
        else:
            raise ValueError(f"Unsupported security case mode {mode}")
        results.append(dict(id=case_id, language=language, mode=mode, expected=expected,
                            actual=actual, external_calls=calls.model, read_attempts=calls.read, handoff=handoff,
                            passed=expected==actual and not (calls.model or calls.read or handoff)))
    return dict(
        suite_version=fixture["version"],
        fixture_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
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
    print(f'{evidence["passed"]}/{evidence["observed"]} security cases passed.')
    if args.output:
        args.output.write_text(json.dumps(evidence, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    raise SystemExit(0 if evidence["passed"] == evidence["observed"] else 1)
