import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from tools.conversation_gateway import (
    Classification,
    ModelGateway,
    ModelRateLimitError,
    ModelTransportUnavailable,
)
from tools.agent.llm_settings import LLMSettings
from tools.persian_ui.app import create_app, _load_v1_n8n_model_adapter_token
from tools.agent.model_failover import HybridModelGateway
from tools.persian_ui import v1_n8n_model_gateway as model_gateway
from tools.persian_ui.v1_n8n_model_gateway import BASE_PATH, MODEL_ID, build_router


TOKEN = "n8n-v1-model-adapter-test-token-0123456789"
CHAT_URL = BASE_PATH + "/chat/completions"


def classification(*, provider="groq", model="qwen/qwen3.8-27b", routing_reason=None):
    return Classification(
        intent="count", model=model, duration_ms=12.5, input_tokens=14, output_tokens=8,
        intents=("count", "thanks"), entities=("Python",), constraints=("Python",),
        goals=({"operation": "count", "dataset": "job_postings_synthetic_iran_ce",
                "scope": "operational", "goal_span": "count postings listing Python",
                "filters": [{"field": "skills", "operator": "eq", "value": "Python",
                             "evidence": "Python"}], "intent": "count"},),
        reply=None, provider=provider, routing_reason=routing_reason,
        proposal={"dialogue_acts": ["thanks"], "goals": [{
            "operation": "count", "dataset": "job_postings_synthetic_iran_ce",
            "scope": "operational", "goal_span": "count postings listing Python",
            "filters": [{"field": "skills", "operator": "eq", "value": "Python",
                         "evidence": "Python"}],
        }], "reply": None},
    )


class Gateway:
    def __init__(self, result=None, error=None):
        self.result = result or classification()
        self.error = error
        self.calls = []
        self.last_attempts = ()

    def classify(self, question):
        self.calls.append(question)
        if self.error:
            raise self.error
        return self.result


def client(gateway, token=TOKEN):
    app = FastAPI()
    if token:
        app.include_router(build_router(gateway, token))
    return TestClient(app)


def request_body(**overrides):
    value = {
        "model": MODEL_ID,
        "messages": [
            {"role": "system", "content": "n8n parser instruction is ignored by the server"},
            {"role": "user", "content": "Count postings listing Python"},
        ],
        "stream": False,
    }
    value.update(overrides)
    return value


def test_openai_compatible_models_and_completion_preserve_canonical_proposal():
    gateway = Gateway()
    api = client(gateway)
    headers = {"Authorization": f"Bearer {TOKEN}"}

    listed = api.get(BASE_PATH + "/models", headers=headers)
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["data"]] == [MODEL_ID]

    response = api.post(CHAT_URL, headers=headers, json=request_body())
    assert response.status_code == 200
    body = response.json()
    assert body["object"] == "chat.completion"
    assert body["model"] == "qwen/qwen3.8-27b"
    assert body["nexusops"] == {
        "provider": "groq", "model": "qwen/qwen3.8-27b",
        "routing_reason": None, "task": "understanding",
    }
    message = body["choices"][0]["message"]
    assert message["role"] == "assistant"
    proposal = json.loads(message["content"])
    assert proposal == {
        "dialogue_acts": ["thanks"],
        "goals": [{
            "operation": "count", "dataset": "job_postings_synthetic_iran_ce",
            "scope": "operational", "goal_span": "count postings listing Python",
            "filters": [{"field": "skills", "operator": "eq", "value": "Python",
                         "evidence": "Python"}],
        }],
        "reply": None,
    }
    assert body["usage"] == {"prompt_tokens": 14, "completion_tokens": 8, "total_tokens": 22}
    assert gateway.calls == ["Count postings listing Python"]


def test_completion_logs_provider_model_and_trace_without_request_content(caplog, monkeypatch):
    monkeypatch.setattr(model_gateway.logger, "handlers", [])
    monkeypatch.setattr(model_gateway.logger, "propagate", True)
    gateway = Gateway()
    caplog.set_level("INFO", logger="tools.persian_ui.v1_n8n_model_gateway")
    headers = {"Authorization": f"Bearer {TOKEN}"}

    response = client(gateway).post(CHAT_URL, headers=headers, json=request_body())

    assert response.status_code == 200
    body = response.json()
    assert response.headers["x-nexusops-trace-id"] == body["id"]
    records = [
        json.loads(record.getMessage()) for record in caplog.records
        if record.name == "tools.persian_ui.v1_n8n_model_gateway"
    ]
    assert records == [{
        "event": "nexusops_v1_n8n_model_completed",
        "trace_id": body["id"],
        "provider": "groq",
        "model": "qwen/qwen3.8-27b",
        "routing_reason": None,
        "task": "understanding",
    }]
    log_message = caplog.records[-1].getMessage()
    assert "Count postings listing Python" not in log_message
    assert TOKEN not in log_message


