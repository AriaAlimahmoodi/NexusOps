"""Run frozen semantic cases through Conversation with the approved live Groq model."""
import json
from pathlib import Path
from dataclasses import asdict
from time import sleep, monotonic

from scripts.phase4a_model_evaluation import RuntimeGateway
from tools.agent.llm_settings import LLMSettings
from tools.conversation import Conversation

CASES = Path("tests/phase4a_semantic_cases.json")
RESULTS = Path("docs/architecture/nexusops-v1-phase4a-semantic-evaluation.json")


def run():
    gateway = RuntimeGateway(LLMSettings("groq", "https://api.groq.com/openai/v1", "qwen/qwen3.8-27b", "", 40))
    rows = json.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.exists() else []
    completed = {row["id"] for row in rows if row["observed"]["status"] != "infrastructure_failure"}
    rows = [row for row in rows if row["id"] in completed]
    for row in rows:
        row["matches"] = {key: row["observed"][key] == expected for key, expected in row["expected"].items()}
    for case in json.loads(CASES.read_text(encoding="utf-8")):
        if case["id"] in completed:
            continue
        start = monotonic()
        turn = Conversation(gateway).respond(case["text"])
        if turn.status == "infrastructure_failure":
            sleep(62)
            turn = Conversation(gateway).respond(case["text"])
        semantic = turn.semantic
        if semantic is None:
            raise RuntimeError("Expected a semantic result for this evaluation.")
        observed = {
            "intents": sorted(semantic.intents),
            "entities": sorted(semantic.proposed_entities),
            "scope": semantic.scope,
            "status": semantic.status,
            "grounded": [e.canonical for e in semantic.grounded_entities],
            "metrics": list(semantic.metric_versions),
            "relationships": list(semantic.relationships),
            "periods": [(str(p.start), str(p.end_exclusive)) for p in semantic.periods],
        }
        matches = {key: observed[key] == expected for key, expected in case["expected"].items()}
        rows.append({**case, "observed": observed, "matches": matches,
                     "model": asdict(turn.model_call) if turn.model_call else None,
                     "elapsed_ms": round((monotonic()-start)*1000, 1)})
        RESULTS.write_text(json.dumps(rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(case["id"], turn.status, flush=True)
        sleep(7)
    return rows


if __name__ == "__main__":
    RESULTS.write_text(json.dumps(run(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
