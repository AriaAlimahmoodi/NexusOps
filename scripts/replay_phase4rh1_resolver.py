"""Deterministically replay captured H.1 proposals through resolve_goal()."""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.conversation_semantics import resolve_goal

OUT = ROOT / "reports" / "phase4r-h1"
CASES = {item["id"]: item for item in json.loads(
    (ROOT / "tests" / "phase4rh1_development_cases.json").read_text(encoding="utf-8"))}
INTENTS = {"count": "count", "select": "analysis", "group": "analysis", "retrieve": "analysis",
           "rank": "rank", "metric": "analysis", "relationship": "analysis", "compare": "compare",
           "forecast": "forecast"}


def replay(label):
    source = json.loads((OUT / f"{label}.json").read_text(encoding="utf-8"))
    results = []
    for record in source["cases"]:
        case = CASES[record["case_id"]]
        goals = record.get("proposal") or []
        if record.get("error"):
            results.append({"case_id": record["case_id"], "gateway_status": "parser_rejected",
                            "gateway_diagnostics": record["error"].get("diagnostics"),
                            "resolved_goals": []})
            continue
        if not goals:
            dialogue = record.get("dialogue_acts", [])
            ordinary = case["expect"].get("analytical") is False
            ready = ordinary and any(act in dialogue for act in ("general", "greeting", "identity", "capabilities"))
            results.append({"case_id": record["case_id"], "gateway_status": "accepted",
                            "dialogue_only": True, "planner_ready": False, "dialogue_complete": ready,
                            "semantic_capability": "dialogue" if ready else "unresolved",
                            "resolved_goals": []})
            continue
        resolved = []
        for proposal in goals:
            goal = dict(proposal)
            operation = goal.get("operation")
            goal["intent"] = INTENTS.get(operation, "unknown") if isinstance(operation, str) else "unknown"
            try:
                result = resolve_goal(goal, case["text"], datetime(2026, 12, 13, tzinfo=timezone.utc),
                                      access=None, require_goal_span=True)
                resolved.append({"status": result.status, "issue": result.issue,
                                 "planner_ready": result.planner_ready,
                                 "runtime_capability": result.runtime_capability,
                                 "operation": result.operation, "dataset": result.dataset,
                                 "scope": result.scope, "classification": result.classification,
                                 "metrics": [name for name, _ in result.metrics],
                                 "relationship": result.relationship,
                                 "period_count": len(result.periods)})
            except Exception as exc:
                resolved.append({"status": "resolver_error", "issue": type(exc).__name__})
        results.append({"case_id": record["case_id"], "gateway_status": "accepted",
                        "planner_ready": len(resolved) == len(goals) and all(x.get("planner_ready") for x in resolved),
                        "resolved_goals": resolved})
    path = OUT / f"resolver-replay-{label}.json"
    payload = {"evaluation": f"{label}-deterministic-resolver-replay",
               "model_calls": 0, "reference_time": "2026-12-13T00:00:00Z",
               "access": "None; entity grounding that requires a read is explicitly not accepted",
               "source_evidence": f"{label}.json", "cases": results,
               "summary": {"gateway_accepted": sum(x["gateway_status"] == "accepted" for x in results),
                           "gateway_parser_rejected": sum(x["gateway_status"] == "parser_rejected" for x in results),
                           "planner_ready": sum(bool(x.get("planner_ready")) for x in results),
                           "dialogue_complete": sum(bool(x.get("dialogue_complete")) for x in results),
                           "full_contract_ready": sum(bool(x.get("planner_ready") or x.get("dialogue_complete")) for x in results),
                           "unresolved_or_incomplete": sum(not bool(x.get("planner_ready") or x.get("dialogue_complete")) for x in results)}}
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"path": str(path), "summary": payload["summary"]}))


if __name__ == "__main__":
    for name in sys.argv[1:] or ("baseline", "candidate", "candidate-v2"):
        replay(name)
