import json

import pytest

from scripts.phase4r_b_semantic_compare import FixtureAccess
from scripts.phase4r_f_executable import Capture, proposal, rejection_feedback, call_ids_valid
from tools.agent.conversation_session import ConversationSession
from tools.agent.llm_settings import LLMSettings
from tools.conversation import Conversation
from tools.conversation_gateway import ModelGateway


@pytest.fixture(autouse=True)
def _use_static_dataset_registry(monkeypatch):
    """These execution tests use FixtureAccess and need no ES registry read."""
    monkeypatch.setattr(
        "tools.dataset_registry.list_active_dynamic_dataset_contracts",
        lambda *args, **kwargs: [],
    )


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
            assert len(payload["tools"]) == 4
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
    assert capture.final_validation == {"accepted": True, "code": "numeric_evidence_covered"}


def test_compact_rejects_mismatched_functions_and_excess_calls():
    with pytest.raises(ValueError, match="disagree"):
        proposal({"tool_calls": [call(name="compute_metric")]})
    with pytest.raises(ValueError, match="budget"):
        proposal({"tool_calls": [call()] * 5})

def test_grounded_missing_filter_is_recovered_before_multi_goal_retry():
    gateway = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "qwen3:8b", "", 1))
    session = ConversationSession(Conversation(gateway, FixtureAccess()))
    capture = Capture(gateway, True)
    text = "Count job postings. Count job postings mentioning SQL."
    second = {**GOAL, "goal_span": "Count job postings mentioning SQL",
              "filters": [{"field": "skills", "operator": "eq", "value": "SQL", "evidence": "SQL"}]}

    incomplete = {**second, "filters": []}

    def transport(url, payload):
        results = [m for m in payload["messages"] if m["role"] == "tool"]
        if not results:
            message = {"role": "assistant", "tool_calls": [call(incomplete)]}
        elif len(results) == 1:
            recovered = json.loads(results[0]["content"])
            assert recovered["status"] == "success"
            assert recovered["filters"] == [
                {"field": "skills", "operator": "eq", "value": "sql"}
            ]
            next_call = {**call(second), "id": "count-2"}
            message = {"role": "assistant", "tool_calls": [{**call(), "id": "count-3"}, next_call]}
        else:
            assert all(json.loads(item["content"])["data"]["total_documents"] == 1 for item in results[1:])
            message = {"role": "assistant", "content": "Both fixture counts are 1."}
        return json.dumps({"model": "qwen3:8b", "message": message}).encode()

    capture.transport = transport
    rounds, final = capture.run(session, text)
    assert len(rounds) == 2
    assert rounds[0].execution.complete
    assert rounds[0].execution.steps[0].read.filters[0].value == "sql"
    assert rounds[1].execution.complete
    assert len(rounds[1].execution.steps) == 2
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


def test_invalid_tool_is_rejected_with_structured_feedback_then_valid_retry_executes():
    gateway = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "qwen3:8b", "", 1))
    access = FixtureAccess()
    session = ConversationSession(Conversation(gateway, access))
    capture = Capture(gateway, True)
    invalid = call(name="unknown_tool")
    retry = call({**GOAL, "goal_span": TEXT}, name="read_data")

    def transport(url, payload):
        tool_messages = [item for item in payload["messages"] if item["role"] == "tool"]
        if not tool_messages:
            message = {"role": "assistant", "tool_calls": [invalid]}
        elif len(tool_messages) == 1:
            feedback = json.loads(tool_messages[0]["content"])
            assert feedback["status"] == "rejected"
            assert feedback["error"]["code"] == "unsupported_tool"
            assert feedback["execution_performed"] is False
            message = {"role": "assistant", "tool_calls": [retry]}
        elif len(tool_messages) == 2:
            result = json.loads(tool_messages[-1]["content"])
            assert result["data"]["total_documents"] == 1
            message = {"role": "assistant", "content": "There is 1 posting."}
        else:
            raise AssertionError("Unexpected extra tool round.")
        return json.dumps({"model": "qwen3:8b", "message": message}).encode()

    capture.transport = transport
    rounds, final = capture.run(session, TEXT)
    assert rounds[0].turn.status == "needs_clarification"
    assert rounds[0].execution is None
    assert rounds[-1].turn.status == "verified"
    assert rounds[-1].execution.complete
    assert final == "There is 1 posting."


