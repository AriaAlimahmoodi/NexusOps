"""Run frozen semantic cases through the real service with paced, checkpointed requests."""
import argparse
import json
from pathlib import Path
from time import sleep

from scripts.phase4a_model_evaluation import RuntimeGateway
from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.agent.llm_settings import LLMSettings
from tools.analytical_access import AnalyticalAccess
from tools.conversation import Conversation

ROOT = Path("docs/architecture")
CASES = Path("tests/phase4a_architecture_cases.json")


def projection(goal, logic):
    read = goal.read
    filters = []
    for condition in read.filters if read else ():
        children = getattr(condition, "conditions", (condition,))
        if len(children) > 1:
            logic.append(condition.logic.value)
        filters.extend([item.field, item.operator.value, item.value] for item in children)
    return dict(dataset=goal.dataset, operation=goal.operation, classification=goal.classification,
                scope=goal.scope, fields=list(read.fields) if read else [], keys=list(read.keys) if read else [],
                filters=[f for f in filters if f[1] not in {"gte", "lt"}],
                dates=[f[2] for f in filters if f[1] in {"gte", "lt"}],
                metrics=[m for m, _ in goal.metrics], relationship=goal.relationship,
                entities=[e.canonical for e in goal.entities])


def run(cases, output, delay):
    model = RuntimeGateway(LLMSettings("groq", "https://api.groq.com/openai/v1", "qwen/qwen3.8-27b", "", 40))
    rows = json.loads(output.read_text(encoding="utf-8")) if output.exists() else []
    completed = {row["id"] for row in rows}
    with _reader("nexusops-local-mcp-1") as client:
        access = AnalyticalAccess(ElasticsearchAdapter(client))
        for case in cases:
            if case["id"] in completed:
                continue
            turn = Conversation(model, access).respond(case["text"])
            first = turn.status
            if first == "infrastructure_failure":
                sleep(62)
                turn = Conversation(model, access).respond(case["text"])
            logic = []
            semantic = turn.semantic
            if semantic is None:
                raise RuntimeError("Expected a semantic result for this evaluation.")
            goals = [projection(goal, logic) for goal in semantic.resolved_goals]
            observed = dict(status=turn.status, goal=goals[0] if len(goals) == 1 else None)
            call = turn.model_call
            rows.append({**case, "first_status": first, "observed": observed, "goals":goals, "logic":logic,
                         "exact": observed == case["expected"], "intents":list(semantic.intents),
                         "issues":[g.issue for g in semantic.resolved_goals],
                         "model": {"latency_ms":call.duration_ms, "input_tokens":call.input_tokens,
                                   "output_tokens":call.output_tokens} if call else None})
            temporary = output.with_suffix(".tmp")
            temporary.write_text(json.dumps(rows, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
            temporary.replace(output)
            print(case["id"], turn.status, rows[-1]["exact"], flush=True)
            sleep(delay)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--delay", type=float, default=13)
    args = parser.parse_args()
    run(json.loads(CASES.read_text(encoding="utf-8")), ROOT / "nexusops-v1-phase4a-architecture-evaluation.json", args.delay)
