"""Replay a small diagnostic subset, then score independently frozen stabilized goals."""
import argparse
from dataclasses import asdict
import json
from pathlib import Path
from time import sleep
from scripts.phase4a_architecture_evaluation import projection
from scripts.phase4a_model_evaluation import RuntimeGateway
from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.agent.llm_settings import LLMSettings
from tools.analytical_access import AnalyticalAccess
from tools.conversation import Conversation

ROOT = Path("docs/architecture")
FROZEN = Path("tests/phase4a_stabilization_cases.json")


def project(goal):
    # Goal order preserves the user's order. Exchangeable field/filter lists
    # currently use exact order. An implicit Phase 3 limit canonicalizes to 25.
    result: dict = projection(goal, [])
    result.update(metrics=[list(metric) for metric in goal.metrics], status=goal.status,
                  limit=goal.read.limit if goal.read else None,
                  sort=[[s.field, s.order.value] for s in goal.read.sort] if goal.read else [],
                  format=goal.output_format)
    return result


def evaluate(cases, access, model, output, *, replay=False, quota=None, hybrid=False):
    if hybrid and quota is not None:
        raise ValueError("Hybrid gateway owns its primary quota; do not pace twice.")
    rows = json.loads(output.read_text(encoding="utf-8-sig")) if output.exists() else []
    originals = {case["id"]: case for case in cases}
    for row in rows:
        case = originals[row["id"]]
        if row["text"] != case["text"] or row["expected"] != case["expected"]:
            raise ValueError("Checkpoint does not match the frozen fixture.")
    done = {row["id"] for row in rows if row.get("observed", {}).get("status") not in {None, "infrastructure_failure"}}
    for case in cases:
        if case["id"] in done:
            continue
        previous = next((row for row in rows if row["id"] == case["id"]), None)
        if quota:
            if quota.delay > 60:
                print(f"PAUSED: quota retry in {quota.delay:.0f} seconds", flush=True)
                break
            sleep(quota.delay)
        first = turn = Conversation(model, access).respond(case["text"])
        if quota is None and not hybrid and first.status == "infrastructure_failure" and not getattr(model, "last_rate_limit", False):
            sleep(62)
            turn = Conversation(model, access).respond(case["text"])
        semantic = turn.semantic
        if semantic is None:
            raise RuntimeError("Expected a semantic result for this evaluation.")
        goals = semantic.resolved_goals
        observed = {"status": turn.status, "goals": [project(goal) for goal in goals]}
        expected = case["expected"]
        comparable = observed if not replay else {"status":turn.status,
                        "goal":projection(goals[0], []) if len(goals)==1 else None}
        rows = [row for row in rows if row["id"] != case["id"]]
        rows.append({**case,"observed":observed,"exact":comparable==expected,
                     "issues":[goal.issue for goal in goals],
                     "first_status":first.status,"intents":list(semantic.intents),
                     "proposal":asdict(turn.model_call) if turn.model_call else None})
        if hybrid:
            rows[-1]["first_status"] = previous.get("first_status", first.status) if previous else first.status
            rows[-1]["routing"] = list(model.last_attempts)
            rows[-1]["provider_quota"] = model.primary.quota.state if model.primary.quota else {}
            rows[-1]["attempt_count"] = (previous.get("attempt_count", 1) if previous else 0) + 1
        if quota:
            call = turn.model_call
            usage = ((call.input_tokens or 0) + (call.output_tokens or 0)) if call else 0
            quota.observe(getattr(model, "quota_headers", {}), used_tokens=usage,
                          limited=model.last_rate_limit, retry_after=model.retry_after_seconds,
                          dimension=getattr(model, "quota_dimension", None))
            rows[-1]["first_status"] = previous.get("first_status", first.status) if previous else first.status
            rows[-1]["provider_quota"] = quota.state
            rows[-1]["provider_http_status"] = getattr(model, "last_http_status", None)
            rows[-1]["attempt_count"] = (previous.get("attempt_count", 1) if previous else 0) + 1
        scratch = output.with_suffix(".tmp")
        scratch.write_text(json.dumps(rows,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
        scratch.replace(output)
        print(case["id"],turn.status,rows[-1]["exact"],flush=True)

        if hybrid and turn.status == "infrastructure_failure":
            print("PAUSED: no usable provider response; checkpoint retained.", flush=True)
            break

        if getattr(model, "last_rate_limit", False):
            print("PAUSED: provider rate limit.", flush=True)
            print("RETRY_AFTER_SECONDS:", getattr(model, "retry_after_seconds", None), flush=True)
            break

        if quota is None and not hybrid:
            sleep(18)


def replay_resolver(access):
    """Reuse validated live proposals to measure resolver-only changes without model calls."""
    from tools.conversation_gateway import Classification

    class CapturedGateway:
        def __init__(self, proposal):
            self.proposal = proposal

        def classify(self, text):
            props = self.proposal
            if props is None:
                raise RuntimeError("The live attempt did not capture a proposal.")
            arrays = {key: tuple(props[key]) for key in
                      ("intents", "entities", "constraints", "periods", "metrics", "relationships", "goals")}
            return Classification(**(props | arrays))

    data = json.loads((ROOT / "nexusops-v1-phase4a-stabilization-evaluation.json").read_text(encoding="utf-8"))
    results = []
    for case in data:
        if case["proposal"] is None:
            continue
        turn = Conversation(CapturedGateway(case["proposal"]), access).respond(case["text"])
        semantic = turn.semantic
        if semantic is None:
            raise RuntimeError("Expected a semantic result for this evaluation.")
        observed = {"status": turn.status, "goals": [project(goal) for goal in semantic.resolved_goals]}
        results.append(dict(id=case["id"], text=case["text"], first_exact=case["exact"],
                            expected=case["expected"], observed=observed, exact=observed==case["expected"],
                            issues=[goal.issue for goal in semantic.resolved_goals]))
    output = ROOT / "nexusops-v1-phase4a-stabilization-resolver-replay.json"
    output.write_text(json.dumps(results, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(sum(row["exact"] for row in results), "exact resolver replays out of", len(results))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--controls", action="store_true")
    parser.add_argument("--resolver-replay", action="store_true")
    parser.add_argument("--output", type=Path, help="New checkpoint file; historical evidence remains unchanged.")
    args = parser.parse_args()
    historical = json.loads((ROOT/"nexusops-v1-phase4a-architecture-evaluation.json").read_text(encoding="utf-8"))
    replay_ids = {"en-02","en-03","en-04","en-09","en-14","fa-05"}
    replay_cases = [{k:row[k] for k in ("id","text","language","expected")} for row in historical if row["id"] in replay_ids]
    gateway = RuntimeGateway(LLMSettings("groq","https://api.groq.com/openai/v1","qwen/qwen3.8-27b","",40))
    with _reader("nexusops-local-mcp-1") as transport:
        access = AnalyticalAccess(ElasticsearchAdapter(transport))
        if args.resolver_replay:
            replay_resolver(access)
        elif args.output:
            cases = Path("tests/phase4a_stabilization_controls_cases.json") if args.controls else FROZEN
            evaluate(json.loads(cases.read_text(encoding="utf-8")), access, gateway, args.output)
        elif args.controls:
            controls = Path("tests/phase4a_stabilization_controls_cases.json")
            evaluate(json.loads(controls.read_text(encoding="utf-8")),access,gateway,
                     ROOT/"nexusops-v1-phase4a-stabilization-controls.json")
        else:
            evaluate(replay_cases,access,gateway,ROOT/"nexusops-v1-phase4a-stabilization-replay.json",replay=True)
            evaluate(json.loads(FROZEN.read_text(encoding="utf-8")),access,gateway,
                     ROOT/"nexusops-v1-phase4a-stabilization-evaluation.json")
