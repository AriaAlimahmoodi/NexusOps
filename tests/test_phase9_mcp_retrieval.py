import json
from dataclasses import asdict
from contextlib import AbstractContextManager

import httpx2
from mcp.server.mcpserver import MCPServer
import pytest

from tools.agent.v1_mcp_access import MCPAnalyticalAccess
from tools.agent.v1_mcp_access import parse_retrieval_request, register_v1_read
from tools.analytical_access import ReadBudget, ReadResult
from tools.analytics_engine.models import FilterCondition, FilterOperator
from tools.retrieval_context import prepare_retrieval_context
from tools.retrieval_contract import RetrievalRequest, prepare_retrieval


CATALOG = "national_curriculum_catalog"
ALIAS = "curriculum_catalog_national_real"
BACKING = "curriculum_catalog_national_real__v_1"
TRACE = "phase9-mcp-retrieval-test"
FILTER = FilterCondition("course_id", FilterOperator.EQ, "CSE-112")


def request(*, query=None):
    return RetrievalRequest(CATALOG, query=query, filters=(FILTER,), limit=5)


def read_result(req, *, data, target=BACKING, count=1, complete=True, status="success", error=None):
    source = ALIAS if req.operation != "invalid" else None
    return ReadResult(
        status=status, operation=req.operation, dataset=req.dataset, source=source,
        scope=req.scope, classification="real", grain={}, count_unit="fields" if req.operation == "discover" else "documents",
        data=data, filters=(), complete=complete, provenance={"alias": ALIAS},
        duration_ms=1, trace_id=TRACE, requests=count, error=error,
    )


def make_access(monkeypatch, *, target_after=BACKING, row=None):
    access = MCPAnalyticalAccess("https://mcp.invalid/mcp", "x" * 32)
    calls = []
    row = row or {
        "collection_batch": "batch-2026-01", "program_id": "CS", "course_id": "CSE-112",
        "course_name_en": "Foundations of Computing", "credits": 3.0,
        "source_document_sha256": "a" * 64,
    }
    properties = {"course_id": {"type": "keyword"}}

    def execute(req, budget, trace):
        calls.append(req.operation)
        if req.operation == "discover":
            target = BACKING if calls.count("discover") == 1 else target_after
            return read_result(req, data={"target": target, "properties": properties})
        return read_result(req, data={"records": [row], "total_documents": 1})

    monkeypatch.setattr(access, "_execute", execute)
    return access, calls


def test_mcp_retrieval_uses_bounded_typed_reads_and_builds_evidence(monkeypatch):
    access, calls = make_access(monkeypatch)
    budget = ReadBudget()
    result = access.retrieve(request(), budget=budget, trace_id=TRACE)
    context = prepare_retrieval_context("CSE-112 credits", (request(),), (result,),
                                       trace_id=TRACE, alias_backings={ALIAS: frozenset({BACKING}),},
                                       result_limit=5)

    assert calls == ["discover", "select", "discover"]
    assert budget.requests == 0  # Fixture transport does not spend the remote budget.
    assert result.status == "success_bounded" and not result.complete
    assert result.provenance["verified_backings"] == (BACKING,)
    assert result.provenance["identity_fields"] == ("collection_batch", "program_id", "course_id")
    assert context.status == "ready" and len(context.citations) == 1
    assert "ranked within each source" not in json.loads(context.data_json)["limitations"][0]
    evidence = json.loads(context.data_json)["sources"]["real"][0]["evidence"][0]
    assert evidence["source_data"]["course_id"] == "CSE-112"
    assert evidence["source_data"]["credits"] == 3.0
    assert evidence["index"] == BACKING


def test_mcp_retrieval_preserves_text_query_across_mcp_handoff(monkeypatch):
    access, calls = make_access(monkeypatch)
    payloads = []

    async def unavailable(payload, remaining, seconds):
        payloads.append(json.loads(payload))
        return {"transport_error": "fixture_unavailable"}

    monkeypatch.setattr(access, "call", unavailable)
    result = access.retrieve(request(query="CSE-112"), trace_id=TRACE)
    assert result.status == "backend_unavailable"
    assert result.error["code"] == "mcp_transport"
    assert payloads[0]["kind"] == "retrieval"
    assert payloads[0]["query"] == "CSE-112"
    assert calls == []


