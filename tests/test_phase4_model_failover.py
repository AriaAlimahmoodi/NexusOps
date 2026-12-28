from pathlib import Path

import pytest

from tools.agent import model_failover
from tools.agent.llm_settings import LLMSettings, load_v1_fallback_settings
from tools.agent.model_failover import HybridModelGateway
from tools.agent.model_quota import QuotaSchedule
from tools.conversation_gateway import (
    Classification,
    ModelProtectedIdentityError,
    ModelRateLimitError,
    ModelTransportUnavailable,
)


class Stub:
    def __init__(self, provider, results=(), quota=None):
        self.settings = LLMSettings(provider, "http://localhost/v1", provider+"-model", "", 1)
        self.results = list(results)
        self.quota = quota
        self.calls = []

    @property
    def retry_after_seconds(self):
        return self.quota.delay if self.quota else 0

    def classify(self, text):
        return self.classify_with_context(text, None)

    def classify_with_context(self, text, context):
        self.calls.append((text, context))
        result = self.results.pop(0) if self.results else None
        if isinstance(result, ModelRateLimitError) and self.quota:
            self.quota.observe({}, limited=True, retry_after=result.retry_after, dimension="TPD")
        if isinstance(result, Exception):
            raise result
        return result or Classification("greeting", self.settings.model, 1, 1, 1, ("greeting",), reply="Hello.")


def test_primary_and_restoration_after_rate_limit(tmp_path):
    now = [1000.]
    quota = QuotaSchedule(tmp_path/"quota.json", clock=lambda: now[0], jitter=lambda *_: 0)
    primary = Stub("groq", [None, ModelRateLimitError(100), None], quota)
    local = Stub("ollama")
    router = HybridModelGateway(primary, local)
    assert router.classify("hello").provider == "groq"
    assert router.classify("hello").routing_reason == "primary_rate_limited"
    assert router.classify("hello").routing_reason == "primary_cooldown"
    assert len(primary.calls) == 2
    assert len(local.calls) == 2
    assert QuotaSchedule(quota.path, clock=lambda: now[0]).delay == 100
    now[0] += 101
    assert router.classify("hello").provider == "groq"


def test_persisted_cooldown_skips_primary_even_after_restart(tmp_path):
    quota = QuotaSchedule(tmp_path/"quota.json", clock=lambda: 10, jitter=lambda *_: 0)
    quota.observe({}, limited=True, retry_after=25, dimension="TPD")
    primary = Stub("groq", quota=QuotaSchedule(quota.path, clock=lambda: 11))
    fallback = Stub("ollama")
    result = HybridModelGateway(primary, fallback).classify("سلام")
    assert result.provider == "ollama" and not primary.calls


def test_v1_fallback_uses_separately_bounded_timeout_without_changing_legacy_default():
    from tools.agent.llm_settings import load_llm_settings, load_v1_fallback_settings
    values = {"NEXUSOPS_V1_UNDERSTANDING_PROVIDER": "groq",
              "NEXUSOPS_V1_UNDERSTANDING_MODEL": "qwen/qwen3.8-27b",
              "NEXUSOPS_V1_UNDERSTANDING_FALLBACK_MODEL": "qwen3:8b",
              "GROQ_API_KEY": "test"}
    assert load_v1_fallback_settings(env=values).timeout_seconds == 180
    assert load_v1_fallback_settings(env={**values,"NEXUSOPS_V1_OLLAMA_TIMEOUT_SECONDS":"90"}).timeout_seconds == 90
    assert load_llm_settings({"NEXUSOPS_LLM_PROVIDER":"ollama"}).timeout_seconds == 60


def test_transport_failure_records_http_status_without_response_body():
    primary = Stub("groq", [ModelTransportUnavailable("private body", status_code=403)])
    fallback = Stub("ollama", [ModelTransportUnavailable("private response", status_code=503)])
    gateway = HybridModelGateway(primary, fallback)
    with pytest.raises(ModelTransportUnavailable) as caught:
        gateway.classify("private question")
    assert caught.value.status_code == 503
    assert gateway.last_attempts == (
        {"provider": "groq", "model": "groq-model", "reason": "primary",
         "outcome": "transport_unavailable", "http_status": 403},
        {"provider": "ollama", "model": "ollama-model", "reason": "primary_transport_unavailable",
         "outcome": "transport_unavailable", "http_status": 503},
    )
    assert "private" not in repr(gateway.last_attempts)


def test_transport_failure_records_only_fixed_network_diagnostic():
    primary = Stub("groq", [ModelTransportUnavailable("private detail")])
    fallback = Stub("ollama", [ModelTransportUnavailable(
        "private socket text", transport_error_code="provider_timeout")])
    gateway = HybridModelGateway(primary, fallback)
    with pytest.raises(ModelTransportUnavailable):
        gateway.classify("private question")
    assert gateway.last_attempts == (
        {"provider": "groq", "model": "groq-model", "reason": "primary",
         "outcome": "transport_unavailable"},
        {"provider": "ollama", "model": "ollama-model", "reason": "primary_transport_unavailable",
         "outcome": "transport_unavailable", "transport_error_code": "provider_timeout"},
    )
    assert "private" not in repr(gateway.last_attempts)


