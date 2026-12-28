from dataclasses import asdict
import json
from types import SimpleNamespace

import httpx2
from fastapi.testclient import TestClient
from mcp.server.mcpserver import MCPServer
import pytest

from tests.test_phase3_analytical_access import Client, catalog, read
from tools.agent.v1_mcp_access import (
    MCPAnalyticalAccess, load_v1_mcp_service_token, parse_read_request, register_v1_read,
)
from tools.analytical_access import ReadBudget, ReadRequest
from tools.analytics_engine.models import FilterCondition, FilterOperator
from tools.conversation_memory import ConversationOwners
from tools.persian_ui.app import create_app
from tools.semantic_relationships import CATALOG


def test_v1_feature_discovery_is_opt_in(monkeypatch, tmp_path):
    monkeypatch.setenv("NEXUSOPS_UI_STATE_FILE", str(tmp_path / "ui.sqlite"))
    with TestClient(create_app()) as client:
        assert client.get("/api/v1/chat/capabilities").status_code == 404
    service = SimpleNamespace(owners=ConversationOwners(tmp_path / "ui.sqlite"))
    with TestClient(create_app(v1_conversation_service=service)) as client:
        result = client.get("/api/v1/chat/capabilities")
        assert result.json() == {"available": True, "authentication": "bearer"}
        assert result.headers["cache-control"] == "no-store"


def test_v1_mcp_wire_rejects_protected_fields():
    request = ReadRequest("student_outcomes_synthetic_iran_ce", "count", filters=(
        FilterCondition("person_id", FilterOperator.EQ, "fixture"),))
    with pytest.raises(PermissionError):
        parse_read_request(json.dumps(asdict(request)))


def test_v1_mcp_service_token_file_is_loaded_without_environment_value(tmp_path):
    secret_file = tmp_path / "mcp-service-token"
    secret_file.write_bytes(b"fixture-service-token-with-sufficient-length")
    assert load_v1_mcp_service_token({"NEXUSOPS_V1_MCP_SERVICE_TOKEN_FILE": str(secret_file)}) == (
        "fixture-service-token-with-sufficient-length"
    )


@pytest.mark.parametrize("contents", [b"", b"short", b"contains whitespace token value", b"non-ascii-\xff"])
def test_v1_mcp_service_token_file_rejects_invalid_values(tmp_path, contents):
    secret_file = tmp_path / "mcp-service-token"
    secret_file.write_bytes(contents)
    with pytest.raises(ValueError, match="unavailable or invalid"):
        load_v1_mcp_service_token({"NEXUSOPS_V1_MCP_SERVICE_TOKEN_FILE": str(secret_file)})


def test_v1_mcp_service_token_file_fails_closed_when_missing(tmp_path):
    with pytest.raises(ValueError, match="unavailable or invalid"):
        load_v1_mcp_service_token({"NEXUSOPS_V1_MCP_SERVICE_TOKEN_FILE": str(tmp_path / "missing")})


def test_v1_mcp_service_token_rejects_ambiguous_sources():
    with pytest.raises(ValueError, match="one secret source"):
        load_v1_mcp_service_token({
            "NEXUSOPS_V1_MCP_SERVICE_TOKEN": "fixture-service-token-with-sufficient-length",
            "NEXUSOPS_V1_MCP_SERVICE_TOKEN_FILE": "C:/protected/token",
        })


def test_streamable_http_mcp_preserves_filter_auth_and_budget():
    backend = Client({CATALOG: [catalog("P", "C1"), catalog("P", "C2")]})
    server = MCPServer(name="nexusops-v1-integration")
    secret = "local-test-secret-" * 3
    register_v1_read(server, secret, access_factory=lambda: read(backend))
    class FixtureTransportAccess(MCPAnalyticalAccess):
        async def call(self, *args):
            app = server.streamable_http_app(json_response=True, stateless_http=True, host="localhost")
            self.transport = httpx2.ASGITransport(app=app)
            async with app.router.lifespan_context(app):
                return await super().call(*args)

    service = FixtureTransportAccess("http://localhost:8000/mcp", secret)
    denied = FixtureTransportAccess("http://localhost:8000/mcp", secret + "-wrong")
    request = ReadRequest(CATALOG, "count", filters=(FilterCondition("course_id", FilterOperator.EQ, "C1"),))
    assert denied.execute(request).status == "unavailable"
    assert backend.calls == []
    budget = ReadBudget(requests=59)
    result = service.execute(request, budget=budget)
    assert result.status == "success", result
    assert (result.data["total_documents"], result.classification, result.requests) == (1, "real", 60)
    assert service.execute(request, budget=budget).status == "failed"
    assert len(backend.calls) == 1

def test_browser_api_rendezvous_redeems_once_and_only_mcp_reads(monkeypatch, tmp_path):
    import httpx

    from tests.test_conversation_session import Gateway
    from tests.test_semantic_execution import data_client
    from tools.agent.conversation_service import ConversationService
    from tools.conversation_memory import ConversationOwners
    from tools.persian_ui.v1_n8n_relay import V1N8NRelay

    monkeypatch.setenv("NEXUSOPS_UI_STATE_FILE", str(tmp_path / "ui.sqlite"))
    owners = ConversationOwners(tmp_path / "ui.sqlite")
    owner_token = owners.provision()
    model, backend = Gateway(), data_client()
    server = MCPServer(name="nexusops-v1-full-chain-fixture")
    secret = "local-test-secret-" * 3
    register_v1_read(server, secret, access_factory=lambda: read(backend))

    class FixtureTransportAccess(MCPAnalyticalAccess):
        async def call(self, *args):
            app = server.streamable_http_app(json_response=True, stateless_http=True, host="localhost")
            self.transport = httpx2.ASGITransport(app=app)
            async with app.router.lifespan_context(app):
                return await super().call(*args)

    access = FixtureTransportAccess("http://localhost:8000/mcp", secret)
    service = ConversationService(owners, access=access, gateway=model)

    seen = []
    def emulate_n8n(request):
        assert request.url.path == "/webhook/nexusops-v1-fixture"
        assert "Authorization" not in request.headers
        body = json.loads(request.content)
        assert list(body) == ["grant"] and len(body["grant"]) == 43
        seen.append(body)
        with TestClient(app) as redeemer:
            redeemed = redeemer.post("/api/v1/chat/relay", json=body)
            assert redeemed.status_code == 204 and redeemed.content == b""
            assert redeemer.post("/api/v1/chat/relay", json=body).status_code == 404
        return httpx.Response(204, request=request)

    relay = V1N8NRelay(service, "http://localhost:5678/webhook/nexusops-v1-fixture",
                      transport=httpx.MockTransport(emulate_n8n))
    app = create_app(v1_conversation_service=service, v1_n8n_relay=relay)
    with TestClient(app) as frontend:
        wrong = frontend.post("/api/v1/chat", headers={"Authorization": "Bearer " + ("x" * 40)},
                              json={"question": "Count courses and count postings"})
        assert wrong.status_code == 401 and len(seen) == 0
        response = frontend.post("/api/v1/chat", headers={"Authorization": f"Bearer {owner_token}"},
                                 json={"question": "Count courses and count postings"})
    result = response.json()
    assert response.status_code == 200 and result["status"] == "verified"
    assert [item["data"]["total_documents"] for item in result["evidence"]] == [2, 3]
    assert [item["classification"] for item in result["evidence"]] == ["real", "synthetic"]
    assert len(model.calls) == len(seen) == 1
    assert len(backend.calls) == 2
