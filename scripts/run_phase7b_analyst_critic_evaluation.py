"""Run the frozen Phase 7B synthetic corpus through the existing V1 analyst/critic loop."""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from time import perf_counter
from statistics import mean, median
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.agent.analysis_reasoning import (  # noqa: E402
    retrieval_analysis_response_format, critic_response_format, run_analysis_loop,
    build_evidence_packet, validate_analysis_candidate,
)
from tools.agent.llm_settings import LLMSettings, load_v1_settings, load_v1_fallback_settings  # noqa: E402
from tools.agent.model_quota import QuotaSchedule  # noqa: E402
from tools.conversation_gateway import ModelGateway, ModelRateLimitError, ModelTransportUnavailable  # noqa: E402
from tools.persian_ui.app import build_v1_model_gateway  # noqa: E402

BASE = ROOT / "benchmarks" / "analysis_reasoning_cases.json"
SUPPLEMENT = ROOT / "benchmarks" / "phase7b_analyst_critic_cases.json"
TASK = "reasoning"
GROQ_EVALUATION_MODEL = "openai/gpt-oss-120b"
OLLAMA_EVALUATION_MODEL = "qwen3:8b"


def load_cases():
    base = json.loads(BASE.read_text(encoding="utf-8"))
    supplement = json.loads(SUPPLEMENT.read_text(encoding="utf-8"))
    return base["cases"] + supplement["cases"]


def as_evidence(case: dict) -> list[dict]:
    """Convert synthetic benchmark rows into the existing row-level evidence packet input."""
    grouped: dict[str, list[dict]] = {"real": [], "synthetic": []}
    for row in case["evidence"]:
        classification = row.get("classification", "synthetic")
        if classification not in grouped:
            raise ValueError(f"Invalid fixture classification for {case['id']}.")
        grouped[classification].append({**row, "classification": classification})
    evidence = []
    for classification, rows in grouped.items():
        if rows:
            evidence.append({
                "tool_name": "phase7b_synthetic_fixture",
                "data": {"status": "success_bounded", "classification": classification,
                         "warnings": list(case.get("limitations", [])), "results": rows},
            })
    return evidence


