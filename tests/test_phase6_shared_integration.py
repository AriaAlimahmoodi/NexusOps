"""Controlled handoff tests using the real shared filter compiler and transport."""

import json

import pytest

from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter, ElasticsearchAdapterError
from tools.analytical_access import ReadBudget
from tools.analytical_access import AnalyticalAccess
from tools.analytics_engine.models import FilterCondition, FilterOperator
from tools.retrieval_context import prepare_retrieval_context, validate_retrieval_candidate
from tools.retrieval_contract import RetrievalRequest, RetrievalRequestError
from tools.retrieval_search import (
    normalize_retrieval_result, prepare_retrieval_batch, retrieval_search_args, verify_retrieval_backings,
)


CATALOG = "national_curriculum_catalog"
WITNESS = "course_skill_evidence"
TRACE = "authenticated-execution-fixture"


def _snapshot(alias, index="backing-1", **policy):
    return {index: {"aliases": {alias: policy}}}


def _response(index, *rows):
    return {
        "timed_out": False, "_shards": {"total": 1, "successful": 1, "failed": 0},
        "hits": {"total": {"relation": "eq", "value": len(rows)}, "hits": [
            {"_index": index, "_id": identifier, "_score": score, "_source": data}
            for identifier, score, data in rows
        ]},
    }


@pytest.mark.parametrize("after", [
    {},
    {"backing-2": {"aliases": {"curriculum_catalog_national_real": {}}}},
    {"backing-1": {"aliases": {"different-alias": {}}}},
    {"backing-1": {"aliases": {"curriculum_catalog_national_real": {"search_routing": "2"}}}},
    {"backing-1": {"aliases": {"curriculum_catalog_national_real": {"filter": {"term": {"a": 1}}}}}},
])
def test_alias_snapshot_drift_fails_closed(after):
    source, = prepare_retrieval_batch((RetrievalRequest(CATALOG, "FPGA"),), limit=3)
    with pytest.raises(ElasticsearchAdapterError) as error:
        verify_retrieval_backings(source, _snapshot(source.alias), after)
    assert error.value.details["code"] == "alias_binding"


@pytest.mark.parametrize("index, score, expected", [
    ("unknown-backing", 1.0, "invalid_response"),
    ("backing-1", 0.0, "ranking_unavailable"),
])
def test_incompatible_live_response_cannot_become_ranked_evidence(index, score, expected):
    request = RetrievalRequest(CATALOG, "FPGA")
    source, = prepare_retrieval_batch((request,), limit=3)
    snapshot = _snapshot(source.alias)
    backings = verify_retrieval_backings(source, snapshot, snapshot)
    read = normalize_retrieval_result(
        source, _response(index, ("c1", score, {"syllabus_text_fa": "FPGA"})),
        trace_id=TRACE, requests=3, duration_ms=0, verified_backings=backings,
    )
    context = prepare_retrieval_context(
        "FPGA", (request,), (read,), trace_id=TRACE, alias_backings={source.alias: backings}, result_limit=3,
    )
    assert read.error["code"] == expected
    assert not read.data["records"] and not context.citations