@pytest.mark.parametrize("reason,expected", [
    (TimeoutError("secret-like timeout detail"), "provider_timeout"),
    (ConnectionRefusedError("secret-like endpoint detail"), "provider_connection_refused"),
    (ConnectionResetError("secret-like reset detail"), "provider_connection_reset"),
])
def test_urllib_transport_diagnostics_are_sanitized(reason, expected):
    from urllib.error import URLError
    from tools.conversation_gateway import _safe_transport_error_code

    assert _safe_transport_error_code(URLError(reason)) == expected
    assert "secret-like" not in repr(_safe_transport_error_code(URLError(reason)))


def test_provider_http_error_status_is_preserved_without_failover_or_error_text():
    primary = Stub("groq", [RuntimeError("private provider response")])
    primary.last_provider_http_status = 401
    fallback = Stub("ollama")
    gateway = HybridModelGateway(primary, fallback)

    with pytest.raises(RuntimeError):
        gateway.classify("private question")

    assert gateway.last_attempts == ({
        "provider": "groq", "model": "groq-model", "reason": "primary",
        "outcome": "provider_error", "http_status": 401,
    },)
    assert not fallback.calls
    assert "private" not in repr(gateway.last_attempts)


def test_provider_http_error_exposes_only_fixed_provider_error_identifiers():
    primary = Stub("groq", [RuntimeError("private provider response")])
    primary.last_provider_http_status = 400
    primary.last_provider_error_code = "unsupported_value"
    primary.last_provider_error_type = "invalid_request_error"
    fallback = Stub("ollama")
    gateway = HybridModelGateway(primary, fallback)

    with pytest.raises(RuntimeError):
        gateway.classify("private question")

    assert gateway.last_attempts == ({
        "provider": "groq", "model": "groq-model", "reason": "primary",
        "outcome": "provider_error", "http_status": 400,
        "provider_error_code": "unsupported_value",
        "provider_error_type": "invalid_request_error",
    },)
    assert not fallback.calls
    assert "private" not in repr(gateway.last_attempts)


def test_provider_http_error_identifiers_witharbitrary_values_are_omitted():
    primary = Stub("groq", [RuntimeError("private provider response")])
    primary.last_provider_http_status = 400
    primary.last_provider_error_code = "api-key-secret"
    primary.last_provider_error_type = "private raw response"
    gateway = HybridModelGateway(primary, Stub("ollama"))
    with pytest.raises(RuntimeError):
        gateway.classify("private question")
    assert gateway.last_attempts == ({
        "provider": "groq", "model": "groq-model", "reason": "primary",
        "outcome": "provider_error", "http_status": 400,
    },)


def test_groq_forbidden_transport_keeps_only_allowlisted_provider_error_identifiers():
    primary = Stub("groq", [ModelTransportUnavailable("private body", status_code=403)])
    primary.last_provider_error_code = "model_not_found"
    primary.last_provider_error_type = "permission_error"
    gateway = HybridModelGateway(primary, Stub("ollama", [ModelTransportUnavailable("private local error")]))

    with pytest.raises(ModelTransportUnavailable):
        gateway.classify("private question")

    assert gateway.last_attempts[0] == {
        "provider": "groq", "model": "groq-model", "reason": "primary",
        "outcome": "transport_unavailable", "http_status": 403,
        "provider_error_code": "model_not_found", "provider_error_type": "permission_error",
    }
    assert "private" not in repr(gateway.last_attempts)


def test_truncated_ollama_generation_preserves_only_bounded_token_counts():
    import json
    from tools.conversation_gateway import ModelGateway

    class GroqUnavailable(Stub):
        def generate_structured(self, *_args):
            raise ModelTransportUnavailable("private provider text", status_code=403)

    primary = GroqUnavailable("groq")
    local = ModelGateway(LLMSettings("ollama", "http://ollama:11434/v1", "qwen3:8b", "unused", 60))
    local._send = lambda *args, **kwargs: json.dumps({
        "message": {"content": "partial"}, "done_reason": "length",
        "prompt_eval_count": 321, "eval_count": 1536,
    })
    gateway = HybridModelGateway(primary, local)

    with pytest.raises(ValueError):
        gateway.generate_structured([{"role": "user", "content": "safe"}], {"type": "json_object"})

    assert gateway.last_attempts[-1] == {
        "provider": "ollama", "model": "qwen3:8b", "reason": "primary_transport_unavailable",
        "outcome": "invalid_model_response", "response_error_code": "generation_truncated",
        "input_tokens": 321, "output_tokens": 1536,
    }
    assert "partial" not in repr(gateway.last_attempts)


