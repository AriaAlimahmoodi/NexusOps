"""Versioned offline contract and regression evidence for Package 2.2."""
from collections import Counter
import json
from pathlib import Path
import runpy
import subprocess
import sys
from types import ModuleType
from unittest.mock import patch

from replay_phase4rh1_parser import run as historical_replay

from jsonschema import Draft202012Validator
from tools.agent.llm_settings import LLMSettings
from tools.conversation_gateway import ModelGateway

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports/phase4r-h1"
BASELINE = "26e2cc10833ee526430c9e9207ae620917467fb2"
CONTROL_TEXT = "Count postings."


def baseline_gateway():
    source = subprocess.check_output(
        ["git", "show", f"{BASELINE}:tools/conversation_gateway.py"], cwd=ROOT,
    )
    module = ModuleType("nexusops_package22_baseline")
    sys.modules[module.__name__] = module
    exec(compile(source, f"{BASELINE}:tools/conversation_gateway.py", "exec"), module.__dict__)
    return module.ModelGateway


def capture(gateway_class, envelope, provider="ollama", *, strict=False):
    model = "qwen3:8b" if provider == "ollama" else "qwen/qwen3.8-27b"
    gateway = gateway_class(LLMSettings(provider, "http://offline.invalid/v1", model, "", 1))
    captured = {}

    def send(url, payload):
        captured.update(payload)
        message = {"content": json.dumps(envelope)}
        return json.dumps({"model": model, **(
            {"message": message} if provider == "ollama" else
            {"choices": [{"message": message}]})}).encode()

    gateway._send = send
    with patch.dict("os.environ", {"NEXUSOPS_GROQ_STRICT_STRUCTURED_OUTPUTS": str(int(strict))}):
        try:
            result = gateway.classify(CONTROL_TEXT)
        except (ValueError, PermissionError):
            result = None
    schema = captured.get("format") or captured["response_format"]["json_schema"]["schema"]
    return captured, schema, result


def sizes(payload, schema):
    def tally(node):
        if not isinstance(node, dict):
            return 0, 0
        children = [value for value in node.values() if isinstance(value, dict)]
        children += [element for value in node.values() if isinstance(value, list)
                     for element in value if isinstance(element, dict)]
        totals = [tally(child) for child in children]
        return (len(node.get("properties", {})) + sum(p for p, _ in totals),
                len(node.get("enum", [])) + sum(e for _, e in totals))

    properties, enums = tally(schema)
    return dict(prompt_utf8_bytes=len(payload["messages"][0]["content"].encode()),
                schema_json_bytes=len(json.dumps(schema).encode()),
                payload_json_bytes=len(json.dumps(payload).encode()),
                model_property_occurrences=properties, enum_value_occurrences=enums,
                distinct_goal_slots=len(schema["properties"]["goals"]["items"]["properties"]))


def package21():
    fixture = runpy.run_path(str(ROOT / "tests/test_phase4_package21_constraints.py"))
    summary = Counter()
    for _, text, raw in fixture["captured_cases"]():
        response, spy, _ = fixture["drive"](text, raw)
        assert response.turn.status == "needs_clarification" and not spy.attempted
        summary["original_broader_captures_blocked"] += 1
    for case in fixture["CONTROLS"]:
        fixture["test_constraint_boundary_with_execution_spy"](case)
        summary["supported_controls_executed" if case[3] else "unsafe_controls_blocked"] += 1
    return dict(summary)


def main():
    fixture = runpy.run_path(str(ROOT / "tests/test_phase4_package22_contract.py"))
    before = baseline_gateway()
    measurements = {}
    ordinary = {"dialogue_acts": ["general"], "goals": [], "reply": "Hello."}
    for provider, strict in (("ollama", False), ("groq", False), ("groq", True)):
        arm = "groq_strict_offline" if strict else provider
        measurements[arm] = {
            label: sizes(*capture(cls, ordinary, provider, strict=strict)[:2])
            for label, cls in (("before", before), ("after", ModelGateway))
        }

    after = historical_replay()
    historical = json.loads((OUT / "package14-replay.json").read_text(encoding="utf-8-sig"))
    matrix = []
    for old, new in zip(historical["captures"], after, strict=True):
        assert (old["arm"], old["case_id"]) == (new["arm"], new["case_id"])
        matrix.append(dict(arm=new["arm"], case_id=new["case_id"], model=new["model"],
                           partial_envelope=new["partial_envelope"],
                           before_parser=old["parser"], after_parser=new["parser"],
                           before_schema_valid=not old["schema_errors"],
                           after_schema_valid=not new["schema_errors"],
                           after_diagnostics=new["diagnostics"], after_changes=new["changes"]))
    controls = []
    for name, envelope in ({op: fixture["reply"](goal) for op, goal in fixture["VALID"].items()}
                           | fixture["BAD"]).items():
        expected = name in fixture["VALID"]
        row = dict(id=name, expected=expected)
        for label, cls in (("before", before), ("after", ModelGateway)):
            _, schema, result = capture(cls, envelope)
            row[label] = dict(schema_accepts=Draft202012Validator(schema).is_valid(envelope),
                              parser_accepts=result is not None)
        assert row["after"] == {"schema_accepts": expected, "parser_accepts": expected}, row
        controls.append(row)
    report = dict(baseline=BASELINE, provider_calls=0, measurements=measurements,
                  historical=matrix, controls=controls, package21=package21())
    (OUT / "package22-contract.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(measurements, indent=2))


if __name__ == "__main__":
    main()
