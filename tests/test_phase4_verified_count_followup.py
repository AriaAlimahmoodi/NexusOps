from types import SimpleNamespace

import pytest

from tools.agent.conversation_session import (
    ConversationSession,
    SessionReply,
    _EXPLICIT_COUNT_REQUEST,
)
from tools.agent.semantic_execution import ExecutionOutcome, StepOutcome
from tools.conversation import Conversation, Message, Turn


class NeverModel:
    def classify_proposal(self, *_args, **_kwargs):
        raise AssertionError("A limitation explanation must use the current verified evidence.")


@pytest.mark.parametrize("language, question, expected", [
    ("en", "Explain what this count represents and its limitations.",
     "This result counts matching documents"),
    ("en", "Explain the limitations of that verified count and what it does not establish. "
            "Keep the prior result and scope unchanged.",
     "This result counts matching documents"),
    ("fa", "محدودیت این شمارش چیست و چه چیزی را ثابت نمی‌کند؟",
     "این نتیجه فقط تعداد اسناد منطبق را"),
])
def test_count_limitation_followup_reuses_owner_session_evidence_without_read(language, question, expected):
    conversation = Conversation(NeverModel(), access=None)
    session = ConversationSession(conversation)
    prior = Turn(
        conversation_id=conversation.conversation_id,
        message=Message.parse("Count synthetic postings containing Python"),
        intent="count", status="verified",
        response="job_postings_synthetic_iran_ce [operational; synthetic]: 22029 documents.",
        request_id="previous-request",
    )
    read = SimpleNamespace(
        status="success", operation="count", dataset="job_postings_synthetic_iran_ce",
        scope="operational", classification="synthetic", count_unit="documents",
        data={"total_documents": 22029}, complete=True, trace_id="previous-trace",
    )
    execution = ExecutionOutcome(
        request_id="previous-request", conversation_id=conversation.conversation_id,
        trace_id="previous-trace", status="success",
        steps=(StepOutcome(goal_position=0, read=read),), complete=True, requests=1,
    )
    session._last_verified = SessionReply(prior, execution)
    session._verified_at = session._clock()

    reply = session.respond_with_proposal(
        question,
        '{"dialogue_acts":[],"goals":[{"operation":"count",'
        '"dataset":"national_curriculum_catalog","scope":"operational",'
        '"classification":"real"}],"reply":null}',
    )

    assert reply.turn.status == "verified"
    assert reply.turn.intent == "explain_previous_result"
    assert reply.execution.trace_id == "previous-trace"
    assert reply.turn.request_id != prior.request_id
    assert reply.source_request_id == prior.request_id
    assert expected in reply.turn.response
    assert "national_curriculum_catalog" not in reply.turn.response
    assert reply.diagnostics == ("verified_count_evidence_reused_no_new_read",)


def test_count_limitation_followup_without_verified_session_result_does_not_claim_evidence():
    session = ConversationSession(Conversation(NeverModel(), access=None))

    reply = session.respond_with_proposal(
        "Explain the limitations of that verified count and what it does not establish.",
        '{"dialogue_acts":[],"goals":[{"operation":"count",'
        '"dataset":"national_curriculum_catalog","scope":"operational",'
        '"classification":"real"}],"reply":null}',
    )

    assert reply.turn.status != "verified"
    assert reply.turn.evidence is None


@pytest.mark.parametrize("question", [
    "How many synthetic job postings list Python? Explain what that count represents and its limitations.",
    "Count synthetic job postings containing Python, then explain the limitations.",
    "چه تعداد آگهی مصنوعی مهارت Python را دارند؟ محدودیت شمارش چیست؟",
])
def test_new_count_plus_explanation_is_not_mistaken_for_followup(question):
    assert _EXPLICIT_COUNT_REQUEST.search(question)


@pytest.mark.parametrize("question", [
    "Explain the limitations of that verified count and what it does not establish.",
    "محدودیت این شمارش چیست و چه چیزی را ثابت نمی‌کند؟",
])
def test_count_limitations_followup_without_new_count_request(question):
    assert not _EXPLICIT_COUNT_REQUEST.search(question)



@pytest.mark.parametrize("question, complete, expect_explanation", [
    ("How many synthetic job postings list Python? "
     "Explain what that count represents and its limitations.", True, True),
    ("How many synthetic job postings list Python?", True, False),
    ("Count synthetic job postings listing Python, then explain the limitations.", False, False),
])
def test_new_verified_count_explains_limits_when_requested(
    monkeypatch, question, complete, expect_explanation,
):
    from tools.agent import conversation_session, evidence_presentation

    conversation = Conversation(NeverModel(), access=object())
    session = ConversationSession(conversation)
    semantic = SimpleNamespace(intents=("count",), resolved_goals=())
    turn = Turn(
        conversation_id=conversation.conversation_id,
        message=Message.parse(question),
        intent="count", status="ready", response="", request_id="new-request",
        semantic=semantic,
    )
    read = SimpleNamespace(
        status="success", operation="count", count_unit="documents",
        data={"total_documents": 17}, complete=complete, trace_id="new-trace",
    )
    outcome = ExecutionOutcome(
        request_id="new-request", conversation_id=conversation.conversation_id,
        trace_id="new-trace", status="success" if complete else "partial",
        steps=(StepOutcome(goal_position=0, read=read),), complete=complete, requests=1,
    )
    monkeypatch.setattr(conversation, "respond_with_proposal", lambda *args, **kwargs: turn)
    monkeypatch.setattr(conversation_session, "SemanticExecution",
                        lambda access: SimpleNamespace(execute=lambda request: outcome))
    monkeypatch.setattr(evidence_presentation, "render_outcome",
                        lambda result, **kwargs: "17 documents." if complete else "Incomplete evidence.")

    reply = session.respond_with_proposal(question, "{}")

    assert reply.execution is outcome
    assert (reply.turn.status == "verified") is complete
    if expect_explanation:
        assert "17 documents." in reply.turn.response
        assert "This result counts matching documents" in reply.turn.response
        assert "does not establish completeness" in reply.turn.response
    else:
        assert "This result counts matching documents" not in reply.turn.response