def test_provider_rate_limit_code_on_413_uses_shared_cooldown_and_approved_fallback(tmp_path, monkeypatch):
    import json
    from io import BytesIO
    from urllib.error import HTTPError
    import tools.conversation_gateway as conversation_gateway
    from tools.agent.model_quota import QuotaSchedule
    from tools.conversation_gateway import ModelGateway

    now = [1000.0]
    quota = QuotaSchedule(tmp_path / "quota.json", clock=lambda: now[0], jitter=lambda *_: 0)
    primary = ModelGateway(
        LLMSettings("groq", "https://api.groq.com/openai/v1", "qwen/qwen3.8-27b", "test", 60),
        quota=quota, include_dynamic_catalog=False,
    )
    fallback = ModelGateway(
        LLMSettings("ollama", "http://localhost/v1", "qwen3:8b", "", 60),
        include_dynamic_catalog=False,
    )
    error = HTTPError(
        "https://api.groq.com/openai/v1/chat/completions", 413, "limited",
        {"Retry-After": "15", "x-ratelimit-remaining-tokens": "0",
         "x-ratelimit-reset-tokens": "30s"},
        BytesIO(json.dumps({"error": {"code": "rate_limit_exceeded",
                                      "message": "tokens per minute limit"}}).encode()),
    )

    class LimitedOpener:
        calls = 0

        def open(self, request, timeout=None):
            self.calls += 1
            raise error

    opener = LimitedOpener()
    monkeypatch.setattr(conversation_gateway, "build_opener", lambda *_: opener)
    fallback._send = lambda *args, **kwargs: json.dumps({"message": {"content": "{}"}})
    router = HybridModelGateway(primary, fallback)
    messages = [{"role": "user", "content": "safe retrieval test"}]

    assert router.generate_structured(messages, {"type": "json_object"}) == "{}"
    assert router.last_attempts[0]["outcome"] == "rate_limited"
    assert router.last_attempts[0]["http_status"] == 413
    assert router.last_attempts[1]["reason"] == "primary_rate_limited"
    assert router.last_attempts[1]["provider"] == "ollama"
    assert quota.delay == 30

    assert router.generate_structured(messages, {"type": "json_object"}) == "{}"
    assert router.last_attempts[0]["reason"] == "primary_cooldown"
    assert opener.calls == 1


@pytest.mark.parametrize("error", [ValueError("invalid semantics"), RuntimeError("HTTP 401")])
def test_no_provider_shopping_on_invalid_or_unauthorized_primary(error):
    primary, fallback = Stub("groq", [error]), Stub("ollama")
    with pytest.raises(type(error)):
        HybridModelGateway(primary, fallback).classify("test")
    assert not fallback.calls


def test_semantic_rejection_logs_only_sanitized_stage_and_rule(monkeypatch):
    class DiagnosticStub(Stub):
        last_semantic_error = "schema_validation"
        last_semantic_diagnostics = {
            "stage": "schema_validation", "code": "schema_violation",
            "goal_index": 0, "rule": "required", "fields": ["private-value"],
        }

    private_marker = "PRIVATE-QUESTION-AND-MODEL-OUTPUT"
    primary = DiagnosticStub("groq", [ValueError(private_marker)])
    fallback = Stub("ollama")
    gateway = HybridModelGateway(primary, fallback)
    events = []
    monkeypatch.setattr(model_failover.logger, "info", lambda fmt, value: events.append(fmt % value))

    with pytest.raises(ValueError):
        gateway.classify(private_marker)

    assert len(events) == 1
    event = events[0]
    assert event.count("nexusops_v1_semantic_rejected") == 1
    assert '"provider":"groq"' in event
    assert '"model":"groq-model"' in event
    assert '"validation_stage":"schema_validation"' in event
    assert '"code":"schema_violation"' in event
    assert '"rule":"required"' in event
    assert "private-value" not in event
    assert private_marker not in event
    assert not fallback.calls
    assert gateway.last_attempts[0]["diagnostic"]["fields"] == ["private-value"]


def test_semantic_diagnostic_adds_registered_operation_contract_without_user_values():
    diagnostic = model_failover._safe_semantic_diagnostic({
        "stage": "goal_shape", "code": "operation_incompatible_fields", "goal_index": 0,
        "missing_fields": ["scope", "private-value"],
        "operation": "select", "fields": ["filters", "private-value"],
        "allowed_fields": ["fields", "filters", "private-value", "course_id"],
    })

    assert diagnostic["operation"] == "select"
    assert diagnostic["fields"] == ["filters"]
    assert diagnostic["missing_fields"] == ["scope"]
    assert "filters" in diagnostic["allowed_fields"]
    assert "private-value" not in repr(diagnostic)