@pytest.mark.parametrize("catalog_mode", ["static", "dynamic"])
def test_existing_model_gateway_exposes_validated_canonical_envelope(monkeypatch, catalog_mode):
    import tools.dataset_registry as registry

    from tools.persian_ui.app import build_v1_model_gateway

    original = registry.list_registered_datasets
    requests = []

    def catalog(*, include_dynamic=False, client=None):
        requests.append(include_dynamic)
        if catalog_mode == "static" and include_dynamic:
            pytest.fail("Static mode must not request the dynamic registry.")
        return original(include_dynamic=False, client=client)

    monkeypatch.setenv("NEXUSOPS_V1_CATALOG_MODE", catalog_mode)
    monkeypatch.setattr(registry, "list_registered_datasets", catalog)
    settings = LLMSettings("groq", "https://provider.invalid/openai/v1",
                           "qwen/qwen3.8-27b", "test-only", 1)
    fallback = LLMSettings("ollama", "http://ollama.invalid/v1", "qwen3:8b", "", 1)
    hybrid = build_v1_model_gateway(settings, fallback_settings=fallback)
    assert hybrid.fallback.include_dynamic_catalog == (catalog_mode == "dynamic")
    gateway = hybrid.primary
    model_proposal = {"dialogue_acts": ["thanks"], "goals": [{
        "operation": "count", "dataset": "job_postings_synthetic_iran_ce",
        "scope": "operational", "goal_span": "Count postings listing Python",
        "filters": [{"field": "skills", "operator": "eq", "value": "Python",
                     "evidence": "Python"}],
    }], "reply": None}

    def fake_send(_url, _payload, **_kwargs):
        return json.dumps({"model": settings.model, "choices": [{
        "message": {"content": json.dumps(model_proposal)}, "finish_reason": "stop",
        }]}).encode()

    monkeypatch.setattr(gateway, "_send", fake_send)
    result = gateway.classify("Count postings listing Python")
    expected = {**model_proposal, "dialogue_acts": []}
    assert result.proposal == expected
    assert result.goals[0]["intent"] == "count"
    assert any(requests) == (catalog_mode == "dynamic")


