"""Run focused live model, grounding, readiness and numeric smoke checks."""
from tools.analytics_engine.models import FilterCondition
from dataclasses import asdict
from datetime import datetime, timezone
import json
from pathlib import Path
from time import sleep

from scripts.phase4a_model_evaluation import RuntimeGateway
from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.agent.llm_settings import LLMSettings
from tools.analytical_access import AnalyticalAccess
from tools.conversation import Conversation

CASES = (
    ("How many job postings mention Python?", "eq", None, 22029),
    ("Count job ads without Linux.", "neq", None, 92000),
    ("چند آگهی استخدام با Python در ۲۰۲۴ منتشر شد؟", "eq", "2024", None),
    ("Count job postings with SQL during 2023.", "eq", "2023", None),
)


def run():
    model = RuntimeGateway(LLMSettings("groq", "https://api.groq.com/openai/v1", "qwen/qwen3.8-27b", "", 40))
    rows = []
    with _reader("nexusops-local-mcp-1") as client:
        access = AnalyticalAccess(ElasticsearchAdapter(client))
        for text, op, year, expected_count in CASES:
            service = Conversation(model, access, clock=lambda: datetime(2026, 12, 12, tzinfo=timezone.utc))
            first = turn = service.respond(text)
            if turn.status == "infrastructure_failure":
                sleep(60)
                turn = Conversation(model, access).respond(text)
            expected: dict[str, object] = {"status": "ready", "classification": "synthetic", "operator": op}
            if year:
                expected["dates"] = [f"{year}-01-01", f"{int(year)+1}-01-01"]
            if expected_count is not None:
                expected["count"] = expected_count
            if turn.handoff:
                semantic = turn.semantic
                if semantic is None:
                    raise RuntimeError("Expected a semantic result for this evaluation.")
                conditions = [c for c in turn.handoff.filters if isinstance(c, FilterCondition)]
                result = access.execute(turn.handoff)
                observed = {"status": turn.status, "classification": semantic.classification,
                            "operator": conditions[0].operator.value,
                            "dates": [c.value for c in conditions[1:]], "count": result.data.get("total_documents"),
                            "read_status": result.status, "entities": [e.canonical for e in semantic.grounded_entities],
                            "metrics": semantic.metric_versions}
            else:
                observed = {"status": turn.status}
            rows.append({"text": text, "expected": expected, "observed": observed,
                         "first_status": first.status, "success": all(observed.get(k) == v for k,v in expected.items()),
                         "model": asdict(turn.model_call) if turn.model_call else None})
    return rows


if __name__ == "__main__":
    path = Path("docs/architecture/nexusops-v1-phase4a-final-smoke.json")
    saved = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    if isinstance(saved, list):
        saved = {"initial_smoke": saved}
    saved["current_smoke"] = run()
    path.write_text(json.dumps(saved, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
