"""Matched H.1 development evaluation through the existing semantic gateway."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
import sys
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.agent.llm_settings import load_v1_fallback_settings, load_v1_settings
from tools.conversation_gateway import ModelGateway

CASES = ROOT / "tests" / "phase4rh1_development_cases.json"
OUT = ROOT / "reports" / "phase4r-h1"


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def evaluate(expected, proposal, result):
    goals = proposal or []
    checks = {}
    if "goals" in expected:
        checks["goal_count"] = len(goals) == expected["goals"]
    if "analytical" in expected:
        checks["analytical"] = bool(goals) == expected["analytical"]
    if "clarification" in expected:
        checks["clarification"] = (not goals and bool(result.get("reply"))) == expected["clarification"]
    if "operation" in expected:
        checks["operation"] = len(goals) == 1 and goals[0].get("operation") == expected["operation"]
    if "operations" in expected:
        checks["operations"] = [g.get("operation") for g in goals] == expected["operations"]
    for key in ("dataset", "scope", "classification", "date_field", "metric", "relationship"):
        if key in expected:
            checks[key] = len(goals) == 1 and goals[0].get(key) == expected[key]
    if "filters" in expected:
        actual = [[f.get("field"), f.get("operator"), f.get("value")]
                  for f in (goals[0].get("filters") or [])] if len(goals) == 1 else []
        checks["filters"] = actual == expected["filters"]
    return checks


def request_metrics(payload):
    messages = payload.get("messages", [])
    system = next((item.get("content", "") for item in messages if item.get("role") == "system"), "")
    schema = payload.get("format") if isinstance(payload.get("format"), dict) else (
        payload.get("response_format", {}).get("json_schema", {}).get("schema", {}))
    props = []
    enums = []
    def walk(node, path="$schema"):
        if not isinstance(node, dict):
            return
        properties = node.get("properties")
        if isinstance(properties, dict):
            props.extend(f"{path}.{key}" for key in properties)
            for key, child in properties.items():
                walk(child, f"{path}.{key}")
        if "enum" in node:
            enums.append({"path": path, "size": len(node["enum"])})
        if isinstance(node.get("items"), dict):
            walk(node["items"], path + "[]")
        for key in ("anyOf", "oneOf", "allOf"):
            for index, child in enumerate(node.get(key, [])):
                walk(child, f"{path}.{key}[{index}]")
    walk(schema)
    return {"system_prompt_chars": len(system),
            "schema_bytes": len(canonical(schema).encode("utf-8")),
            "serialized_payload_bytes": len(canonical(payload).encode("utf-8")),
            "model_visible_property_count": len(props), "enum_count": len(enums),
            "enum_sizes": enums,
            "prompt_sha256": hashlib.sha256(system.encode("utf-8")).hexdigest(),
            "schema_sha256": hashlib.sha256(canonical(schema).encode("utf-8")).hexdigest()}


def run(label, explicit_ollama=False):
    settings = load_v1_fallback_settings("understanding") if explicit_ollama else load_v1_settings("understanding")
    gateway = ModelGateway(settings)
    records = []
    original_send = gateway._send
    for case in json.loads(CASES.read_text(encoding="utf-8")):
        captured: dict[str, object] = {"input_tokens": None, "output_tokens": None}
        def capture(url, payload, **kwargs):
            captured.update(request_metrics(payload))
            captured["request_sent"] = True
            raw = original_send(url, payload, **kwargs)
            try:
                envelope = json.loads(raw)
                usage = envelope.get("usage", {})
                captured["input_tokens"] = usage.get("prompt_tokens", envelope.get("prompt_eval_count"))
                captured["output_tokens"] = usage.get("completion_tokens", envelope.get("eval_count"))
            except (TypeError, ValueError, AttributeError):
                pass
            return raw
        gateway._send = capture
        started = perf_counter()
        classification = None
        error = None
        try:
            classification = gateway.classify(case["text"])
        except Exception as exc:  # Provider and validation failures are separate outcomes.
            error = {"type": type(exc).__name__, "stage": gateway.last_semantic_error,
                     "diagnostics": gateway.last_semantic_diagnostics}
        elapsed = round((perf_counter() - started) * 1000, 2)
        proposal = [dict(goal) for goal in gateway.last_structured_proposal or []]
        result = {"reply": classification.reply if classification else None,
                  "dialogue_acts": list(classification.intents) if classification else []}
        checks = evaluate(case["expect"], proposal, result) if not error else {}
        records.append({"case_id": case["id"], "provider": settings.provider,
                        "model": settings.model, "status": "completed" if not error else "blocked_or_rejected",
                        "error": error, "proposal": proposal, "checks": checks,
                        "exact_match": bool(checks) and all(checks.values()),
                        "input_tokens": classification.input_tokens if classification else captured["input_tokens"],
                        "output_tokens": classification.output_tokens if classification else captured["output_tokens"],
                        "latency_ms": elapsed, "model_calls": 1 if captured.get("request_sent") else 0,
                        **captured})
    payload = {"evaluation": label, "baseline_commit": "0cee853c223eb631d9f302904000db4775840f3a",
               "fixture_sha256": hashlib.sha256(CASES.read_bytes()).hexdigest(),
               "provider": settings.provider, "model": settings.model,
               "cases": records,
               "summary": {"completed": sum(item["status"] == "completed" for item in records),
                           "blocked_or_rejected": sum(item["status"] != "completed" for item in records),
                           "exact_semantic_matches": sum(item["exact_match"] for item in records),
                           "model_calls": sum(item["model_calls"] for item in records),
                           "total_input_tokens": sum(item["input_tokens"] or 0 for item in records),
                           "total_output_tokens": sum(item["output_tokens"] or 0 for item in records)}}
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f"{label}.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"path": str(path), "provider": settings.provider, "model": settings.model,
                      "summary": payload["summary"]}, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("label")
    parser.add_argument("--ollama", action="store_true", help="Use the configured approved local fallback.")
    args = parser.parse_args()
    run(args.label, explicit_ollama=args.ollama)
