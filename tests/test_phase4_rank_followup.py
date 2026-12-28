from types import SimpleNamespace

from tools.agent.conversation_session import ConversationSession, SessionReply
from tools.agent.semantic_execution import ExecutionOutcome, StepOutcome
from tools.conversation import Conversation, Message, Turn


def test_rank_followup_uses_only_verified_session_evidence():
    conversation = Conversation(None, access=None)
    session = ConversationSession(conversation)
    prior = Turn(conversation_id=conversation.conversation_id, message=Message.parse("Rank five skills"),
                 intent="rank", status="verified", response="ranked", request_id="original")
    read = SimpleNamespace(status="success", complete=True, trace_id="trace", operation="group",
                           source="market", dataset="market", scope="operational", classification="synthetic",
                           data={"buckets": [{"key": ["python"], "documents": 10},
                                             {"key": ["sql"], "documents": 8}]})
    outcome = ExecutionOutcome("original", conversation.conversation_id, "trace", "success",
                               (StepOutcome(0, read),), complete=True, requests=1)
    session._record_verified(SessionReply(prior, outcome))
    item = session.respond("دربارهٔ نتیجهٔ دوم توضیح بده.")
    assert item.turn.status == "verified" and "sql" in item.turn.response and "8" in item.turn.response
    assert item.source_request_id == "original"
    assert item.diagnostics == ("verified_rank_evidence_reused_no_new_read",)
    source = session.respond("منبع این نتیجه چیست؟")
    assert source.turn.status == "verified" and "market" in source.turn.response and "trace" in source.turn.response
    assert source.source_request_id == item.turn.request_id
    other = ConversationSession(Conversation(None, access=None))
    assert other.respond("دربارهٔ نتیجهٔ دوم توضیح بده.").turn.status != "verified"
