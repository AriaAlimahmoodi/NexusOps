from dataclasses import replace

import pytest

from scripts.verify_nexusops_v1_phase5_reference import controller_request
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.agent.semantic_execution import SemanticExecution, compile_semantic_plan
from tools.analytical_access import AnalyticalAccess, MAX_REQUESTS, ReadBudget
from tools.computational_engine.reference_metrics import read_reference_metric, resolve_reference_sources
from tools.dataset_registry import get_unified_market_sources
from tests.test_phase3_analytical_access import Client


@pytest.mark.parametrize("selection", [
    (), (("job_postings", "real"), ("job_postings", "real")),
    (("job_postings_synthetic_iran_ce", "synthetic"),),
    (("labor_market", "real"),), (("iranitjobs2021_market", "real"),),
])
def test_unapproved_or_ambiguous_source_selections(selection):
    with pytest.raises(ValueError):
        resolve_reference_sources(selection)


def test_invalid_second_pool_preflights_before_first_goal_read():
    client = Client()
    request = controller_request(get_unified_market_sources(), "python")
    first, second = request.resolved_goals
    blocked = replace(second, reference_sources=(("labor_market", "synthetic"),))
    result = SemanticExecution(AnalyticalAccess(ElasticsearchAdapter(client))).execute(
        replace(request, resolved_goals=(first, blocked)))
    assert result.status == "deferred" and result.requests == 0 and not client.calls
    assert compile_semantic_plan(request).status == "ready"


def test_exhausted_budget_prevents_reference_preflight_transport():
    client = Client()
    result = read_reference_metric(AnalyticalAccess(ElasticsearchAdapter(client)), "record_count",
                                   "python", (("labor_market", "synthetic"),),
                                   budget=ReadBudget(requests=MAX_REQUESTS))
    assert result["status"] == "unavailable" and result["reason"] == "budget"
    assert not client.calls


class ScrollClient:
    def __init__(self, source, records, *, incomplete=False):
        self.target = source["index"]
        self.records = records
        self.incomplete = incomplete
        self.indices = self

    def options(self, **kwargs):
        return self

    def get_mapping(self, *, index):
        fields = get_unified_market_sources()[-1]["fields"] + ["data_classification"]
        return {self.target: {"mappings": {"properties": dict.fromkeys(fields, {"type": "keyword"})}}}

    def search(self, **kwargs):
        return self._response(self.records, len(self.records) + self.incomplete)

    def scroll(self, **kwargs):
        return self._response([], len(self.records) + self.incomplete)

    def clear_scroll(self, **kwargs):
        return {"succeeded": True}

    def _response(self, records, total):
        return {"_scroll_id": "test", "_shards": {"total": 1, "successful": 1, "failed": 0},
                "hits": {"total": {"relation": "eq", "value": total},
                         "hits": [{"_source": record, "_index": self.target} for record in records]}}


def observation(key, weight, classification="synthetic"):
    return {"market_record_id": key, "skill": "Python", "frequency": weight,
            "demand_score": 4, "data_classification": classification}


@pytest.mark.parametrize(("records", "incomplete", "expected"), [
    ([], False, (0, 0)),
    ([observation("a", 3.25), observation("b", 7.5), observation("c", 0)], False, (10.75, 2)),
    ([observation("a", 3), observation("a", 5)], False, None),
    ([observation("a", 3, "real")], False, None),
    ([observation("a", 3)], True, None),
])
def test_reference_pool_weights_empty_and_invalid_evidence(records, incomplete, expected):
    source = get_unified_market_sources()[-1]
    controller = SemanticExecution(AnalyticalAccess(ElasticsearchAdapter(
        ScrollClient(source, records, incomplete=incomplete))))
    result = controller.execute(controller_request([source], "python"))
    if expected is None:
        assert result.status == "unavailable" and result.steps[0].read.data["result"] is None
    else:
        assert result.complete
        assert tuple(step.read.data["result"] for step in result.steps) == expected
        assert all(step.read.scope == "reference" for step in result.steps)
