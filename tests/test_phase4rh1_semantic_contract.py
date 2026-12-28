import json
import pytest

from tools.agent.llm_settings import LLMSettings
from tools.conversation_gateway import (
    ModelGateway, groq_strict_schema, normalize_strict_goal_nulls,
)


@pytest.fixture(autouse=True)
def _use_static_dataset_registry(monkeypatch):
    """Keep schema unit tests independent of a live ES registry."""
    monkeypatch.setattr(
        "tools.dataset_registry.list_active_dynamic_dataset_contracts",
        lambda *args, **kwargs: [],
    )


def test_groq_strict_schema_closes_objects_and_preserves_optional_nullability():
    source = {
        "type": "object", "properties": {
            "required_name": {"type": "string"},
            "optional_enum": {"type": "string", "enum": ["a", "b"]},
            "nested": {"type": "object", "properties": {
                "present": {"type": "boolean"},
            }, "required": ["present"]},
            "rows": {"type": "array", "items": {"type": "object", "properties": {
                "value": {"type": "string"},
            }, "required": ["value"]}},
        }, "required": ["required_name"], "dependentRequired": {"rows": ["required_name"]},
    }
    result = groq_strict_schema(source)

    assert result["required"] == ["required_name", "optional_enum", "nested", "rows"]
    assert result["additionalProperties"] is False
    assert "dependentRequired" not in result
    assert result["properties"]["required_name"]["type"] == "string"
    assert result["properties"]["optional_enum"]["type"] == ["string", "null"]
    assert result["properties"]["optional_enum"]["enum"] == ["a", "b", None]
    assert source["dependentRequired"] == {"rows": ["required_name"]}
    nested = result["properties"]["nested"]
    assert nested["type"] == ["object", "null"]
    assert nested["required"] == ["present"]
    assert nested["additionalProperties"] is False
    item = result["properties"]["rows"]["items"]
    assert item["required"] == ["value"]
    assert item["additionalProperties"] is False
    assert source["properties"]["optional_enum"]["enum"] == ["a", "b"]


def test_strict_null_normalization_means_omitted_not_defaulted():
    goals = [{"operation": "count", "dataset": "postings", "scope": "operational",
              "goal_span": "count postings", "filters": None, "date_span": None}]
    assert normalize_strict_goal_nulls(goals) == [
        {"operation": "count", "dataset": "postings", "scope": "operational",
         "goal_span": "count postings"}
    ]
    assert goals[0]["filters"] is None


def test_classification_uses_strict_groq_schema_only_when_explicitly_enabled(monkeypatch):
    settings = LLMSettings("groq", "https://example.invalid/openai/v1",
                           "qwen/qwen3.8-27b", "test-token", 1)
    gateway = ModelGateway(settings)
    captured = {}

    def fake_send(url, payload, **kwargs):
        captured.update(payload)
        response_schema = payload["response_format"]["json_schema"]
        if response_schema["strict"]:
            goal = {key: None for key in response_schema["schema"]["properties"]["goals"]["items"]["properties"]}
            goal.update({"operation": "count", "dataset": "job_postings_synthetic_iran_ce",
                         "scope": "operational", "goal_span": "count postings"})
            body = {"dialogue_acts": [], "goals": [goal], "reply": None}
        else:
            body = {"dialogue_acts": ["general"], "goals": [], "reply": "Hello"}
        return json.dumps({"model": settings.model, "choices": [{"message": {
            "content": json.dumps(body)}, "finish_reason": "stop"}]}).encode()

    gateway._send = fake_send
    monkeypatch.setenv("NEXUSOPS_GROQ_STRICT_STRUCTURED_OUTPUTS", "1")
    strict_result = gateway.classify("count postings")
    response = captured["response_format"]["json_schema"]
    assert response["strict"] is True
    assert response["schema"]["additionalProperties"] is False
    assert set(response["schema"]["required"]) == set(response["schema"]["properties"])
    assert strict_result.goals == ({"operation": "count", "dataset": "job_postings_synthetic_iran_ce",
                                    "scope": "operational", "goal_span": "count postings",
                                    "intent": "count"},)

    monkeypatch.delenv("NEXUSOPS_GROQ_STRICT_STRUCTURED_OUTPUTS")
    gateway.classify("hello")
    assert captured["response_format"]["json_schema"]["strict"] is False


def test_ollama_candidate_schema_retains_registry_enumerations(monkeypatch):
    settings = LLMSettings("ollama", "http://127.0.0.1:11434/v1", "qwen3:8b", "ollama", 1)
    gateway = ModelGateway(settings)
    captured = {}

    def fake_send(url, payload, **kwargs):
        captured.update(payload)
        body = {"dialogue_acts": ["general"], "goals": [], "reply": "Hello"}
        return json.dumps({"model": settings.model, "message": {
            "content": json.dumps(body)}, "done_reason": "stop"}).encode()

    gateway._send = fake_send
    gateway.classify("hello")
    schema = captured["format"]
    goal = schema["properties"]["goals"]["items"]
    assert "enum" in goal["properties"]["fields"]["items"]
    assert "enum" in goal["properties"]["keys"]["items"]
    assert "enum" in goal["properties"]["filters"]["items"]["properties"]["field"]
    assert "person_id" not in goal["properties"]["fields"]["items"]["enum"]
    assert goal["additionalProperties"] is False
