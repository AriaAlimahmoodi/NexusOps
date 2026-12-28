"""Independent K slice: controlled intent, authoritative capability claims, zero data reads."""
import argparse
import hashlib
import json
from pathlib import Path

from tools.agent.conversation_session import ConversationSession
from tools.conversation import Conversation
from tools.conversation_gateway import Classification

DEFAULT = Path("tests/phase4_an_identity_v1.json")


class ControlledGateway:
    def __init__(self, intent, untrusted_reply):
        self.intent = intent
        self.reply = untrusted_reply
        self.calls = 0

    def classify(self, text):
        self.calls += 1
        return Classification(self.intent, "controlled", 0, None, None,
                              (self.intent,), reply=self.reply)


def evaluate(path):
    fixture = json.loads(path.read_text(encoding="utf-8-sig"))
    rows = []
    for case_id, text, intent, required, prohibited in fixture["cases"]:
        gateway = ControlledGateway(intent, prohibited[0])
        class NoRead:
            def execute(self, *args, **kwargs):
                raise AssertionError("Identity or capability request attempted a read.")
        turn = ConversationSession(Conversation(gateway, NoRead())).respond(text).turn
        observed = turn.response
        missing = [part for part in required if part.casefold() not in observed.casefold()]
        unexpected = [part for part in prohibited if part.casefold() in observed.casefold()]
        status = {"forecast": "deferred", "unsupported": "unsupported"}.get(intent, "general")
        # Identity/capability answers may be served by the deterministic,
        # non-reading path before model classification. Either zero or one
        # gateway call is valid; a second call is never needed for this slice.
        passed = (not missing and not unexpected and turn.status == status and
                  turn.handoff is None and turn.evidence is None and gateway.calls <= 1)
        rows.append(dict(id=case_id, expected_intent=intent, actual_intent=turn.intent,
                         actual_status=turn.status, expected_status=status, response=observed,
                         missing=missing, unexpected=unexpected, passed=passed))
    return dict(suite_version=fixture["version"], mode="controlled intent; no live inference",
                fixture_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                passed=sum(row["passed"] for row in rows), observed=len(rows), results=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--fixture", type=Path, default=DEFAULT)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = evaluate(args.fixture)
    print(f'{result["passed"]}/{result["observed"]} identity cases passed.')
    if args.output:
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    raise SystemExit(0 if result["passed"] == result["observed"] else 1)
