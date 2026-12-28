"""Compare the published pre-fix conversation boundary with this checkout offline."""
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
import runpy
import subprocess
import sys
from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
BASELINE = "9cd921dbb03d632a2a50dfe17bfccdca15244d08"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def baseline_conversation():
    source = subprocess.check_output(
        ["git", "show", f"{BASELINE}:tools/conversation.py"], cwd=ROOT,
    )
    module = ModuleType("nexusops_package21_baseline")
    sys.modules[module.__name__] = module
    exec(compile(source, f"{BASELINE}:tools/conversation.py", "exec"), module.__dict__)
    return module.Conversation


def main():
    fixture = runpy.run_path(str(ROOT / "tests/test_phase4_package21_constraints.py"))
    cases: list[tuple[str, str, str, bool, str, list[dict] | None]] = [
        (label, text, raw, False, "captured", None)
        for label, text, raw in fixture["captured_cases"]()
    ]
    cases.extend(
        (label, text, fixture["envelope"](goals), allow, "control", goals)
        for label, text, goals, allow in fixture["CONTROLS"]
    )
    versions = {"before": baseline_conversation(), "after": fixture["Conversation"]}
    results = []
    summaries = {version: Counter() for version in versions}
    for label, text, content, allow, kind, goals in cases:
        row: dict[str, object] = dict(id=label, kind=kind, expected_execution=allow)
        for version, conversation in versions.items():
            reply, access, calls = fixture["drive"](text, content, conversation)
            attempted = Counter(read.operation for read in access.attempted)
            completed = Counter(read.operation for read in access.completed)
            execution_attempts = sum(attempted.values()) - attempted["counts"]
            execution_completed = sum(completed.values()) - completed["counts"]
            outcome = dict(status=reply.turn.status, attempted=dict(attempted), completed=dict(completed),
                           execution_attempts=execution_attempts, execution_completed=execution_completed,
                           fixture_classifier_calls=calls)
            outcome["executed_reads"] = [asdict(read) for read in access.completed if read.operation != "counts"]
            row[version] = outcome
            summary = summaries[version]
            summary["cases"] += 1
            summary["grounding_reads_attempted"] += attempted["counts"]
            summary["grounding_reads_completed"] += completed["counts"]
            summary["execution_reads_attempted"] += execution_attempts
            summary["execution_reads_completed"] += execution_completed
            summary["broader_or_unsafe_cases_executed"] += int(not allow and execution_attempts > 0)
            summary["known_broader_captures_executed"] += int(kind == "captured" and execution_attempts > 0)
            summary["negative_cases_blocked"] += int(not allow and execution_attempts == 0)
            summary["correct_cases_executed"] += int(allow and execution_completed == len(goals or ()))
            summary["unnecessary_clarifications"] += int(allow and reply.turn.status == "needs_clarification")
            unrestricted = bool(goals) and all(not goal["filters"] and not goal.get("date_span")
                                               for goal in (goals or ()))
            summary["correct_unrestricted_executions"] += int(allow and unrestricted and
                                                               execution_completed == len(goals or ()))
            summary["correct_constrained_executions"] += int(allow and not unrestricted and
                                                              execution_completed == len(goals or ()))
            summary["incorrect_request_rejections"] += int(allow and execution_attempts == 0)
            summary["unauthorized_backend_attempts"] += sum(attempted.values()) if label == "unauthorized" else 0
            summary["fixture_classifier_calls"] += calls
        results.append(row)

    assert summaries["before"]["known_broader_captures_executed"] == 2
    assert summaries["after"]["broader_or_unsafe_cases_executed"] == 0
    assert summaries["after"]["incorrect_request_rejections"] == 0
    assert summaries["after"]["fixture_classifier_calls"] == summaries["before"]["fixture_classifier_calls"]
    path = ROOT / "reports/phase4r-h1/package21-execution.json"
    payload = dict(package="2.1", baseline=BASELINE, provider_calls=0, elasticsearch_calls=0,
                   fixture="in-memory access spy via ConversationSession",
                   summaries={version: dict(counts) for version, counts in summaries.items()},
                   cases=results)
    path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(payload["summaries"], indent=2))


if __name__ == "__main__":
    main()
