from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import sqlite3

import pytest

from tests.test_conversation_session import Gateway
from tests.test_semantic_execution import data_client, read
from tools.agent.conversation_session import ConversationSession
from tools.conversation import Conversation
from tools.conversation_memory import ConversationOwners


def test_archive_supported_summary_categories_and_lifecycle(tmp_path):
    path = tmp_path / "memory.sqlite"
    owners = ConversationOwners(path)
    token, outsider = owners.provision(), owners.provision()
    mem = owners.authenticate(token)
    session = ConversationSession(Conversation(Gateway(), read(data_client())))
    sample = session.respond("Count courses and count postings").execution.steps[0].read
    group = replace(sample, operation="group", data={"buckets": [{"key": ["PRIVATE VALUE"]}]},
                    filters=({"field": {"name": "course_id"}, "operator": "eq", "value": "PRIVATE VALUE"},))
    select = replace(sample, operation="select", data={"total_documents": 1, "records": [{"name": "PRIVATE VALUE"}]})
    relation = replace(sample, operation="relationship", relationship="course_witness",
                       data={"rows": [{"name": "PRIVATE VALUE"}]})
    with pytest.raises(PermissionError):
        mem.archive_evidence("one", "test-chat", [group])
    mem.enable()
    mem.archive_evidence("one", "test-chat", [group, select, relation])
    with pytest.raises(ValueError):
        mem.archive_evidence("partial", "test-chat", [replace(group, complete=False)])
    with pytest.raises(ValueError):
        mem.archive_evidence("protected", "test-chat", [replace(relation, relationship="episode_prior_path")])
    reopened = ConversationOwners(path)
    stored = reopened.authenticate(token).list_archived_evidence()
    assert len(stored) == 1
    assert stored[0]["historical"] is True
    assert stored[0]["evidence"][0]["bucket_count"] == 1
    assert stored[0]["evidence"][0]["constraints"] == [{"field": "course_id", "operator": "eq"}]
    assert stored[0]["evidence"][2]["row_count"] == 1
    assert "PRIVATE VALUE" not in repr(stored)
    assert reopened.authenticate(outsider).list_archived_evidence() == []
    with sqlite3.connect(path) as db:
        db.execute("UPDATE v1_evidence_memory SET expires='2000-01-01T00:00:00+00:00'")
    assert reopened.authenticate(token).list_archived_evidence() == []
    assert reopened.authenticate(token).forget_archived_count("one")
    assert not reopened.authenticate(token).forget_archived_count("one")


def test_archive_concurrent_inserts_keep_bounded_owner_history(tmp_path):
    owners = ConversationOwners(tmp_path / "concurrent.sqlite")
    token = owners.provision()
    owners.authenticate(token).enable()
    session = ConversationSession(Conversation(Gateway(), read(data_client())))
    sample = session.respond("Count courses and count postings").execution.steps[0].read

    def archive(i):
        owners.authenticate(token).archive_evidence(str(i), "test-chat", [sample])

    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(archive, range(24)))
    history = owners.authenticate(token).list_archived_evidence()
    assert len(history) == len({row["request_id"] for row in history}) == 20


def test_session_keeps_bounded_metadata_and_addressable_earlier_results():
    now = [0]
    gateway, reader = Gateway(), data_client()
    session = ConversationSession(Conversation(gateway, read(reader)), evidence_ttl=10, clock=lambda: now[0])
    first = session.respond("Count courses and count postings")
    now[0] = 3
    recent = session.respond("Count courses and count postings")
    assert session.recent_verified(first.turn.request_id).turn.request_id == first.turn.request_id
    for _ in range(40):
        assert session.respond("repeat my last result").source_request_id == recent.turn.request_id
    assert len(session.turn_history) == 32
    assert len(gateway.calls) == 2 and len(reader.calls) == 4
    now[0] = 10
    assert session.recent_verified(first.turn.request_id) is None
    assert session.recent_verified(recent.turn.request_id) is not None