def _write(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _gateway(provider: str):
    if provider == "groq":
        quota_path = Path(os.environ.get("NEXUSOPS_V1_QUOTA_CHECKPOINT", "/state/v1-groq-quota.json"))
        quota = QuotaSchedule(quota_path)
        settings = load_v1_settings(TASK)
        if settings.provider != provider:
            raise ValueError(f"Configure NEXUSOPS_V1_{TASK.upper()}_PROVIDER=groq for this run.")
        if settings.model != GROQ_EVALUATION_MODEL:
            raise ValueError("The Groq reasoning candidate must be explicitly configured as openai/gpt-oss-120b.")
        fallback = load_v1_fallback_settings(TASK)
        return build_v1_model_gateway(settings, task=TASK, quota=quota,
                                      fallback_settings=fallback), settings
    if provider == "ollama":
        settings = load_v1_fallback_settings(TASK)
        if settings.model != OLLAMA_EVALUATION_MODEL:
            raise ValueError("The Ollama reasoning candidate must be qwen3:8b.")
        return ModelGateway(settings), settings
    raise ValueError("provider must be groq or ollama")


async def _run_case(case: dict, gateway, settings: LLMSettings, provider: str) -> dict:
    selected_model = settings.model
    evidence = as_evidence(case)
    packet, ids = build_evidence_packet(evidence)
    analyst_format = retrieval_analysis_response_format(provider, selected_model, sorted(ids))
    reviewer_format = critic_response_format(provider, selected_model)
    generation = []

    async def call(messages, response_format):
        started = perf_counter()
        content = await asyncio.to_thread(gateway.generate_structured, messages, response_format)
        latency_ms = round((perf_counter() - started) * 1000, 1)
        attempts = getattr(gateway, "last_attempts", ())
        if not attempts:
            usage = getattr(gateway, "last_structured_usage", {})
            attempts = ({"provider": settings.provider, "model": selected_model,
                         "outcome": "model_response", **usage},)
        try:
            parsed = json.loads(content)
            parseable = isinstance(parsed, dict)
        except (json.JSONDecodeError, TypeError):
            parsed, parseable = None, False
        role = response_format["json_schema"]["name"]
        record = {"role": role, "latency_ms": latency_ms, "parseable_object": parseable,
                  "response": parsed, "attempts": [dict(item) for item in attempts]}
        if role == "nexusops_retrieval_analysis":
            record["deterministic_issues"] = validate_analysis_candidate(
                parsed, ids, packet, require_classification=True)
        generation.append(record)
        return content

    result = await run_analysis_loop(
        case["question"], evidence,
        lambda messages: call(messages, analyst_format),
        review=lambda messages: call(messages, reviewer_format),
        max_repairs=1, require_classification=True,
    )
    candidate = result.get("candidate")
    validation = validate_analysis_candidate(candidate, ids, packet, require_classification=True)
    return {
        "case_id": case["id"], "language": case.get("language", "Persian"),
        "category": case.get("category", case.get("name")), "status": result.get("status"),
        "attempts": result.get("attempts"), "deterministic_issues": validation,
        "generation": generation, "candidate": candidate,
        "final_answer": result.get("answer"), "expected_insights": case.get("expected_insights", []),
        "forbidden_claims": case.get("forbidden_claims", []),
        "semantic_review": "pending_independent_review",
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("groq", "ollama"), required=True)
    parser.add_argument("--case", action="append", dest="case_ids")
    parser.add_argument("--report", required=True)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    cases = load_cases()
    selected = [case for case in cases if not args.case_ids or case["id"] in args.case_ids]
    unknown = set(args.case_ids or ()) - {case["id"] for case in selected}
    if unknown:
        parser.error("unknown case(s): " + ", ".join(sorted(unknown)))
    gateway, settings = _gateway(args.provider)
    model = settings.model
    path = Path(args.report)
    prior = json.loads(path.read_text(encoding="utf-8")) if args.resume and path.exists() else None
    if prior and (prior.get("provider"), prior.get("model")) != (args.provider, model):
        parser.error("existing checkpoint has different provider/model; choose another report")
    results = prior.get("results", []) if prior else []
    completed = {row["case_id"] for row in results if row.get("status") in {"verified", "rejected"}}
    payload = {"suite": "NexusOps Phase 7B analyst-critic full loop", "suite_version": "2.0",
               "provider": args.provider, "model": model, "started_at": prior.get("started_at") if prior else
               datetime.now(timezone.utc).isoformat(), "complete": False, "results": results,
               "semantic_review_policy": "Critic verdict is not independent ground truth; semantic review remains pending.",
               "limitations": ["All inputs are synthetic fixtures.", "A model-generated critic is not an independent evaluator."]}
    try:
        for case in selected:
            if case["id"] in completed:
                continue
            print(f"Starting {args.provider}/{model} {case['id']}", flush=True)
            try:
                row = asyncio.run(_run_case(case, gateway, settings, args.provider))
            except ModelRateLimitError as exc:
                payload["blocked"] = {"case_id": case["id"], "reason": "provider_cooldown_or_rate_limit",
                                      "retry_after_seconds": exc.retry_after}
                _write(path, payload)
                print(f"Paused at {case['id']} to respect provider retry delay.", flush=True)
                return 2
            except ModelTransportUnavailable:
                row = {"case_id": case["id"], "status": "transport_unavailable"}
                results.append(row)
                _write(path, payload)
                print(f"Paused at {case['id']}: provider transport unavailable.", flush=True)
                return 2
            results.append(row)
            completed.add(case["id"])
            _write(path, payload)
            print(f"Completed {case['id']}: {row['status']}; calls={len(row['generation'])}", flush=True)
    except KeyboardInterrupt:
        _write(path, payload)
        print("Interrupted; progress saved.", flush=True)
        return 130
    payload["complete"] = len(completed) == len(selected)
    payload["summary"] = {
        "planned_cases": len(selected), "completed_cases": len(completed),
        "verified_loop_results": sum(row.get("status") == "verified" for row in results),
        "rejected_loop_results": sum(row.get("status") == "rejected" for row in results),
        "deterministic_clean": sum(row.get("status") == "verified" and not row.get("deterministic_issues") for row in results),
        "initial_analyst_schema_and_deterministic_valid": sum(
            bool(row.get("generation")) and row["generation"][0].get("role") == "nexusops_retrieval_analysis"
            and row["generation"][0].get("parseable_object")
            and not row["generation"][0].get("deterministic_issues") for row in results),
        "repair_attempts": sum(row.get("attempts", 1) > 1 for row in results),
        "repair_loop_verified": sum(row.get("attempts", 1) > 1 and row.get("status") == "verified" for row in results),
        "critic_rejected_responses": sum(
            generation.get("role") == "nexusops_analysis_review"
            and (generation.get("response") or {}).get("passed") is False
            for row in results for generation in row.get("generation", [])),
        "generation_calls": sum(len(row.get("generation", [])) for row in results),
        "mean_generation_latency_ms": round(mean(generation["latency_ms"] for row in results
                                                    for generation in row.get("generation", [])
                                                    if isinstance(generation.get("latency_ms"), (int, float))), 1)
        if any("latency_ms" in generation for row in results for generation in row.get("generation", [])) else None,
        "median_generation_latency_ms": round(median(generation["latency_ms"] for row in results
                                                      for generation in row.get("generation", [])
                                                      if isinstance(generation.get("latency_ms"), (int, float))), 1)
        if any("latency_ms" in generation for row in results for generation in row.get("generation", [])) else None,
        "input_tokens": sum(attempt.get("input_tokens", 0) for row in results for generation in row.get("generation", [])
                            for attempt in generation.get("attempts", [])),
        "output_tokens": sum(attempt.get("output_tokens", 0) for row in results for generation in row.get("generation", [])
                             for attempt in generation.get("attempts", [])),
        "critic_ground_truth_status": "not_independently_measured",
    }
    payload["finished_at"] = datetime.now(timezone.utc).isoformat()
    _write(path, payload)
    print(json.dumps(payload["summary"], ensure_ascii=False), flush=True)
    return 0 if payload["complete"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
