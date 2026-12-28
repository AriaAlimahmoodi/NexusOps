import json

from tools.agent.semantic_execution import _read_ranked_groups
from tools.agent.v1_mcp_access import MCPAnalyticalAccess
from tools.analytical_access import ReadBudget, ReadRequest
from tools.conversation_semantics import Ranking
from tools.dataset_registry import get_operational_contract
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID


class JsonTransport(MCPAnalyticalAccess):
    async def call(self, payload, remaining, seconds):
        contract = get_operational_contract(IRAN_CE_POSTINGS_ID)
        return json.loads(json.dumps({
            "status": "success", "operation": "group", "dataset": IRAN_CE_POSTINGS_ID,
            "source": contract["alias"], "scope": "operational", "classification": contract["classification"],
            "grain": {}, "count_unit": "group buckets", "filters": [], "complete": True,
            "provenance": {}, "duration_ms": 1, "trace_id": "fixture", "requests": 1,
            "data": {"total_documents": 5, "buckets": [
                {"key": ("python",), "documents": 3}, {"key": ("sql",), "documents": 2}]},
        }))


def test_rank_restores_composite_keys_after_mcp_json_roundtrip():
    access = JsonTransport("https://mcp.invalid/mcp", "x" * 32)
    request = ReadRequest(IRAN_CE_POSTINGS_ID, "group", keys=("skills",), limit=1)
    result = _read_ranked_groups(access, request, Ranking("document_count", "desc", 1), ReadBudget())
    assert result.status == "success" and result.complete
    assert result.data["buckets"] == [{"key": ("python",), "documents": 3}]
