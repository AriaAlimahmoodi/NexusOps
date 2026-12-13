import json

import pytest

from scripts.phase4r_b_semantic_compare import FixtureAccess
from scripts.phase4r_f_executable import Capture, proposal
from tools.agent.conversation_session import ConversationSession
from tools.agent.llm_settings import LLMSettings
from tools.conversation import Conversation
from tools.conversation_gateway import ModelGateway


TEXT = "Count job postings."
GOAL = {"operation": "count", "dataset": "job_postings_synthetic_iran_ce",
        "scope": "operational", "goal_span": TEXT}


def call(args=GOAL, name="read_data"):
    return {"id": "count-1", "function": {"name": name, "arguments": args}}


def test_compact_round_trip_uses_typed_fixture_execution():
    gateway = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "qwen3:8b", "", 1))
    session = ConversationSession(Conversation(gateway, FixtureAccess()))
    capture = Capture(gateway, True)

    def transport(url, payload):
        if payload["messages"][-1]["role"] == "user":
            assert len(payload["tools"]) == 3
            assert "format" not in payload
            message = {"role": "assistant", "tool_calls": [call()]}
        else:
            tool = payload["messages"][-1]
            assert tool["tool_name"] == "read_data"
            assert json.loads(tool["content"])["data"]["total_documents"] == 1
            message = {"role": "assistant", "content": "The fixture contains 1 posting."}
        return json.dumps({"model": "qwen3:8b", "message": message}).encode()

    capture.transport = transport
    rounds, final = capture.run(session, TEXT)
    assert rounds[0].turn.status == "verified"
    assert rounds[0].execution.complete
    assert final == "The fixture contains 1 posting."


def test_compact_rejects_mismatched_functions_and_excess_calls():
    with pytest.raises(ValueError, match="disagree"):
        proposal({"tool_calls": [call(name="compute_metric")]})
    with pytest.raises(ValueError, match="budget"):
        proposal({"tool_calls": [call()] * 5})

def test_sequential_goal_uses_second_validated_fixture_read():
    gateway = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "qwen3:8b", "", 1))
    session = ConversationSession(Conversation(gateway, FixtureAccess()))
    capture = Capture(gateway, True)
    text = "Count job postings. Count job postings mentioning SQL."
    second = {**GOAL, "goal_span": "Count job postings mentioning SQL",
              "filters": [{"field": "skills", "operator": "eq", "value": "SQL", "evidence": "SQL"}]}

    def transport(url, payload):
        results = [m for m in payload["messages"] if m["role"] == "tool"]
        if not results:
            message = {"role": "assistant", "tool_calls": [call()]}
        elif len(results) == 1:
            next_call = {**call(second), "id": "count-2"}
            message = {"role": "assistant", "tool_calls": [next_call]}
        else:
            assert all(json.loads(item["content"])["data"]["total_documents"] == 1 for item in results)
            message = {"role": "assistant", "content": "Both fixture counts are 1."}
        return json.dumps({"model": "qwen3:8b", "message": message}).encode()

    capture.transport = transport
    rounds, final = capture.run(session, text)
    assert len(rounds) == 2
    assert all(reply.execution and reply.execution.complete for reply in rounds)
    assert final == "Both fixture counts are 1."


def test_metric_tool_name_supplies_operation_without_a_second_model_field():
    args = {key: value for key, value in GOAL.items() if key != "operation"}
    args["metric"] = "demand_count"
    result = proposal({"tool_calls": [call(args, name="compute_metric")]})
    assert result["goals"] == [{**args, "operation": "metric"}]

def test_independent_tool_results_keep_call_order():
    gateway = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "qwen3:8b", "", 1))
    session = ConversationSession(Conversation(gateway, FixtureAccess()))
    capture = Capture(gateway, True)
    second = {**GOAL, "goal_span": "Count job postings mentioning SQL",
              "filters": [{"field": "skills", "operator": "eq", "value": "SQL", "evidence": "SQL"}]}

    def transport(url, payload):
        results = [m for m in payload["messages"] if m["role"] == "tool"]
        if not results:
            message = {"role": "assistant", "tool_calls": [call(), {**call(second), "id": "count-2"}]}
        else:
            assert len(results) == 2
            assert not json.loads(results[0]["content"])["filters"]
            assert json.loads(results[1]["content"])["filters"][0]["value"] == "sql"
            message = {"role": "assistant", "content": "Each result is 1."}
        return json.dumps({"model": "qwen3:8b", "message": message}).encode()

    capture.transport = transport
    rounds, final = capture.run(session, "Count job postings. Count job postings mentioning SQL.")
    assert len(rounds[0].execution.steps) == 2
    assert final == "Each result is 1."

def test_captured_response_replays_during_provider_cooldown_without_inference():
    from time import monotonic

    gateway = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "qwen3:8b", "", 1))
    gateway._retry_not_before = monotonic() + 300
    session = ConversationSession(Conversation(gateway, FixtureAccess()))
    capture = Capture(gateway, True)
    capture.pending = {"model": "qwen3:8b", "message": {"content": json.dumps({
        "goals": [GOAL], "dialogue_acts": [], "reply": None,
    })}}
    reply = capture.reply(session, TEXT)
    assert reply.turn.status == "verified"
    assert capture.attempts == []
    assert session.conversation.gateway is gateway
