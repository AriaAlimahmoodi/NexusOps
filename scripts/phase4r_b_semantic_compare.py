"""Run the frozen Phase 4R-B semantic subset through the canonical conversation path."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from time import monotonic
from uuid import uuid4

from scripts.phase4a_architecture_evaluation import projection as architecture_projection
from scripts.phase4a_stabilization_evaluation import project as full_projection
from tools.agent.conversation_session import ConversationSession
from tools.agent.llm_settings import load_v1_fallback_settings
from tools.analytical_access import ReadResult
from tools.conversation import Conversation
from tools.conversation_gateway import ModelGateway

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "tests" / "phase4r_b_semantic_subset.json"


class FixtureAccess:
    """Deterministic, in-memory evidence for turn/continuation contract checks only."""

    def execute(self, request, *, budget=None):
        trace = uuid4().hex
        if request.operation == "counts":
            data = {"counts": {str(index): 1 for index, _ in enumerate(request.facets)}}
        elif request.operation == "count":
            data = {"total_documents": 1}
        elif request.operation == "select":
            data = {"records": []}
        elif request.operation == "group":
            data = {"groups": []}
        else:
            return ReadResult("unsupported", request.operation, request.dataset, request.dataset,
                              request.scope, request.classification, {}, "documents", {}, (), False, {}, 0,
                              trace, 0)
        return ReadResult("success", request.operation, request.dataset, request.dataset,
                          request.scope, request.classification, {}, "documents", data,
                          request.filters, True, {"fixture": True}, 0, trace, 1)


def _read_fixture(relative):
    path = ROOT / relative
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    wanted = json.loads(MANIFEST.read_text(encoding="utf-8"))["fixture_hashes_sha256_lf"][relative]
    actual_digest = hashlib.sha256(raw).hexdigest()
    if actual_digest != wanted:
        raise ValueError(f"Frozen fixture digest changed: {relative} expected={wanted} actual={actual_digest}")
    value = json.loads(raw)
    return value["cases"] if isinstance(value, dict) else value


def load_cases():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    caches = {}
    cases = []
    for selected in manifest["cases"]:
        source = selected["fixture"]
        if source not in caches:
            caches[source] = {case["id"]: case for case in _read_fixture(source)}
        case = caches[source].get(selected["id"])
        if case is None:
            raise ValueError(f"Frozen case was not found: {source} {selected['id']}")
        cases.append((source, case))
    return cases


def _goal_view(goals, *, full):
    if full:
        return [full_projection(goal) for goal in goals]
    return [architecture_projection(goal, []) for goal in goals]


def _step_expected(source, case, index):
    if source.endswith("phase4a_architecture_cases.json"):
        expected = case["expected"]
        return {"text": case["text"], "status": expected["status"],
                "goal": expected["goal"], "shape": "single"}
    if source.endswith("phase4a_stabilization_cases.json"):
        expected = case["expected"]
        return {"text": case["text"], "status": expected["status"],
                "goals": expected["goals"], "shape": "full"}
    step = case["steps"][index]
    return {**step, "shape": "full"}


def _compare(actual, expected):
    if expected["shape"] == "single":
        expected_goal = expected.get("goal")
        observed_goal = actual["goals"][0] if len(actual["goals"]) == 1 else None
        return (len(actual["goals"]) == (0 if expected_goal is None else 1)
                and actual["status"] == expected["status"] and observed_goal == expected_goal)
    keys = [key for key in ("status", "semantic_status", "goals", "intents") if key in expected]
    return all(actual.get(key) == expected[key] for key in keys)


def evaluate(output: Path, label: str, model=None):
    if model is None:
        settings = load_v1_fallback_settings("understanding")
        if settings.model != "qwen3:8b":
            raise ValueError("Phase 4R-B comparison requires the approved Ollama qwen3:8b fallback.")
        model = ModelGateway(settings)
    settings = model.settings
    gateways = (model.primary, model.fallback) if isinstance(model, HybridModelGateway) else (model,)
    manifest_digest = hashlib.sha256(MANIFEST.read_bytes()).hexdigest()
    header = {"label": label, "provider": settings.provider, "model": settings.model,
              "fixture_manifest_sha256": manifest_digest}
    rows = []
    if output.exists():
        checkpoint = json.loads(output.read_text(encoding="utf-8"))
        if any(checkpoint.get(key) != value for key, value in header.items()):
            raise ValueError("Checkpoint does not match this comparison.")
        rows = checkpoint["completed_cases"]
    completed = {row["case_id"] for row in rows}
    for source, case in load_cases():
        fixture_name = Path(source).stem
        case_id = f"{fixture_name}:{case['id']}"
        if case_id in completed:
            continue
        steps = case.get("steps")
        if steps is None:
            if source.endswith("phase4a_architecture_cases.json"):
                steps = [{"text": case["text"]}]
            else:
                steps = [{"text": case["text"]}]
        conversation = Conversation(model, FixtureAccess())
        session = ConversationSession(conversation)
        turns = []
        for index, _ in enumerate(steps):
            wanted = _step_expected(source, case, index)
            # A shared gateway instance serves the selected cases. Clear the
            # previous call's telemetry so local bypasses cannot inherit it.
            for gateway in gateways:
                gateway.last_structured_usage = {}
                gateway.last_semantic_error = None
                gateway.last_structured_proposal = None
                gateway.last_semantic_diagnostics = None
            if isinstance(model, HybridModelGateway):
                model.last_attempts = ()
            before = monotonic()
            if case.get("group") in {"F", "G"}:
                reply = session.respond(wanted["text"])
                turn = reply.turn
            else:
                turn = conversation.respond(wanted["text"])
            duration_ms = round((monotonic() - before) * 1000, 1)
            semantic = turn.semantic
            goals = list(semantic.resolved_goals) if semantic else []
            full = wanted["shape"] == "full"
            actual = {
                "status": turn.status,
                "semantic_status": semantic.status if semantic else None,
                "intents": list(semantic.intents) if semantic else [],
                "goals": _goal_view(goals, full=full),
            }
            if wanted["shape"] == "single":
                expected_for_compare = {"status": wanted["status"], "goal": wanted["goal"], "shape": "single"}
            else:
                expected_for_compare = wanted
                # Legacy A–N expected statuses name the final user turn separately.
                if "status" not in expected_for_compare and case.get("group") in {"F", "G"}:
                    expected_for_compare["status"] = expected_for_compare.get("semantic_status")
            passed = _compare(actual, expected_for_compare)
            call = turn.model_call
            attempts = getattr(model, "last_attempts", ())
            observed_gateway = next((gateway for gateway in gateways
                                     if attempts and gateway.settings.provider == attempts[-1]["provider"]),
                                    gateways[0])
            turns.append({
                "attempts": attempts,
                "text": wanted["text"], "expected": {k: v for k, v in wanted.items() if k != "shape"},
                "actual": actual, "passed": passed,
                "provider": call.provider if call else None,
                "model": call.model if call else None,
                "latency_ms": call.duration_ms if call else duration_ms,
                "input_tokens": call.input_tokens if call else None,
                "output_tokens": call.output_tokens if call else None,
                # Gateway diagnostics survive failed classification too; keeping
                # them unconditionally makes parser rejection distinguishable
                # from a missing model call in the frozen comparison.
                "proposal": (list(call.goals) if call else
                             observed_gateway.last_structured_proposal),
                "diagnostics": observed_gateway.last_semantic_diagnostics,
                "semantic_error": observed_gateway.last_semantic_error,
                "structured_usage": observed_gateway.last_structured_usage,
            })
        rows.append({"case_id": case_id, "fixture": source, "group": case.get("group"),
                     "state": "completed", "passed": all(turn["passed"] for turn in turns),
                     "turns": turns, "evidence_mode": "in_memory_fixture_only"})
        output.parent.mkdir(parents=True, exist_ok=True)
        scratch = output.with_suffix(output.suffix + ".tmp")
        scratch.write_text(json.dumps({**header, "completed_cases": rows},
                                      ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        scratch.replace(output)
        print(case_id, rows[-1]["passed"], flush=True)
    print(f"completed={len(rows)} passed={sum(row['passed'] for row in rows)} failed={sum(not row['passed'] for row in rows)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--label", required=True, choices=("before", "after"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--hybrid", action="store_true")
    args = parser.parse_args()
    if args.hybrid:
        from scripts.phase4a_model_evaluation import RuntimeGateway
        from scripts.resume_phase4a import exclusive_run
        from tools.agent.llm_settings import GROQ_OPENAI_BASE_URL, LLMSettings
        from tools.agent.model_failover import HybridModelGateway
        from tools.agent.model_quota import QuotaSchedule

        quota_dir = ROOT / "reports" / "phase4-hybrid"
        quota_dir.mkdir(parents=True, exist_ok=True)
        fallback = load_v1_fallback_settings()
        if fallback.model != "qwen3:8b":
            raise ValueError("The frozen comparison requires the approved fallback.")
        with exclusive_run(quota_dir / "groq-phase4.lock"):
            primary = RuntimeGateway(
                LLMSettings("groq", GROQ_OPENAI_BASE_URL, "qwen/qwen3.8-27b", "", 40),
                quota=QuotaSchedule(quota_dir / "groq-phase4-quota.json"),
            )
            evaluate(args.output, args.label, HybridModelGateway(primary, ModelGateway(fallback)))
    else:
        evaluate(args.output, args.label)
