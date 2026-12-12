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