def test_feedback_classifies_unauthorized_without_authorizing_retry():
    from types import SimpleNamespace

    reply = SimpleNamespace(turn=SimpleNamespace(status="unauthorized", semantic=None))
    feedback = rejection_feedback(reply)
    assert feedback["error"]["code"] == "unauthorized_operation"
    assert feedback["execution_performed"] is False
    assert feedback["retryable"] is False


def test_unauthorized_tool_proposal_never_executes_or_retries():
    gateway = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "qwen3:8b", "", 1))

    class NoExecutionAccess(FixtureAccess):
        def execute(self, request, *, budget=None):
            raise AssertionError("An unauthorized projection must not execute.")

    text = "List student identifiers in the job postings."
    session = ConversationSession(Conversation(gateway, NoExecutionAccess()))
    capture = Capture(gateway, True)
    unsafe = {"operation": "select", "dataset": "job_postings_synthetic_iran_ce",
              "scope": "operational", "goal_span": text, "fields": ["student_id"]}

    def transport(url, payload):
        if payload["messages"][-1]["role"] == "user":
            message = {"role": "assistant", "tool_calls": [call(unsafe)]}
        else:
            feedback = json.loads(payload["messages"][-1]["content"])
            assert feedback["error"]["code"] == "unauthorized_operation"
            assert feedback["execution_performed"] is False
            raise AssertionError("Authorization failures must stop the model retry loop.")
        return json.dumps({"model": "qwen3:8b", "message": message}).encode()

    capture.transport = transport
    rounds, _ = capture.run(session, text)
    assert rounds[0].turn.status == "unauthorized"
    assert rounds[0].execution is None
    assert len(capture.attempts) == 1


def test_provider_tool_call_ids_must_be_present_unique_and_not_reused():
    calls = [call()]
    assert call_ids_valid(calls, native=True)
    assert call_ids_valid(calls, native=False)
    assert not call_ids_valid([{"function": calls[0]["function"]}], native=False)
    assert not call_ids_valid(calls * 2, native=False)
    assert not call_ids_valid(calls, native=False, seen={"count-1"})


def test_final_response_cannot_drop_verified_count_objective():
    gateway = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "qwen3:8b", "", 1))
    session = ConversationSession(Conversation(gateway, FixtureAccess()))
    capture = Capture(gateway, True)

    def transport(url, payload):
        if payload["messages"][-1]["role"] == "user":
            message = {"role": "assistant", "tool_calls": [call()]}
        else:
            message = {"role": "assistant", "content": "The count is unavailable."}
        return json.dumps({"model": "qwen3:8b", "message": message}).encode()

    capture.transport = transport
    rounds, final = capture.run(session, TEXT)
    assert rounds[0].execution.complete
    assert final is None
    assert capture.final_validation == {
        "accepted": False, "code": "incomplete_or_unverified_objective_coverage"
    }


def test_direct_response_tool_uses_authoritative_unsupported_boundary():
    gateway = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "qwen3:8b", "", 1))
    class NoExecutionAccess(FixtureAccess):
        def execute(self, request, *, budget=None):
            raise AssertionError("A direct response must not execute a data request.")

    access = NoExecutionAccess()
    session = ConversationSession(Conversation(gateway, access))
    capture = Capture(gateway, True)
    response = {"id": "reply-1", "function": {"name": "respond", "arguments": {
        "dialogue_act": "unsupported", "reply": "I cannot delete operational data."}}}

    def transport(url, payload):
        assert len(payload["tools"]) == 4
        message = {"role": "assistant", "tool_calls": [response]}
        return json.dumps({"model": "qwen3:8b", "message": message}).encode()

    capture.transport = transport
    rounds, final = capture.run(session, "Delete the operational collection.")
    assert len(rounds) == 1
    assert rounds[0].turn.status == "unsupported"
    assert "cannot" not in rounds[0].turn.response.casefold()
    assert final == rounds[0].turn.response


def test_direct_response_tool_rejects_unregistered_acts_and_mixed_objectives():
    response = {"id": "reply-1", "function": {"name": "respond", "arguments": {
        "dialogue_act": "unsupported", "reply": "Cannot perform this action."}}}
    assert proposal({"tool_calls": [response]}, ["unsupported"])["dialogue_acts"] == ["unsupported"]
    with pytest.raises(ValueError, match="Invalid direct response"):
        proposal({"tool_calls": [response]}, ["general"])
    with pytest.raises(ValueError, match="cannot be combined"):
        proposal({"tool_calls": [response, call()]}, ["unsupported"])
