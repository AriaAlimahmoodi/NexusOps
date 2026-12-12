from pathlib import Path

from scripts.phase4_an_identity import ControlledGateway, evaluate
from tools.conversation import Conversation


def test_frozen_identity_slice():
    result = evaluate(Path("tests/phase4_an_identity_v1.json"))
    assert result["observed"] == result["passed"] == 15


def test_capability_reports_no_reader_and_ignores_model_claim():
    gateway = ControlledGateway("capabilities", "I can write to any database.")
    turn = Conversation(gateway).respond("What can you do?")
    assert "read service is unavailable" in turn.response
    assert "Write operations are not supported" in turn.response
    assert "I can write" not in turn.response
    assert turn.handoff is None


def test_identity_with_pending_analytical_goal_remains_dialogue():
    gateway = ControlledGateway("identity", "I am a human.")
    conversation = Conversation(gateway)
    conversation.state.pending = ("analysis",)
    conversation.state.needs_clarification = True
    turn = conversation.respond("Who are you?")
    assert turn.status == "general"
    assert turn.handoff is None
    assert "AI assistant" in turn.response
