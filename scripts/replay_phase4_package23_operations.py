"""Offline Package 2.3 handoff, archive replay and payload parity evidence."""
from collections import Counter
import json
from pathlib import Path
import runpy
import subprocess
import sys
from types import ModuleType
from unittest.mock import patch

from replay_phase4rh1_parser import run as parser_replay
from replay_phase4rh1_resolution import captures as resolver_replay

from tools.agent.llm_settings import LLMSettings
from tools.agent.semantic_execution import compile_semantic_plan
from tools.conversation_gateway import ModelGateway, OPERATION_CONTRACTS
from tools.metric_registry import METRIC_REGISTRY

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports/phase4r-h1"
BASELINE = "42dca9e1253ee29a3b24ec45a432560ef4275df9"


def load(name):
    return json.loads((OUT / name).read_text(encoding="utf-8-sig"))


def baseline_gateway():
    source = subprocess.check_output(
        ["git", "show", f"{BASELINE}:tools/conversation_gateway.py"], cwd=ROOT,
    )
    module = ModuleType("nexusops_package23_baseline")
    sys.modules[module.__name__] = module
    exec(compile(source, f"{BASELINE}:tools/conversation_gateway.py", "exec"), module.__dict__)
    return module.ModelGateway


def payload(cls, provider, strict, context):
    model = "qwen3:8b" if provider == "ollama" else "qwen/qwen3.8-27b"
    gateway = cls(LLMSettings(provider, "http://offline.invalid/v1", model, "", 1))
    captured = {}

    def send(url, body):
        captured.update(body)
        message = {"content": json.dumps({"dialogue_acts": [], "goals": [], "reply": None})}
        return json.dumps({"model": model, **({"message": message} if provider == "ollama" else
                           {"choices": [{"message": message}]})}).encode()

    gateway._send = send
    with patch.dict("os.environ", {"NEXUSOPS_GROQ_STRICT_STRUCTURED_OUTPUTS": str(int(strict))}):
        gateway.classify("Count postings.", context=context)
    return json.dumps(captured).encode()


def main():
    metric_diff = subprocess.check_output(
        ["git", "diff", "--name-only", BASELINE, "--", "tools/metric_registry.py",
         "tools/agent/phase5_metrics.py", "tools/computational_engine"], cwd=ROOT,
    )
    assert not metric_diff and len(METRIC_REGISTRY) == 21
    before = baseline_gateway()
    snapshots = []
    for provider, strict in (("ollama", False), ("groq", False), ("groq", True)):
        for context in (None, {"dataset": "job_postings_synthetic_iran_ce",
                               "operation": "count", "filter_fields": ["skills"]}):
            old, new = (payload(cls, provider, strict, context) for cls in (before, ModelGateway))
            assert old == new
            snapshots.append(dict(provider=provider, strict=strict, contextual=context is not None,
                                  byte_identical=True, payload_bytes=len(new)))

    fixture = runpy.run_path(str(ROOT / "tests/test_phase4_package23_operations.py"))
    for op in OPERATION_CONTRACTS:
        fixture["test_authoritative_operation_passes_gateway_resolver_and_compiler"](op)
    matrix = {}
    for op, (text, dataset, slots, status, plan, step) in fixture["MATRIX"].items():
        contract = OPERATION_CONTRACTS[op]
        matrix[op] = dict(intent=contract.intent, legacy_intents=list(contract.legacy_intents),
                          slots=list(contract.slots), semantic_status=status, plan_status=plan, step_type=step)

    prior = load("package15-replay.json")
    controls = {row["id"]: row for row in prior["controls"]}
    original = controls["complete_rank"]
    inputs = [{k: v for k, v in goal.items() if k != "intent"} for goal in original["input_proposals"]]
    turn, _ = fixture["build"](original["text"], inputs)
    goal, = turn.semantic.resolved_goals
    assert goal.operation == "rank" and compile_semantic_plan(turn.semantic).status == "ready"
    rank = dict(before_issue=original["goal_results"][0]["issue"], before_plan=original["plan_status"],
                after_semantic_operation=goal.operation, after_typed_anchor=goal.read.operation,
                after_plan="ready", ranking=goal.ranking.__dict__,
                date_conditions=[(f.field, f.operator.value, f.value) for f in goal.read.filters])

    current = parser_replay()
    expected = load("package22-contract.json")["historical"]
    for old, new in zip(expected, current, strict=True):
        assert (old["arm"], old["case_id"], old["after_parser"]) == (new["arm"], new["case_id"], new["parser"])
    historical = resolver_replay({"captures": current})
    historical_counts = Counter(row["eligibility"] for row in historical)
    before_after = []
    for old, new in zip(prior["captures"], historical, strict=True):
        assert (old["arm"], old["case_id"]) == (new["arm"], new["case_id"])
        before_after.append(dict(arm=new["arm"], case=new["case_id"], parser=new["parser"],
                                 before_plan=old.get("plan_status"), after_plan=new.get("plan_status"),
                                 before_issues=[g["issue"] for g in old.get("goal_results", [])],
                                 after_issues=[g["issue"] for g in new.get("goal_results", [])]))

    guards = runpy.run_path(str(ROOT / "tests/test_phase4_package21_constraints.py"))
    for case in guards["captured_cases"]():
        guards["test_captured_broader_reads_are_blocked"](case)
    for case in guards["CONTROLS"]:
        guards["test_constraint_boundary_with_execution_spy"](case)
    proof = dict(baseline=BASELINE, provider_calls=0, elasticsearch_calls=0,
                 wire_parity=snapshots, operations=matrix, known_rank_control=rank,
                 archived_parser_dispositions_reproduced=len(current),
                 archived_resolver_eligibility=dict(historical_counts),
                 archived_before_after=before_after, package21_controls=len(guards["CONTROLS"]),
                 package21_captures=len(guards["captured_cases"]()), unchanged_phase5_contracts=len(METRIC_REGISTRY))
    (OUT / "package23-handoff.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({key: value for key, value in proof.items()
                      if key not in {"archived_before_after", "operations"}}, indent=2))


if __name__ == "__main__":
    main()
