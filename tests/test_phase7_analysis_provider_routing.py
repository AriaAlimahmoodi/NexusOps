import json

import pytest

from tools.agent.llm_settings import LLMSettings
from tools.agent.model_failover import HybridModelGateway
from tools.conversation_gateway import ModelGateway, ModelRateLimitError


def test_model_gateway_uses_only_its_task_configured_model():
    settings = LLMSettings("groq", "https://api.groq.com/openai/v1", "openai/gpt-oss-120b", "unused", 180)
    gateway = ModelGateway(settings)
    sent = []

    def fake_send(url, payload, *, timeout_seconds=None):
        sent.append((url, payload, timeout_seconds))
        return json.dumps({"choices": [{"message": {"content": "{\"passed\":true,\"issues\":[]}"}}]})

    gateway._send = fake_send
    response_format = {"type": "json_schema", "json_schema": {
        "name": "nexusops_analysis_review", "schema": {"type": "object"}}}
    result = gateway.generate_structured([{"role": "system", "content": "fixture"}], response_format)

    assert result == '{"passed":true,"issues":[]}'
    assert sent[0][1]["model"] == "openai/gpt-oss-120b"
    assert sent[0][1]["response_format"] == response_format


def test_v1_gateway_factory_reuses_groq_primary_and_ollama_fallback():
    from tools.persian_ui.app import build_v1_model_gateway

    primary = LLMSettings("groq", "https://api.groq.com/openai/v1", "qwen/qwen3.8-27b", "unused", 180)
    fallback = LLMSettings("ollama", "http://host.docker.internal:11434/v1", "qwen3:8b", "ollama", 180)
    gateway = build_v1_model_gateway(primary, fallback_settings=fallback)
    assert isinstance(gateway, HybridModelGateway)
    assert gateway.primary.settings == primary
    assert gateway.fallback.settings == fallback


def test_analysis_candidate_schemas_remain_distinct():
    from tools.agent.analysis_reasoning import retrieval_analysis_response_format, critic_response_format

    analyst = retrieval_analysis_response_format("groq", "openai/gpt-oss-120b")
    critic = critic_response_format("groq", "openai/gpt-oss-120b")
    assert analyst["type"] == critic["type"] == "json_schema"
    assert analyst["json_schema"]["name"] == "nexusops_retrieval_analysis"
    assert critic["json_schema"]["name"] == "nexusops_analysis_review"
    assert analyst["json_schema"]["schema"] != critic["json_schema"]["schema"]


class StructuredProvider:
    def __init__(self, provider, model, clock, results=()):
        self.settings = LLMSettings(provider, "https://api.groq.com/openai/v1" if provider == "groq"
                                     else "http://host.docker.internal:11434/v1", model,
                                     "unused", 180)
        self.clock = clock
        self.results = list(results)
        self.cooldown_until = 0
        self.calls = []

    @property
    def retry_after_seconds(self):
        return max(0, self.cooldown_until - self.clock[0])

    def generate_structured(self, messages, response_format):
        self.calls.append((self.settings.model, response_format["json_schema"]["name"]))
        result = self.results.pop(0) if self.results else "valid-response"
        if isinstance(result, ModelRateLimitError):
            self.cooldown_until = self.clock[0] + (result.retry_after or 0)
            raise result
        if isinstance(result, Exception):
            raise result
        return result


def test_configured_reasoning_model_falls_back_and_recovers_after_retry_after():
    clock = [100.0]
    primary = StructuredProvider("groq", "openai/gpt-oss-120b", clock,
                                 [ModelRateLimitError(10), "groq-response"])
    fallback = StructuredProvider("ollama", "qwen3:8b", clock)
    gateway = HybridModelGateway(primary, fallback, clock=lambda: clock[0])
    analyst = {"type": "json_schema", "json_schema": {"name": "nexusops_analysis", "schema": {}}}

    messages = [{"role": "system", "content": "fixture"}]
    assert gateway.generate_structured(messages, analyst) == "valid-response"
    assert gateway.last_attempts == (
        {"provider": "groq", "model": "openai/gpt-oss-120b", "reason": "primary", "outcome": "rate_limited"},
        {"provider": "ollama", "model": "qwen3:8b", "reason": "primary_rate_limited", "outcome": "model_response"},
    )
    assert gateway.generate_structured(messages, analyst) == "valid-response"
    assert primary.calls == [("openai/gpt-oss-120b", "nexusops_analysis")]
    assert fallback.calls == [("qwen3:8b", "nexusops_analysis"), ("qwen3:8b", "nexusops_analysis")]

    clock[0] += 11
    assert gateway.generate_structured(messages, analyst) == "groq-response"
    assert gateway.last_attempts == (
        {"provider": "groq", "model": "openai/gpt-oss-120b", "reason": "primary", "outcome": "model_response"},
    )
    assert primary.calls[-1] == ("openai/gpt-oss-120b", "nexusops_analysis")


def test_invalid_or_unauthorized_primary_response_does_not_fall_back():
    clock = [0.0]
    primary = StructuredProvider("groq", "openai/gpt-oss-120b", clock, [RuntimeError("HTTP 401")])
    fallback = StructuredProvider("ollama", "qwen3:8b", clock)
    with pytest.raises(RuntimeError):
        HybridModelGateway(primary, fallback).generate_structured(
            [{"role": "system", "content": "fixture"}],
            {"type": "json_schema", "json_schema": {"name": "nexusops_analysis", "schema": {}}}
        )
    assert not fallback.calls


def test_retired_model_is_rejected_before_provider_request():
    with pytest.raises(ValueError, match="retired"):
        ModelGateway(LLMSettings("ollama", "http://localhost/v1", "qwen3:4b", "ollama", 60))
