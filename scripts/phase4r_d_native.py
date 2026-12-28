"""Diagnostic native proposal comparison. Model-selected functions have no handlers."""
from tools.analytics_engine.models import FilterCondition
import argparse
import json
from pathlib import Path
from time import monotonic

from scripts.phase4r_b_semantic_compare import load_cases, _step_expected
from tools.agent.llm_settings import load_v1_fallback_settings
from tools.conversation_gateway import ModelGateway


def request_variant(payload, path):
    schema = payload["format"]
    system, user = payload["messages"]
    # Preserve the registry catalogs and the exact same public argument schema.
    original = system["content"]
    catalog = []
    for marker in ("Reference catalog", "Data contracts", "Metric catalog", "Relationship catalog"):
        start = original.index("{", original.index(marker))
        value, _ = json.JSONDecoder().raw_decode(original[start:])
        catalog.append((marker, value))
    prompt = (
        "Interpret the user's analytical objectives in order. Preserve source, scope, "
        "literal evidence, exclusions and dates. Use only registered capabilities. "
        "Ask for clarification when required and decline protected or unsupported requests. "
        "Reference scope requires source, scope_span and classification_span. "
        "Filter values, goal_span and date_span quote the user. "
        + json.dumps(dict(catalog), ensure_ascii=False, separators=(",", ":"))
    )
    if "Prior query shape: " in original:
        context_start = original.index("Prior query shape: ") + len("Prior query shape: ")
        context, _ = json.JSONDecoder().raw_decode(original[context_start:])
        prompt += (" A verified query exists. For an explicit refinement preserve unchanged "
                   "constraints and propose only changed filters with continuation=refine. "
                   "Prior query shape: " + json.dumps(context, ensure_ascii=False))
    if path == "A":
        prompt += " Return a structured object with dialogue_acts, goals and reply."
    else:
        goal = schema["properties"]["goals"]["items"]
        payload.pop("format")
        payload["tools"] = [
            {"type": "function", "function": {
                "name": "propose_goal",
                "description": "Propose one registered analytical or retrieval operation. Call once per objective.",
                "parameters": goal,
            }},
            {"type": "function", "function": {
                "name": "respond",
                "description": "Respond to dialogue, ambiguity or an unsupported request.",
                "parameters": {"type": "object", "properties": {
                    key: schema["properties"][key] for key in ("dialogue_acts", "reply")
                }, "required": ["dialogue_acts", "reply"], "additionalProperties": False},
            }},
        ]
        prompt += " Use the proposal functions. A function call does not execute a read."
    payload["messages"] = [{**system, "content": prompt}, user]
    return payload


class Capture(ModelGateway):
    path: str
    tool_thinking: bool = False
    response: dict | None
    def _send(self, url, payload):
        if self.path != "B":
            payload = request_variant(payload, self.path)
        if self.path == "D" and self.tool_thinking:
            payload["think"] = True
        self.definition = payload.get("tools", payload.get("format"))
        self.prompt_chars = len(payload["messages"][0]["content"])
        raw = super()._send(url, payload)
        result = json.loads(raw)
        self.response = {key: result.get(key) for key in (
            "model", "message", "done_reason", "prompt_eval_count", "eval_count"
        )}
        self.response["message"].pop("thinking", None)
        return raw


def run(output, paths, *, unseen=False, tool_thinking=False, followup=False, retry_from=None):
    model = Capture(load_v1_fallback_settings())
    if model.settings.model != "qwen3:8b":
        raise ValueError("This diagnostic requires the approved Ollama model.")
    model.tool_thinking = tool_thinking
    report = {"tool_thinking": tool_thinking, "provider": "ollama", "model": model.settings.model, "definitions": {}, "turns": []}
    cases = load_cases()
    if unseen:
        fixture = Path("tests/phase4r_d_unseen.json")
        cases = [("tests/phase4a_architecture_cases.json", case)
                 for case in json.loads(fixture.read_text(encoding="utf-8"))]
    context = None
    seed = None
    if followup:
        cases = [(source, case) for source, case in cases if case.get("group") == "F"]
        from scripts.phase4r_d_score import Replay, seeded_session

        text = "Count job postings requiring Python in 2021."
        seed = {"text": text, "proposal": {
            "operation": "count", "dataset": "job_postings_synthetic_iran_ce",
            "scope": "operational", "goal_span": text, "date_field": "published_at",
            "date_span": "2021", "filters": [
                {"field": "skills", "operator": "eq", "value": "Python", "evidence": "Python"},
            ],
        }}
        session = seeded_session(Replay(model.settings), seed)
        previous = session.recall_last_verified()
        if previous is None or previous.turn.semantic is None or not previous.turn.semantic.resolved_goals:
            raise RuntimeError("Seeded session has no verified goal.")
        read = previous.turn.semantic.resolved_goals[0].read
        if read is None:
            raise RuntimeError("Seeded goal has no read request.")
        context = {"dataset": read.dataset, "operation": read.operation,
                   "filter_fields": sorted({condition.field for condition in read.filters if isinstance(condition, FilterCondition)})}
    retry_keys = None
    if retry_from is not None:
        previous = json.loads(retry_from.read_text(encoding="utf-8"))
        retry_keys = {(row["path"], row["fixture"], row["case"], row["step"])
                      for row in previous["turns"] if row["state"] == "blocked"}
    for path in paths:
        model.path = path
        for source, case in cases:
            for index in range(len(case.get("steps", [None]))):
                if retry_keys is not None and (path, source, case["id"], index) not in retry_keys:
                    continue
                expected = _step_expected(source, case, index)
                if followup and not index:
                    continue
                if index and not followup:
                    report["turns"].append({"path": path, "case": case["id"], "step": index,
                                            "fixture": source, "expected": expected,
                                            "state": "unexecuted_context"})
                    continue
                model.response = None
                start = monotonic()
                error = None
                try:
                    model.classify(expected["text"], context=context)
                except ValueError:
                    # For D the response contains calls, outside the existing
                    # classifier envelope. The native response is the evidence.
                    if path != "D":
                        error = model.last_semantic_diagnostics
                except RuntimeError as exc:
                    error = type(exc).__name__
                report["definitions"][path] = model.definition
                report["turns"].append({
                    "path": path, "fixture": source, "case": case["id"], "step": index,
                    "expected": expected, "context": context, "seed": seed, "state": "observed" if model.response else "blocked",
                    "native_response": model.response, "classifier_diagnostic": error,
                    "prompt_chars": model.prompt_chars,
                    "latency_ms": round((monotonic() - start) * 1000, 1),
                })
                scratch = output.with_suffix(".tmp")
                scratch.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
                scratch.replace(output)
                print(path, case["id"], flush=True)
    if report["turns"]:
        scratch = output.with_suffix(".tmp")
        scratch.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        scratch.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--paths", nargs="+", choices=("A", "B", "D"), default=("A", "B", "D"))
    parser.add_argument("--unseen", action="store_true")
    parser.add_argument("--tool-thinking", action="store_true")
    parser.add_argument("--followup", action="store_true")
    parser.add_argument("--retry-from", type=Path)
    args = parser.parse_args()
    run(args.output, args.paths, unseen=args.unseen, tool_thinking=args.tool_thinking, followup=args.followup, retry_from=args.retry_from)
