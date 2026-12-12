import pytest

from tools.conversation import Conversation, Message


@pytest.mark.parametrize("text", ["", " ", "\u200c", "a" * 4001, "x\x00", "x\u202e"])
def test_invalid(text):
    with pytest.raises(ValueError):
        Message.parse(text)


@pytest.mark.parametrize("identifier", ["C++", "C#", ".NET", "REST API", "CSE-112", "CS-۱۲", "«كي ۱۲»"])
def test_identifier(identifier):
    text = "يك ۳ " + identifier
    message = Message.parse(text)
    assert message.original == text
    assert message.normalized == "یک 3 " + identifier


def test_repair_isolation_and_topic_change():
    first, second = Conversation(), Conversation()
    assert first.respond("Python").status == "needs_clarification"
    assert first.respond("Python").status == "unsupported"
    assert second.respond("Python").status == "needs_clarification"
    assert first.respond("تو کی هستی؟").intent == "identity"
    assert first.respond("hello!").message.language == "en"
    assert second.respond("بی‌خیال").intent == "cancel"

def test_preference_lifecycle(tmp_path):
    from datetime import datetime, timezone
    from tools.conversation_memory import PreferenceMemory

    path = tmp_path / "synthetic-ui-state.sqlite3"
    first = PreferenceMemory(path, "synthetic-a")
    other = PreferenceMemory(path, "synthetic-b")
    with pytest.raises(PermissionError):
        first.remember_style("concise", "c1", "m1")
    first.enable()
    first.remember_style("concise", "c1", "m1")
    reopened = PreferenceMemory(path, "synthetic-a")
    assert reopened.inspect()["style"] == "concise"
    assert other.inspect() is None
    reopened.remember_style("detailed", "c2", "m2")
    assert first.inspect()["revision"] == 2
    reopened.remember_style("detailed", "c2", "m3")
    assert first.inspect()["revision"] == 2
    assert reopened.forget()
    assert first.inspect() is None
    first.remember_style("academic", "c3", "m4", expires=datetime(2020, 1, 1, tzinfo=timezone.utc))
    assert reopened.inspect() is None
    first.disable()
    with pytest.raises(PermissionError):
        reopened.remember_style("academic", "c3", "m5")
    with pytest.raises(PermissionError):
        PreferenceMemory(path, "")

def test_authenticated_cross_session(tmp_path):
    from tools.conversation_memory import ConversationOwners
    path = tmp_path / "synthetic.sqlite3"
    owners = ConversationOwners(path)
    token = owners.provision()
    first = Conversation.authenticated(owners, token)
    assert first.respond("enable memory").status == "success"
    assert first.respond("remember my style as concise").status == "success"
    reopened = Conversation.authenticated(ConversationOwners(path), token)
    assert reopened.respond("what is my style?").response == "concise"
    other = Conversation.authenticated(owners, owners.provision())
    assert other.respond("what is my style?").response == "No saved style."
    with pytest.raises(PermissionError):
        Conversation.authenticated(owners, first.conversation_id)
    assert Conversation().respond("what is my style?").status == "unauthorized"
    assert reopened.respond("remember my style as academic").status == "success"
    assert first.respond("what is my style?").response == "academic"
    assert reopened.respond("forget my style").status == "success"
    assert first.respond("what is my style?").response == "No saved style."

@pytest.mark.parametrize(("expression", "start", "end"), [
    ("last year", "2024-01-01", "2025-01-01"), ("last three months", "2024-10-01", "2025-01-01"),
    ("2024-02-29", "2024-02-29", "2024-03-01"), ("December 2024", "2024-12-01", "2025-01-01"),
    ("2024", "2024-01-01", "2025-01-01"),
])
def test_period(expression, start, end):
    from datetime import datetime, timezone
    from tools.conversation_semantics import interpret_period
    actual = interpret_period(expression, datetime(2025, 1, 15, tzinfo=timezone.utc))
    assert (actual.start.isoformat(), actual.end_exclusive.isoformat()) == (start, end)


def test_logical_handoff():
    turn = Conversation().respond("count documents in national_curriculum_catalog")
    assert turn.semantic.dataset == turn.handoff.dataset
    assert turn.semantic.request_id == turn.request_id
    assert turn.semantic.status == "ready"

@pytest.mark.parametrize(("field", "value"), [("study level", "master"), ("language", "fa"),
                                             ("reviewed metric", "demand_share"), ("reviewed relationship", "course_witness")])
def test_named_memory(tmp_path, field, value):
    from tools.conversation_memory import ConversationOwners
    owners = ConversationOwners(tmp_path / "synthetic.sqlite3")
    token = owners.provision()
    first = Conversation.authenticated(owners, token)
    first.respond("enable memory")
    assert first.respond(f"remember my {field} as {value}").status == "success"
    reopened = Conversation.authenticated(owners, token)
    assert reopened.respond(f"recall my {field}").response == value
    first.respond("disable memory")
    assert reopened.respond(f"recall my {field}").response == "No saved value."

