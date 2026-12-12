"""Run a source-level live sample. All prompts are synthetic and public."""
import json
from pathlib import Path

from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.agent.llm_settings import load_llm_settings
from tools.analytical_access import AnalyticalAccess
from tools.conversation import Conversation, ModelGateway


def run():
    rows = []
    gateway = ModelGateway(load_llm_settings())
    with _reader("nexusops-local-mcp-1") as client:
        service = Conversation(gateway, AnalyticalAccess(ElasticsearchAdapter(client)))
        for text, intent in [
            ("Can you forecast future job demand?", "forecast"),
            ("بازار کار سال آینده رو پیش‌بینی می‌کنی؟", "forecast"),
            ("Could you tell me a bit about yourself?", "identity"),
            ("Can you forecast future job demand?", "forecast"),
        ]:
            turn = service.respond(text)
            call = turn.model_call
            rows.append(dict(text=text, expected=intent, observed=turn.intent, passed=turn.intent == intent,
                             model=vars(call) if call else None))
        for dataset, count in [("national_curriculum_catalog", 336), ("course_skill_evidence", 854),
                               ("job_postings_synthetic_iran_ce", 100000)]:
            turn = service.respond("count documents in " + dataset)
            value = turn.evidence.data["total_documents"] if turn.evidence else None
            rows.append(dict(dataset=dataset, expected=count, observed=value, passed=value == count,
                             status=turn.status, response=turn.response))
    return {"status": "PARTIAL", "scope": "live sample only", "cases": rows}


if __name__ == "__main__":
    path = Path("docs/architecture/nexusops-v1-phase4-acceptance.json")
    evidence = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    evidence.update(run())
    path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
