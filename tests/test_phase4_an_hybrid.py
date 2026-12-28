import json
from email.message import Message
from io import BytesIO
from urllib.error import HTTPError

import pytest

from scripts.phase4_an_hybrid import (evaluate, load_fixture, GROUP_COUNTS, score,
                                      SharedN8nAdapterGateway)
from tests.test_phase4_model_failover import Stub
from tools.agent.model_failover import HybridModelGateway
from tools.agent.llm_settings import LLMSettings
from tools.conversation_gateway import (Classification, ModelGateway, ModelRateLimitError,
                                        ModelTransportUnavailable)
from tests.test_semantic_execution import data_client, read, CATALOG


def test_full_remaining_suite_is_frozen_and_not_counted_as_passed():
    cases = load_fixture()
    assert len(cases) == sum(GROUP_COUNTS.values()) == 175
    assert len({c["id"] for c in cases}) == 175
    assert len([c for c in cases if c.get("review_rubric")]) == 25
    assert all(c["steps"] for c in cases)
    empty = score(cases, [])
    assert empty["intent_accuracy"] is None and empty["semantic_request_match"] is None
    assert all(v["completed"] == 0 and v["passed"] == 0 for v in empty["groups"].values())


def test_acceptance_resume_keeps_pass_and_needs_manual_quality_review(tmp_path):
    generic = Classification("general","fixture",1,1,1,("general",),reply="A useful answer.")
    primary, fallback = Stub("groq",[ModelRateLimitError(100), generic]), Stub("ollama")
    gateway = HybridModelGateway(primary, fallback)
    cases = [
        {"id":"C00","group":"C","steps":[{"text":"hello","intents":["greeting"]}]},
        {"id":"L00","group":"L","steps":[{"text":"Explain a syllabus","intents":["general"],"status":"general"}],
         "review_rubric":"Must explain the concept."},
    ]
    path = tmp_path/"checkpoint.json"
    rows = evaluate(cases,None,gateway,path)
    assert rows[0]["passed"] and rows[0]["turns"][0]["proposal"]["provider"] == "ollama"
    assert rows[1]["automatic_checks_passed"] and not rows[1]["passed"]
    assert rows[1]["review_rubric"]
    result = path.read_bytes()
    evaluate(cases,None,gateway,path)
    assert path.read_bytes() == result
    assert len(primary.calls) == 2 and len(fallback.calls) == 1


def test_multiturn_recall_is_not_another_inference(tmp_path):
    proposal = dict(intent="count",operation="count",dataset=CATALOG,scope="operational",
                    goal_span="Count all courses",source="courses")
    primary = Stub("groq",[Classification("count","fixture",1,1,1,("count",),goals=(proposal,))])
    gateway = HybridModelGateway(primary, Stub("ollama"))
    backend=data_client()
    cases=[{"id":"F00","group":"F","steps":[{"text":"Count all courses","status":"verified"},
            {"text":"repeat my last result","status":"verified","recall":True}]}]
    rows=evaluate(cases,read(backend),gateway,tmp_path/"checkpoint.json")
    assert rows[0]["passed"] and len(primary.calls)==len(backend.calls)==1


def test_infrastructure_failure_remains_pending(tmp_path):
    primary, fallback = Stub("groq",[ModelRateLimitError(100)]), Stub("ollama",[ModelRateLimitError(1)])
    gateway=HybridModelGateway(primary,fallback)
    path=tmp_path/"checkpoint.json"
    cases=[{"id":"C00","group":"C","steps":[{"text":"hello","intents":["greeting"]}]}]
    rows=evaluate(cases,None,gateway,path)
    assert rows[0]["state"]=="in_progress" and not rows[0]["passed"]
    assert rows[0]["blocker"]["kind"]=="infrastructure_failure"
    rows=evaluate(cases,None,gateway,path)
    assert rows[0]["state"]=="completed" and rows[0]["passed"]