def test_mcp_retrieval_rejects_alias_drift_between_discovery_reads(monkeypatch):
    access, calls = make_access(monkeypatch, target_after="other-backing")
    result = access.retrieve(request(), trace_id=TRACE)
    assert result.status == "partial_retrieval"
    assert result.error["code"] == "alias_binding"
    assert calls == ["discover", "select", "discover"]


def test_mcp_retrieval_rejects_missing_composite_identity(monkeypatch):
    access, calls = make_access(monkeypatch, row={"course_id": "CSE-112", "course_name_en": "Foundations"})
    result = access.retrieve(request(), trace_id=TRACE)
    assert result.status == "partial_retrieval"
    assert result.error["code"] == "invalid_response"
    assert calls == ["discover", "select", "discover"]


def test_mcp_retrieval_wire_contract_is_explicit_and_rejects_protected_fields():
    payload = json.dumps({"kind": "retrieval", **asdict(request(query="digital systems"))})
    parsed = parse_retrieval_request(payload)
    assert parsed.dataset == CATALOG
    assert parsed.query == "digital systems"
    assert parsed.filters == (FILTER,)

    protected = RetrievalRequest("student_outcomes_synthetic_iran_ce", query="status", filters=(
        FilterCondition("person_id", FilterOperator.EQ, "private-fixture"),),
    )
    with pytest.raises(PermissionError):
        parse_retrieval_request(json.dumps({"kind": "retrieval", **asdict(protected)}))
    with pytest.raises(ValueError, match="shape"):
        parse_retrieval_request(json.dumps({"kind": "retrieval", **asdict(request()), "extra": True}))


def test_authenticated_mcp_tool_routes_lexical_retrieval_to_existing_reader():
    server = MCPServer(name="phase9-retrieval-contract-fixture")
    secret = "fixture-mcp-service-token-value-000000"
    seen = []

    class FixtureAccess(AbstractContextManager):
        def execute(self, read_request, *, budget):
            raise AssertionError("Retrieval payload must not become a plain ReadRequest.")

        def retrieve(self, retrieval_request, *, budget):
            seen.append(retrieval_request)
            budget.requests += 1
            prepared = prepare_retrieval(retrieval_request)
            return ReadResult(
                status="no_matches", operation="retrieve", dataset=CATALOG, source=ALIAS,
                scope="operational", classification="real", grain={}, count_unit="documents",
                data={"records": [], "limit": retrieval_request.limit},
                filters=tuple(item.to_dict() for item in prepared.selection.filters), complete=True,
                provenance={"alias": ALIAS, "projected_fields": prepared.selection.fields,
                            "verified_backings": (BACKING,), "raw_hit_count": 0,
                            "normalized_record_count": 0},
                limitations=("bounded fixture",),
                duration_ms=1, trace_id=TRACE, requests=budget.requests,
            )

        def __exit__(self, *_):
            return False

    register_v1_read(server, secret, access_factory=FixtureAccess)

    class FixtureTransportAccess(MCPAnalyticalAccess):
        async def call(self, *args):
            app = server.streamable_http_app(json_response=True, stateless_http=True, host="localhost")
            self.transport = httpx2.ASGITransport(app=app)
            async with app.router.lifespan_context(app):
                return await super().call(*args)

    service = FixtureTransportAccess("http://localhost:8000/mcp", secret)
    result = service.retrieve(request(query="digital systems"), trace_id=TRACE)

    assert result.status == "no_matches"
    assert result.complete is True
    assert result.data == {"records": [], "limit": 5}
    assert result.provenance["verified_backings"] == (BACKING,)
    assert isinstance(result.filters, tuple)
    assert isinstance(result.provenance["projected_fields"], tuple)
    context = prepare_retrieval_context(
        "CSE-112 credits", (request(query="digital systems"),), (result,), trace_id=TRACE,
        alias_backings={ALIAS: frozenset({BACKING})}, result_limit=5,
    )
    summary = json.loads(context.data_json)["sources"]["real"][0]
    assert context.status == "no_matches"
    assert summary["status"] == "no_matches" and summary["raw_hit_count"] == 0
    assert len(seen) == 1 and seen[0].query == "digital systems"
    assert seen[0].filters == (FILTER,)
