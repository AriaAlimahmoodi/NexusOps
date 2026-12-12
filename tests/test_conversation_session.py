from tools.agent.conversation_session import ConversationSession
from tools.conversation import Conversation
from tools.conversation_gateway import Classification
from tests.test_semantic_execution import data_client, read, CATALOG, MARKET


class Gateway:
    def __init__(self):
        self.calls = []

    def classify(self, text):
        self.calls.append(text)
        if text == "cancel":
            return Classification("cancel", "fixture", 0, None, None, ("cancel",), reply="Cancelled.")
        return Classification("count", "fixture", 0, None, None, ("count",), goals=(
            dict(intent="count", operation="count", dataset=CATALOG, scope="operational",
                 goal_span="Count courses", source="courses"),
            dict(intent="count", operation="count", dataset=MARKET, scope="operational",
                 goal_span="count postings", source="postings"),
        ))


def test_session_executes_once_and_keeps_separate_evidence():
    gateway, client = Gateway(), data_client()
    session = ConversationSession(Conversation(gateway, read(client)))
    result = session.respond("Count courses and count postings")
    assert result.turn.status == "verified"
    assert result.execution.complete and result.execution.requests == 2
    assert "2 documents" in result.turn.response and "3 documents" in result.turn.response
    assert "[operational; real]" in result.turn.response
    assert "[operational; synthetic]" in result.turn.response
    assert len(gateway.calls) == 1 and len(client.calls) == 2
    assert result.turn.request_id == result.execution.request_id
    assert session.conversation.state.result_trace == result.execution.trace_id
    result.execution.steps[0].read.data["total_documents"] = 999
    recalled = session.recall_last_verified()
    assert recalled.execution.steps[0].read.data["total_documents"] == 2
    assert len(gateway.calls) == 1 and len(client.calls) == 2


def test_partial_does_not_become_verified_or_recalled(monkeypatch):
    import tools.analytical_access as phase3
    client = data_client()
    session = ConversationSession(Conversation(Gateway(), read(client)))
    session.respond("Count courses and count postings")
    monkeypatch.setattr(phase3, "MAX_REQUESTS", 1)
    result = session.respond("Count courses and count postings")
    assert result.turn.status == "partial"
    assert "No complete verified result" in result.turn.response
    assert session.recall_last_verified() is None
    assert session.conversation.state.result_trace is None


def test_cancel_and_session_isolation():
    client = data_client()
    session = ConversationSession(Conversation(Gateway(), read(client)))
    other = ConversationSession(Conversation(Gateway(), read(client)))
    session.respond("Count courses and count postings")
    assert other.recall_last_verified() is None
    session.respond("cancel")
    assert session.recall_last_verified() is None
    assert len(client.calls) == 2


def test_no_reader_does_not_invent_execution():
    result = ConversationSession(Conversation(Gateway())).respond("Count courses and count postings")
    assert result.turn.status == "ready"
    assert result.execution is None


def test_legacy_count_not_read_twice():
    client = data_client()
    session = ConversationSession(Conversation(access=read(client)))
    result = session.respond(f"count documents in {CATALOG}")
    assert result.turn.status == "verified"
    assert result.execution is None and result.turn.evidence is not None
    assert len(client.calls) == 1