def test_shared_adapter_gateway_uses_fixed_authenticated_path_and_canonical_parser():
    calls = []

    class Parser:
        def classify(self, text, *, context, _proposal_input):
            calls.append((text, context, _proposal_input))
            return Classification("count", "nexusops-v1-understanding", 1, 3, 2,
                                  ("count",), proposal=json.loads(_proposal_input))

    class Response:
        def read(self, limit):
            assert limit == 65537
            return json.dumps({"choices":[{"message":{"content":"{\"dialogue_acts\":[],\"goals\":[],\"reply\":null}"}}],
                               "nexusops":{"provider":"ollama","model":"qwen3:8b",
                                           "routing_reason":"primary_cooldown","task":"understanding"}}).encode()

    class Opener:
        def open(self, request, timeout):
            calls.append((request.full_url, request.get_header("Authorization"), timeout,
                          json.loads(request.data)))
            return Response()

    context = {"dataset":"curriculum_catalog_national_real"}
    gateway = SharedN8nAdapterGateway(
        "http://127.0.0.1:18018/api/v1/n8n-model/v1/chat/completions",
        "t" * 40, opener=Opener(), parser=Parser())
    result = gateway.classify_with_context("Count courses", context)

    request_call, parser_call = calls
    assert request_call[0] == gateway.url
    assert request_call[1] == "Bearer " + "t" * 40
    assert request_call[3] == {"model":"nexusops-v1-understanding",
                               "messages":[{"role":"user","content":"Count courses"}],
                               "stream":False}
    assert parser_call == ("Count courses", context,
                           '{"dialogue_acts":[],"goals":[],"reply":null}')
    assert (result.provider, result.model, result.routing_reason) == (
        "ollama", "qwen3:8b", "primary_cooldown")
    assert gateway.last_attempts == [{"provider":"ollama","model":"qwen3:8b",
                                      "routing_reason":"primary_cooldown","task":"understanding"}]
    assert len(gateway.last_proposal_summary["sha256"]) == 64
    assert gateway.last_proposal_summary["envelope_keys"] == ["dialogue_acts", "goals", "reply"]
    assert gateway.last_proposal_summary["dialogue_acts"] == []
    assert gateway.last_proposal_summary["goals"] == []


def test_shared_adapter_gateway_maps_quota_retry_after_without_fallback():
    headers = Message()
    headers["Retry-After"] = "7"

    class Opener:
        def open(self, request, timeout):
            raise HTTPError(request.full_url, 429, "limited", headers, BytesIO(b""))

    gateway = SharedN8nAdapterGateway(
        "http://127.0.0.1:18018/api/v1/n8n-model/v1/chat/completions",
        "t" * 40, opener=Opener(), parser=object())
    with pytest.raises(ModelRateLimitError) as error:
        gateway.classify("hello")
    assert error.value.retry_after == 7
    assert gateway.last_error == {"http_status":429,"code":"rate_limited",
                                  "retry_after_seconds":7}


def test_shared_adapter_gateway_records_only_allowlisted_failure_diagnostic():
    headers = Message()
    headers["X-NexusOps-Validation-Stage"] = "goal_shape"
    headers["X-NexusOps-Validation-Code"] = "goal_required_fields_missing"
    headers["X-NexusOps-Validation-Missing-Fields"] = "scope,private raw text"
    body = json.dumps({"error":{"code":"invalid_model_response",
                                "message":"private provider response that must not be stored"}}).encode()

    class Opener:
        def open(self, request, timeout):
            raise HTTPError(request.full_url, 502, "bad gateway", headers, BytesIO(body))

    gateway = SharedN8nAdapterGateway(
        "http://127.0.0.1:18018/api/v1/n8n-model/v1/chat/completions",
        "t" * 40, opener=Opener(), parser=object())
    with pytest.raises(ModelTransportUnavailable):
        gateway.classify("hello")
    assert gateway.last_error == {"http_status":502,"code":"invalid_model_response",
                                  "validation":{"stage":"goal_shape",
                                                "code":"goal_required_fields_missing",
                                                "missing_fields":["scope"]}}


def test_model_gateway_keeps_only_allowlisted_provider_error_identifiers(monkeypatch):
    headers = Message()
    body = json.dumps({"error": {
        "type": "invalid_request_error",
        "code": "unsupported_value",
        "message": "private prompt and credential must never be retained",
    }}).encode()

    class Opener:
        def open(self, request, timeout):
            raise HTTPError(request.full_url, 400, "Bad Request", headers, BytesIO(body))

    monkeypatch.setattr("tools.conversation_gateway.build_opener", lambda *_args: Opener())
    gateway = ModelGateway(LLMSettings("groq", "https://example.invalid/v1",
                                       "qwen/qwen3.8-27b", "test-key", 1))
    with pytest.raises(RuntimeError, match="HTTP 400"):
        gateway._send("https://provider.invalid", {"test": True})
    assert gateway.last_provider_http_status == 400
    assert gateway.last_provider_error_code == "unsupported_value"
    assert gateway.last_provider_error_type == "invalid_request_error"
    assert "private" not in repr(gateway.__dict__)


