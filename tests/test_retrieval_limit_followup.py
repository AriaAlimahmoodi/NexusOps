from types import SimpleNamespace

from tools.agent.conversation_session import ConversationSession, SessionReply
from tools.conversation import Conversation, Message, Turn
from tools.retrieval_context import RetrievalContext


def test_retrieval_limit_followup_uses_only_current_session_citation_metadata():
    conversation = Conversation(None, access=None)
    session = ConversationSession(conversation)
    prior = Turn(conversation_id=conversation.conversation_id, message=Message.parse("شواهد FPGA چیست؟"),
                 intent="retrieve", status="verified", response="منبع bs-cse.pdf", request_id="original",
                 semantic=SimpleNamespace(resolved_goals=(SimpleNamespace(operation="retrieve"),)))
    context = RetrievalContext("ready", '{"private":"not retained"}', (("evidence123", "real"),))
    session._record_verified(SessionReply(prior, retrieval_context=context))
    assert session.recall_last_verified().retrieval_context is None
    reply = session.respond("محدودیت شواهد بازیابی‌شده چیست؟")
    assert reply.turn.status == "verified"
    assert reply.source_request_id == "original"
    assert "evidence123" in reply.turn.response
    assert "verified_retrieval_limits_reused_no_new_read" in reply.diagnostics
    other = ConversationSession(Conversation(None, access=None))
    assert other.respond("محدودیت شواهد بازیابی‌شده چیست؟").turn.status != "verified"