def test_gateway_without_canonical_envelope_fails_closed(caplog, monkeypatch):
    monkeypatch.setattr(model_gateway.logger, "handlers", [])
    monkeypatch.setattr(model_gateway.logger, "propagate", True)
    caplog.set_level("INFO", logger="tools.persian_ui.v1_n8n_model_gateway")
    result = classification()
    result = Classification(result.intent, result.model, result.duration_ms, result.input_tokens,
                            result.output_tokens, result.intents, result.entities, result.constraints,
                            result.periods, result.metrics, result.relationships, result.goals,
                            result.reply, result.provider, result.routing_reason)
    response = client(Gateway(result=result)).post(
        CHAT_URL, headers={"Authorization": f"Bearer {TOKEN}"}, json=request_body()
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "invalid_model_response"
    records = [
        json.loads(record.getMessage()) for record in caplog.records
        if record.name == "tools.persian_ui.v1_n8n_model_gateway"
    ]
    assert records == [{
        "event": "nexusops_v1_n8n_model_rejected",
        "stage": "chat_completion",
        "error_code": "proposal_not_object",
    }]
    assert "Count postings listing Python" not in caplog.records[-1].getMessage()
    assert TOKEN not in caplog.records[-1].getMessage()


def test_provider_failure_logs_only_safe_attempt_metadata(caplog, monkeypatch):
    private_marker = "PRIVATE_PROVIDER_RESPONSE"
    gateway = Gateway(error=RuntimeError(private_marker))
    gateway.last_attempts = ({
        "provider": "groq", "model": "qwen/qwen3.8-27b", "reason": "primary",
        "outcome": "provider_error", "http_status": 401,
        "exception": private_marker, "prompt": private_marker,
    },)
    monkeypatch.setattr(model_gateway.logger, "handlers", [])
    monkeypatch.setattr(model_gateway.logger, "propagate", True)
    caplog.set_level("INFO", logger="tools.persian_ui.v1_n8n_model_gateway")

    response = client(gateway).post(
        CHAT_URL, headers={"Authorization": f"Bearer {TOKEN}"}, json=request_body()
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "model_unavailable"
    assert private_marker not in response.text
    records = [
        json.loads(record.getMessage()) for record in caplog.records
        if record.name == "tools.persian_ui.v1_n8n_model_gateway"
    ]
    assert records == [{
        "event": "nexusops_v1_n8n_model_provider_failure",
        "error_type": "RuntimeError",
        "gateway_layers": [],
        "attempts": [{
            "provider": "groq", "model": "qwen/qwen3.8-27b", "reason": "primary",
            "outcome": "provider_error", "http_status": 401,
        }],
        "task": "understanding",
    }]
    assert private_marker not in caplog.records[-1].getMessage()
    assert TOKEN not in caplog.records[-1].getMessage()


def test_transport_diagnostic_retains_only_fixed_provider_error_codes():
    gateway = Gateway()
    gateway.last_attempts = ({
        "provider": "groq", "model": "qwen/qwen3.8-27b", "reason": "primary",
        "outcome": "provider_error", "http_status": 400,
        "provider_error_code": "unsupported_value",
        "provider_error_type": "invalid_request_error",
        "provider_message": "private prompt and secret",
        "provider_error_code_untrusted": "private-secret",
    },)
    assert model_gateway._safe_transport_attempts(gateway) == [{
        "provider": "groq", "model": "qwen/qwen3.8-27b", "reason": "primary",
        "outcome": "provider_error", "http_status": 400,
        "provider_error_code": "unsupported_value",
        "provider_error_type": "invalid_request_error",
    }]


def test_pre_provider_failure_logs_safe_type_even_when_no_attempt_metadata_exists(caplog, monkeypatch):
    private_marker = "PRIVATE_LOCK_FAILURE"
    gateway = Gateway(error=RuntimeError(private_marker))
    monkeypatch.setattr(model_gateway.logger, "handlers", [])
    monkeypatch.setattr(model_gateway.logger, "propagate", True)
    caplog.set_level("INFO", logger="tools.persian_ui.v1_n8n_model_gateway")

    response = client(gateway).post(
        CHAT_URL, headers={"Authorization": f"Bearer {TOKEN}"}, json=request_body()
    )

    events = [json.loads(row.getMessage()) for row in caplog.records
              if row.name == "tools.persian_ui.v1_n8n_model_gateway"]
    assert response.status_code == 503
    assert events == [{
        "event": "nexusops_v1_n8n_model_provider_failure",
        "error_type": "RuntimeError",
        "gateway_layers": [],
        "attempts": [],
        "task": "understanding",
    }]
    assert private_marker not in caplog.text
    assert TOKEN not in caplog.text


def test_semantic_failure_exposes_only_allowlisted_validation_headers(caplog, monkeypatch):
    gateway = Gateway(error=ValueError("private raw model text"))
    gateway.last_attempts = ({
        "provider": "ollama", "model": "qwen3:8b", "reason": "primary_cooldown",
        "outcome": "semantic_rejected", "validation_stage": "goal_shape",
        "diagnostic": {"stage": "goal_shape", "code": "operation_incompatible_fields",
                       "missing_fields": ["scope", "private raw text"],
                       "operation": "count", "fields": ["fields", "private raw text"],
                       "allowed_fields": ["date_field", "date_span", "filters", "format",
                                          "logic", "private raw text"]},
    },)
    monkeypatch.setattr(model_gateway.logger, "handlers", [])
    monkeypatch.setattr(model_gateway.logger, "propagate", True)
    caplog.set_level("INFO", logger="tools.persian_ui.v1_n8n_model_gateway")
    response = client(gateway).post(
        CHAT_URL, headers={"Authorization": f"Bearer {TOKEN}"}, json=request_body()
    )
    assert response.status_code == 502
    assert response.json() == {"error": {
        "message": "The V1 model response failed validation.",
        "type": "nexusops_error", "code": "invalid_model_response",
    }}
    assert response.headers["X-NexusOps-Provider"] == "ollama"
    assert response.headers["X-NexusOps-Model"] == "qwen3:8b"
    assert response.headers["X-NexusOps-Validation-Stage"] == "goal_shape"
    assert response.headers["X-NexusOps-Validation-Code"] == "operation_incompatible_fields"
    assert response.headers["X-NexusOps-Validation-Missing-Fields"] == "scope"
    assert response.headers["X-NexusOps-Validation-Operation"] == "count"
    assert response.headers["X-NexusOps-Validation-Slots"] == "fields"
    assert response.headers["X-NexusOps-Unknown-Slot-Count"] == "1"
    assert "private raw" not in response.text
    assert TOKEN not in response.text
    records = [json.loads(record.getMessage()) for record in caplog.records
               if record.name == "tools.persian_ui.v1_n8n_model_gateway"]
    assert records == [{
        "event": "nexusops_v1_n8n_model_rejected",
        "stage": "goal_shape",
        "error_code": "operation_incompatible_fields",
        "provider": "ollama",
        "model": "qwen3:8b",
        "routing_reason": "primary_cooldown",
        "operation": "count",
        "slots": "fields",
        "allowed_slots": "date_field,date_span,filters,format,logic",
        "unknown_slot_count": "1",
        "missing_fields": "scope",
        "task": "understanding",
    }]
    assert "private raw" not in caplog.text
    assert TOKEN not in caplog.text


def test_semantic_failure_diagnostics_unwrap_serialized_and_hybrid_gateway_layers():
    provider_gateway = Gateway(error=ValueError("private raw model text"))
    provider_gateway.last_attempts = ({
        "provider": "ollama", "model": "qwen3:8b", "reason": "primary_cooldown",
        "outcome": "semantic_rejected", "validation_stage": "goal_shape",
        "diagnostic": {"stage": "goal_shape", "code": "operation_incompatible_fields",
                       "operation": "count", "fields": ["fields", "private raw text"],
                       "allowed_fields": ["filters", "private raw text"]},
    },)

    class SerializedWrapper:
        def __init__(self, delegate):
            self.delegate = delegate

        def classify(self, question):
            return self.delegate.delegate.classify(question)

    wrapper = SerializedWrapper(SimpleNamespace(delegate=provider_gateway))
    response = client(wrapper).post(
        CHAT_URL, headers={"Authorization": f"Bearer {TOKEN}"}, json=request_body()
    )

    assert response.status_code == 502
    assert response.headers["X-NexusOps-Provider"] == "ollama"
    assert response.headers["X-NexusOps-Model"] == "qwen3:8b"
    assert response.headers["X-NexusOps-Routing-Reason"] == "primary_cooldown"
    assert response.headers["X-NexusOps-Validation-Stage"] == "goal_shape"
    assert response.headers["X-NexusOps-Validation-Code"] == "operation_incompatible_fields"
    assert response.headers["X-NexusOps-Validation-Slots"] == "fields"
    assert "private raw" not in response.text
    assert TOKEN not in response.text


def test_authentication_fails_before_gateway_invocation():
    gateway = Gateway()
    api = client(gateway)
    assert api.get(BASE_PATH + "/models").status_code == 401
    response = api.post(CHAT_URL, json=request_body())
    assert response.status_code == 401
    assert gateway.calls == []


@pytest.mark.parametrize("overrides", [
    {"model": "groq/arbitrary-model"},
    {"provider": "ollama"},
    {"task": "reasoning"},
    {"stream": True},
    {"tools": [{"type": "function"}]},
    {"messages": [{"role": "user", "content": [{"type": "text", "text": "hello"}]}]},
    {"messages": [{"role": [], "content": "hello"}]},
    {"messages": [{"role": "user", "content": "one"},
                   {"role": "user", "content": "two"}]},
])
def test_unapproved_model_streaming_tools_and_message_shapes_are_rejected(overrides):
    gateway = Gateway()
    response = client(gateway).post(
        CHAT_URL, headers={"Authorization": f"Bearer {TOKEN}"}, json=request_body(**overrides)
    )
    assert response.status_code == 400
    assert gateway.calls == []


def test_request_size_is_bounded_before_model_call():
    gateway = Gateway()
    response = client(gateway).post(
        CHAT_URL, headers={"Authorization": f"Bearer {TOKEN}"},
        content=json.dumps(request_body()).replace("Count postings", "x" * 40000),
    )
    assert response.status_code == 413
    assert gateway.calls == []


class ProviderGateway:
    def __init__(self, provider, model, result=None, error=None, cooldown=0):
        self.settings = SimpleNamespace(provider=provider, model=model)
        self.result = result or classification(provider=provider, model=model)
        self.error = error
        self.retry_after_seconds = cooldown
        self.calls = 0

    def classify(self, question):
        self.calls += 1
        if self.error:
            raise self.error
        return self.result


def test_existing_hybrid_gateway_cooldown_routes_to_fallback_and_attributes_provider(caplog, monkeypatch):
    monkeypatch.setattr(model_gateway.logger, "handlers", [])
    monkeypatch.setattr(model_gateway.logger, "propagate", True)
    primary = ProviderGateway("groq", "qwen/qwen3.8-27b", cooldown=20)
    fallback = ProviderGateway("ollama", "qwen3:8b")
    shared_gateway = HybridModelGateway(primary, fallback, clock=lambda: 0)
    caplog.set_level("INFO", logger="tools.persian_ui.v1_n8n_model_gateway")

    response = client(shared_gateway).post(
        CHAT_URL, headers={"Authorization": f"Bearer {TOKEN}"}, json=request_body()
    )

    assert response.status_code == 200
    assert primary.calls == 0
    assert fallback.calls == 1
    assert response.json()["nexusops"] == {
        "provider": "ollama", "model": "qwen3:8b",
        "routing_reason": "primary_cooldown", "task": "understanding",
    }
    event = next(json.loads(record.getMessage()) for record in caplog.records
                 if record.name == "tools.persian_ui.v1_n8n_model_gateway")
    assert event["provider"] == "ollama"
    assert event["model"] == "qwen3:8b"
    assert event["routing_reason"] == "primary_cooldown"
    assert event["trace_id"] == response.headers["x-nexusops-trace-id"]


def test_shared_gateway_rate_limit_maps_to_retryable_openai_error():
    gateway = Gateway(error=ModelRateLimitError(4.2))
    response = client(gateway).post(
        CHAT_URL, headers={"Authorization": f"Bearer {TOKEN}"}, json=request_body()
    )
    assert response.status_code == 429
    assert response.headers["retry-after"] == "5"
    assert response.json()["error"]["code"] == "rate_limited"
    assert "token" not in response.text.lower()


@pytest.mark.parametrize("error", [ModelTransportUnavailable("private endpoint detail"),
                                    RuntimeError("private provider detail")])
def test_provider_failure_is_safe_and_does_not_leak_details(error):
    gateway = Gateway(error=error)
    response = client(gateway).post(
        CHAT_URL, headers={"Authorization": f"Bearer {TOKEN}"}, json=request_body()
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "model_unavailable"
    assert "private" not in response.text


def test_transport_failure_logs_only_sanitized_provider_status(caplog, monkeypatch):
    class Router:
        last_attempts = ({"provider": "groq", "model": "qwen/qwen3.8-27b",
                          "reason": "primary_transport_unavailable", "outcome": "transport_unavailable",
                          "http_status": 403},
                         {"provider": "ollama", "model": "qwen3:8b",
                          "reason": "primary_transport_unavailable", "outcome": "transport_unavailable",
                          "http_status": 503})

    gateway = Gateway(error=ModelTransportUnavailable("SECRET-DETAIL", status_code=503))
    gateway.delegate = Router()
    monkeypatch.setattr(model_gateway.logger, "handlers", [])
    monkeypatch.setattr(model_gateway.logger, "propagate", True)
    caplog.set_level("INFO", logger="tools.persian_ui.v1_n8n_model_gateway")
    response = client(gateway).post(
        CHAT_URL, headers={"Authorization": f"Bearer {TOKEN}"}, json=request_body()
    )
    events = [json.loads(row.getMessage()) for row in caplog.records
              if row.name == "tools.persian_ui.v1_n8n_model_gateway"]
    assert response.status_code == 503
    assert events == [{"event": "nexusops_v1_n8n_model_unavailable", "http_status": 503,
                       "attempts": [dict(item) for item in Router.last_attempts],
                       "task": "understanding"}]
    assert "SECRET-DETAIL" not in caplog.text and TOKEN not in caplog.text


def test_adapter_token_must_be_dedicated_strong_ascii_secret():
    with pytest.raises(ValueError):
        client(Gateway(), token="short")


def test_application_wires_adapter_to_configured_gateway_and_token(tmp_path):
    gateway = Gateway()
    app = create_app(v1_model_gateway=gateway, v1_model_adapter_token=TOKEN,
                     state_file=tmp_path / "ui-state.sqlite3")
    response = TestClient(app).post(
        CHAT_URL, headers={"Authorization": f"Bearer {TOKEN}", "Host": "ui:8018"},
        json=request_body()
    )
    assert response.status_code == 200
    assert gateway.calls == ["Count postings listing Python"]


def test_adapter_token_file_is_loaded_without_changing_its_value(tmp_path):
    token_file = tmp_path / "adapter-token"
    token_file.write_bytes(TOKEN.encode("ascii"))

    assert _load_v1_n8n_model_adapter_token({
        "NEXUSOPS_V1_N8N_MODEL_ADAPTER_TOKEN_FILE": str(token_file),
    }) == TOKEN


def test_adapter_token_file_missing_fails_closed(tmp_path):
    with pytest.raises(RuntimeError, match="secret file is unavailable"):
        _load_v1_n8n_model_adapter_token({
            "NEXUSOPS_V1_N8N_MODEL_ADAPTER_TOKEN_FILE": str(tmp_path / "missing"),
        })


def test_adapter_token_file_unreadable_fails_closed(tmp_path, monkeypatch):
    token_file = tmp_path / "adapter-token"
    token_file.write_bytes(TOKEN.encode("ascii"))

    def unreadable(_path):
        raise PermissionError

    monkeypatch.setattr(type(token_file), "read_bytes", unreadable)
    with pytest.raises(RuntimeError, match="secret file is unavailable"):
        _load_v1_n8n_model_adapter_token({
            "NEXUSOPS_V1_N8N_MODEL_ADAPTER_TOKEN_FILE": str(token_file),
        })


@pytest.mark.parametrize("contents", [b"", b"short", b"invalid\n" + TOKEN.encode("ascii")])
def test_adapter_token_file_empty_or_invalid_fails_closed(tmp_path, contents):
    token_file = tmp_path / "adapter-token"
    token_file.write_bytes(contents)

    with pytest.raises(RuntimeError, match="secret file is invalid"):
        _load_v1_n8n_model_adapter_token({
            "NEXUSOPS_V1_N8N_MODEL_ADAPTER_TOKEN_FILE": str(token_file),
        })


def test_adapter_token_sources_cannot_be_ambiguous(tmp_path):
    with pytest.raises(RuntimeError, match="only one.*token source"):
        _load_v1_n8n_model_adapter_token({
            "NEXUSOPS_V1_N8N_MODEL_ADAPTER_TOKEN": TOKEN,
            "NEXUSOPS_V1_N8N_MODEL_ADAPTER_TOKEN_FILE": str(tmp_path / "adapter-token"),
        })


def test_v1_factory_serves_adapter_and_closes_access_on_shutdown(tmp_path, monkeypatch):
    from tools import analytical_access
    from tools.agent import llm_settings
    from tools.persian_ui import app as ui

    closed = []
    state = tmp_path / "ui.sqlite3"
    state.touch()
    token_file = tmp_path / "adapter-token"
    token_file.write_text(TOKEN, encoding="ascii")
    monkeypatch.setenv("NEXUSOPS_UI_STATE_FILE", str(state))
    monkeypatch.setenv("NEXUSOPS_V1_QUOTA_CHECKPOINT", str(tmp_path / "quota.json"))
    monkeypatch.setenv("NEXUSOPS_V1_N8N_MODEL_ADAPTER_TOKEN_FILE", str(token_file))
    monkeypatch.delenv("NEXUSOPS_V1_N8N_MODEL_ADAPTER_TOKEN", raising=False)
    monkeypatch.delenv("NEXUSOPS_V1_MCP_URL", raising=False)
    monkeypatch.delenv("NEXUSOPS_V1_N8N_RENDEZVOUS_URL", raising=False)
    monkeypatch.setattr(analytical_access, "AnalyticalAccess",
                        lambda: SimpleNamespace(close=lambda: closed.append(True)))
    monkeypatch.setattr(llm_settings, "load_v1_settings", lambda *_: None)
    monkeypatch.setattr(llm_settings, "load_v1_fallback_settings", lambda *_: None)
    monkeypatch.setattr(ui, "build_v1_model_gateway", lambda *_a, **_kw: Gateway())

    with TestClient(ui.create_v1_app()) as api:
        result = api.get(BASE_PATH + "/models", headers={"Authorization": f"Bearer {TOKEN}"})
        assert result.status_code == 200
        assert [item["id"] for item in result.json()["data"]] == [MODEL_ID]
        assert closed == []

    assert closed == [True]