def test_model_gateway_rejects_unrecognized_provider_error_identifiers(monkeypatch):
    headers = Message()
    body = json.dumps({"error": {
        "type": "private-type-with-secret", "code": "private-code-with-secret",
        "message": "sensitive provider message",
    }}).encode()

    class Opener:
        def open(self, request, timeout):
            raise HTTPError(request.full_url, 400, "Bad Request", headers, BytesIO(body))

    monkeypatch.setattr("tools.conversation_gateway.build_opener", lambda *_args: Opener())
    gateway = ModelGateway(LLMSettings("groq", "https://example.invalid/v1",
                                       "qwen/qwen3.8-27b", "test-key", 1))
    with pytest.raises(RuntimeError):
        gateway._send("https://provider.invalid", {"test": True})
    assert gateway.last_provider_error_code is None
    assert gateway.last_provider_error_type is None
    assert "sensitive" not in repr(gateway.__dict__)


def test_shared_adapter_gateway_preserves_only_safe_semantic_failure_diagnostics():
    headers = Message()
    headers["X-NexusOps-Provider"] = "ollama"
    headers["X-NexusOps-Model"] = "qwen3:8b"
    headers["X-NexusOps-Routing-Reason"] = "primary_cooldown"
    headers["X-NexusOps-Validation-Stage"] = "goal_shape"
    headers["X-NexusOps-Validation-Code"] = "operation_incompatible_fields"
    headers["X-NexusOps-Validation-Rule"] = "additionalProperties"
    headers["X-NexusOps-Validation-Operation"] = "count"
    headers["X-NexusOps-Validation-Slots"] = "fields,private raw text"
    headers["X-NexusOps-Allowed-Slots"] = "date_field,date_span,filters,format,logic,private raw text"
    body = json.dumps({"error":{"code":"invalid_model_response",
                                "message":"private provider output"}}).encode()

    class Opener:
        def open(self, request, timeout):
            raise HTTPError(request.full_url, 502, "bad gateway", headers, BytesIO(body))

    gateway = SharedN8nAdapterGateway(
        "http://127.0.0.1:18018/api/v1/n8n-model/v1/chat/completions",
        "t" * 40, opener=Opener(), parser=object())
    with pytest.raises(ModelTransportUnavailable):
        gateway.classify("hello")
    assert gateway.last_error == {
        "http_status": 502, "code": "invalid_model_response",
        "validation": {
            "provider": "ollama", "model": "qwen3:8b",
            "routing_reason": "primary_cooldown", "stage": "goal_shape",
            "code": "operation_incompatible_fields", "rule": "additionalProperties",
            "operation": "count", "fields": ["fields"],
            "allowed_fields": ["date_field", "date_span", "filters", "format", "logic"],
        },
    }


def test_shared_adapter_openai_envelope_passes_the_canonical_proposal_parser():
    proposal = json.dumps({"dialogue_acts":["greeting"],"goals":[],"reply":"Good morning."})

    class Response:
        def read(self, _limit):
            return json.dumps({"choices":[{"message":{"content":proposal},"finish_reason":"stop"}],
                               "nexusops":{"provider":"groq","model":"qwen/qwen3.8-27b",
                                           "routing_reason":None,"task":"understanding"}}).encode()

    class Opener:
        def open(self, *_args, **_kwargs):
            return Response()

    gateway = SharedN8nAdapterGateway(
        "http://127.0.0.1:18018/api/v1/n8n-model/v1/chat/completions",
        "t" * 40, opener=Opener())
    result = gateway.classify("Good morning!")
    assert result.intent == "greeting"
    assert result.intents == ("greeting",)
    assert result.reply == "Good morning."
    assert result.provider == "groq" and result.model == "qwen/qwen3.8-27b"
    assert isinstance(gateway.parser, ModelGateway)
    with pytest.raises(RuntimeError, match="cannot call providers directly"):
        gateway.parser._send("https://example.invalid", {})


@pytest.mark.parametrize("url", [
    "https://127.0.0.1:18018/api/v1/n8n-model/v1/chat/completions",
    "http://provider.example/api/v1/n8n-model/v1/chat/completions",
    "http://127.0.0.1:18018/api/v1/n8n-model/v1/models",
    "http://127.0.0.1:18018/api/v1/n8n-model/v1/chat/completions?model=arbitrary",
])
def test_shared_adapter_gateway_rejects_noncanonical_endpoints(url):
    with pytest.raises(ValueError):
        SharedN8nAdapterGateway(url, "t" * 40, parser=object())