def test_protected_identity_rejection_logs_no_field_or_model_text(monkeypatch):
    private_marker = "private_identity_field_value"
    primary = Stub("groq", [ModelProtectedIdentityError(private_marker)])
    fallback = Stub("ollama")
    gateway = HybridModelGateway(primary, fallback)
    events = []
    monkeypatch.setattr(model_failover.logger, "info", lambda fmt, value: events.append(fmt % value))

    with pytest.raises(ModelProtectedIdentityError):
        gateway.classify(private_marker)

    assert len(events) == 1
    assert '"outcome":"protected_identity_rejected"' in events[0]
    assert '"provider":"groq"' in events[0]
    assert private_marker not in events[0]
    assert not fallback.calls


def test_valid_but_wrong_prediction_is_not_retried():
    wrong = Classification("thanks", "groq-model", 1, 1, 1, ("thanks",), reply="Thanks")
    primary, fallback = Stub("groq", [wrong]), Stub("ollama")
    assert HybridModelGateway(primary, fallback).classify("Count courses").intent == "thanks"
    assert not fallback.calls


def test_transient_transport_cooldown_and_context():
    now = [0.]
    p, f = Stub("groq", [ModelTransportUnavailable("network"), None]), Stub("ollama")
    gateway = HybridModelGateway(p, f, clock=lambda: now[0])
    context = {"dataset":"national_curriculum_catalog", "operation":"count", "filter_fields":[]}
    assert gateway.classify_with_context("this year", context).routing_reason == "primary_transport_unavailable"
    assert f.calls == [("this year", context)]
    assert gateway.classify("again").routing_reason == "primary_transport_cooldown"
    now[0] = 31
    assert gateway.classify("again").provider == "groq"


def test_both_limited_is_not_success():
    p, f = Stub("groq", [ModelRateLimitError(100)]), Stub("ollama", [ModelRateLimitError(10)])
    gateway = HybridModelGateway(p, f)
    with pytest.raises(ModelRateLimitError):
        gateway.classify("hello")
    assert gateway.last_rate_limit and gateway.retry_after_seconds == 10
    assert [a["outcome"] for a in gateway.last_attempts] == ["rate_limited", "rate_limited"]


def test_fallback_defaults_local_and_rejects_retired_model():
    settings = load_v1_fallback_settings(env={"GROQ_API_KEY":"cloud-secret"})
    assert settings.provider == "ollama" and settings.model == "qwen3:8b"
    assert settings.api_key != "cloud-secret"
    with pytest.raises(ValueError):
        load_v1_fallback_settings(env={"NEXUSOPS_V1_UNDERSTANDING_FALLBACK_MODEL":"qwen3:4b"})


def test_hybrid_checkpoint_records_actual_router_and_never_repeats_success(tmp_path):
    import json
    from scripts.phase4a_stabilization_evaluation import evaluate
    primary, fallback = Stub("groq", [ModelRateLimitError(100)]), Stub("ollama")
    gateway = HybridModelGateway(primary, fallback)
    case = {"id":"x","text":"hello","expected":{"status":"general","goals":[]}}
    path = tmp_path/"result.json"
    evaluate([case], None, gateway, path, hybrid=True)
    result = json.loads(path.read_text())[0]
    assert result["exact"] and result["proposal"]["provider"] == "ollama"
    assert result["routing"][0]["outcome"] == "rate_limited"
    assert result["routing"][1]["outcome"] == "model_response"
    evaluate([case], None, gateway, path, hybrid=True)
    assert len(primary.calls) == len(fallback.calls) == 1


def test_fallback_http_executes_same_validated_read_once(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from tests.test_conversation_session import Gateway
    from tests.test_semantic_execution import data_client, read
    from tools.agent.conversation_service import ConversationService
    from tools.conversation_memory import ConversationOwners
    from tools.persian_ui.app import create_app
    state = tmp_path/"state.sqlite"
    monkeypatch.setenv("NEXUSOPS_UI_STATE_FILE", str(state))
    owners = ConversationOwners(state)
    token = owners.provision()
    primary = Stub("groq", [ModelRateLimitError(100)])
    fallback = Stub("ollama", [Gateway().classify("Count courses and count postings")])
    backend = data_client()
    service = ConversationService(owners, access=read(backend), gateway=HybridModelGateway(primary, fallback))
    response = TestClient(create_app(v1_conversation_service=service)).post(
        "/api/v1/chat", headers={"Authorization":f"Bearer {token}"},
        json={"question":"Count courses and count postings"})
    assert response.status_code == 200
    assert response.json()["status"] == "verified"
    assert response.json()["model"]["provider"] == "ollama"
    assert response.json()["model"]["routing_reason"] == "primary_rate_limited"
    assert len(backend.calls) == 2