def test_shared_transport_context_handoff_with_budget_and_native_order():
    filters = (FilterCondition("course_id", FilterOperator.EQ, "C-1"),)
    requests = (RetrievalRequest(CATALOG, "FPGA", filters=filters), RetrievalRequest(WITNESS, "FPGA"))
    catalog, witness = prepare_retrieval_batch(requests, limit=4)
    calls = []

    class Client:
        def options(self, **options):
            assert 0 < options["request_timeout"] <= 8
            assert options["max_retries"] == 0
            return self

        def alias(self, name):
            calls.append(name)
            return _snapshot(name)

        def search(self, **params):
            calls.append(params["index"])
            assert params["size"] == 2 and "sort" not in params
            assert {"term": {"course_id": "C-1"}} in (
                params["query"]["bool"]["filter"][0]["bool"]["filter"]
            )
            return _response("backing-1",
                             ("rank-first", 4.0, {"syllabus_text_fa": "FPGA", "course_id": "C-1"}),
                             ("rank-second", 1.0, {"syllabus_text_fa": "FPGA lab", "course_id": "C-1"}))

    adapter = ElasticsearchAdapter(client=Client())
    budget = ReadBudget(requests=57)
    before = adapter._v1_request(budget, lambda client, _: client.alias(catalog.alias))
    body = adapter._v1_request(budget, lambda client, timeout: client.search(
        **retrieval_search_args(catalog, adapter._build_query, timeout),
    ))
    after = adapter._v1_request(budget, lambda client, _: client.alias(catalog.alias))
    backing = verify_retrieval_backings(catalog, before, after)
    first = normalize_retrieval_result(
        catalog, body, trace_id=TRACE, requests=budget.requests, duration_ms=0, verified_backings=backing,
    )
    with pytest.raises(ElasticsearchAdapterError) as error:
        adapter._v1_request(budget, lambda client, _: client.alias(witness.alias))
    second = normalize_retrieval_result(witness, error.value, trace_id=TRACE, requests=0, duration_ms=0)
    context = prepare_retrieval_context(
        "FPGA", requests, (first, second), trace_id=TRACE,
        alias_backings={catalog.alias: backing}, result_limit=4,
    )
    real = json.loads(context.data_json)["sources"]["real"]
    assert calls == [catalog.alias] * 3 and budget.requests == 60
    assert [row["document_id"] for row in real[0]["evidence"]] == ["rank-first", "rank-second"]
    assert real[1]["status"] == "partial_retrieval" and real[1]["error_code"] == "budget"
    assert real[1]["evidence"] == []
    assert context.status == "ready"
    identifier = real[0]["evidence"][0]["evidence_id"]
    candidate = {"answer": "FPGA", "claims": [{"text": "FPGA", "evidence_ids": [identifier],
                                             "classification": "real"}],
                 "limitations": [], "insufficient_evidence": False}
    assert validate_retrieval_candidate(candidate, context) == []
    different_turn = prepare_retrieval_context(
        "FPGA", requests, (first, second), trace_id="different-execution",
        alias_backings={catalog.alias: backing}, result_limit=4,
    )
    assert different_turn.status == "evidence_unavailable"
    assert validate_retrieval_candidate(candidate, different_turn)


def test_batch_validation_rejects_external_prepared_requests():
    prepared = prepare_retrieval_batch((RetrievalRequest(CATALOG, "FPGA"),), limit=3)
    with pytest.raises(RetrievalRequestError, match="typed retrieval request"):
        prepare_retrieval_batch(prepared, limit=3)


def test_analytical_access_revalidates_typed_input_before_shared_transport():
    class NoSearchTransport:
        client = object()

        def _v1_request(self, *_):
            pytest.fail("A forged or unsupported request reached transport.")

        def _build_query(self, *_):
            pytest.fail("A forged or unsupported request reached query compilation.")

    access = AnalyticalAccess(adapter=NoSearchTransport())
    forged = access.retrieve(object())
    unsupported = access.retrieve(RetrievalRequest("*", "FPGA"))
    assert forged.status == "invalid_request"
    assert unsupported.status == "invalid_request"


def test_retrieve_many_validates_all_sources_and_applies_global_allocations():
    from tools.analytical_access import ReadBudget

    access = AnalyticalAccess(adapter=object())
    observed = []
    access.retrieve = lambda request, **kwargs: observed.append(
        (request.dataset, request.limit, kwargs["trace_id"], kwargs["budget"])
    ) or request
    requests = (RetrievalRequest(CATALOG, "FPGA", limit=1),
                RetrievalRequest(WITNESS, "FPGA", limit=10))
    budget = ReadBudget()
    results = access.retrieve_many(requests, limit=4, budget=budget, trace_id="one-turn")
    assert [row[1] for row in observed] == [1, 3]
    assert [row[2] for row in observed] == ["one-turn", "one-turn"]
    assert all(row[3] is budget for row in observed)
    assert len(results) == 2

    observed.clear()
    with pytest.raises(Exception):
        access.retrieve_many((requests[0], RetrievalRequest("*", "FPGA")), limit=2)
    assert observed == []
