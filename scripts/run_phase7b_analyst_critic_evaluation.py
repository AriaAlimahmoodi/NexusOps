"""Run the frozen Phase 7B synthetic corpus through the existing V1 analyst/critic loop."""
from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.agent.analysis_reasoning import (  # noqa: E402
    retrieval_analysis_response_format, critic_response_format, run_analysis_loop,
    build_evidence_packet, validate_analysis_candidate,
)
from tools.agent.llm_settings import load_v1_settings, load_v1_fallback_settings  # noqa: E402
from tools.agent.model_quota import QuotaSchedule  # noqa: E402
from tools.conversation_gateway import ModelGateway, ModelRateLimitError, ModelTransportUnavailable  # noqa: E402
from tools.persian_ui.app import build_v1_model_gateway  # noqa: E402

BASE = ROOT / "benchmarks" / "analysis_reasoning_cases.json"
SUPPLEMENT = ROOT / "benchmarks" / "phase7b_analyst_critic_cases.json"
TASK = "reasoning"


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
        fallback = load_v1_fallback_settings(TASK)
        return build_v1_model_gateway(settings, task=TASK, quota=quota,
                                      fallback_settings=fallback), settings
    if provider == "ollama":
        settings = load_v1_fallback_settings(TASK)
        return ModelGateway(settings), settings
    raise ValueError("provider must be groq or ollama")


async def _run_case(case: dict, gateway, settings: object, provider: str) -> dict:
    selected_model = settings.model
    analyst_format = retrieval_analysis_response_format(provider, selected_model)
    reviewer_format = critic_response_format(provider, selected_model)
    generation = []

    async def call(messages, response_format):
        content = await asyncio.to_thread(gateway.generate_structured, messages, response_format)
        attempts = getattr(gateway, "last_attempts", ())
        if not attempts:
            usage = getattr(gateway, "last_structured_usage", {})
            attempts = ({"provider": settings.provider, "model": selected_model,
                         "outcome": "model_response", **usage},)
        generation.append({"role": response_format["json_schema"]["name"],
                           "attempts": [dict(item) for item in attempts]})
        return content

    result = await run_analysis_loop(
        case["question"], as_evidence(case),
        lambda messages: call(messages, analyst_format),
        review=lambda messages: call(messages, reviewer_format),
        max_repairs=1, require_classification=True,
    )
    packet, ids = build_evidence_packet(as_evidence(case))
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
        "critic_ground_truth_status": "not_independently_measured",
    }
    payload["finished_at"] = datetime.now(timezone.utc).isoformat()
    _write(path, payload)
    print(json.dumps(payload["summary"], ensure_ascii=False), flush=True)
    return 0 if payload["complete"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
