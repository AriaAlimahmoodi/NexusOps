from fastapi.testclient import TestClient

from tools.agent.conversation_service import ConversationService
from tools.conversation_memory import ConversationOwners
from tools.persian_ui.app import create_app


def test_explicit_owner_transcript_lifecycle_and_restart(tmp_path, monkeypatch):
    state=tmp_path/"state.sqlite"
    monkeypatch.setenv("NEXUSOPS_UI_STATE_FILE",str(state))
    owners=ConversationOwners(state)
    first, second=owners.provision(), owners.provision()
    h={"Authorization":f"Bearer {first}"}
    other={"Authorization":f"Bearer {second}"}
    service=ConversationService(owners,access=None)
    client=TestClient(create_app(v1_conversation_service=service))
    assert client.get("/api/v1/chat/history").status_code==401
    turn=client.post("/api/v1/chat",headers=h,json={"question":"hello"}).json()
    sid=turn["session_id"]
    route=f"/api/v1/chat/history/{sid}"
    assert client.get(route,headers=h).status_code==404
    assert client.post(route,headers=h).status_code==403
    assert client.post(route,headers=other).status_code==404
    owners.authenticate(first).enable()
    denied=client.post("/api/v1/chat",headers=h,json={"question":"student_id st-123","session_id":sid}).json()
    assert denied["status"]=="unauthorized"
    reply=client.post("/api/v1/chat",headers=h,json={"question":"Who are you?","session_id":sid})
    assert reply.status_code==200
    archived=client.post(route,headers=h)
    assert archived.status_code==200 and archived.headers["Cache-Control"]=="no-store"
    assert [x["user"] for x in archived.json()["turns"]]==["hello","Who are you?"]
    assert archived.json()["historical"]
    assert client.get(route,headers=other).status_code==404
    assert client.delete(route,headers=other).status_code==404
    reopened=TestClient(create_app(v1_conversation_service=ConversationService(ConversationOwners(state),access=None)))
    assert reopened.get(route,headers=h).json()==archived.json()
    assert len(reopened.get("/api/v1/chat/history",headers=h).json()["conversations"])==1
    assert reopened.delete(route,headers=h).json()=={"deleted":True}
    assert reopened.get(route,headers=h).status_code==404
    client.post(route,headers=h)
    owners.authenticate(first).disable()
    assert reopened.get(route,headers=h).status_code==404
    owners.authenticate(first).enable()
    assert reopened.get(route,headers=h).status_code==404


def test_transcript_bounded_and_expired(tmp_path):
    import sqlite3
    from tools.conversation import Conversation
    from tools.agent.conversation_session import ConversationSession
    owners=ConversationOwners(tmp_path/"state.sqlite")
    token=owners.provision()
    memory=owners.authenticate(token)
    memory.enable()
    conversation=Conversation.authenticated(owners,token)
    session=ConversationSession(conversation)
    for _ in range(40):
        session.respond("hello")
    snapshot=session.transcript_snapshot()
    assert len(snapshot)==32
    memory.archive_transcript(conversation.conversation_id,snapshot)
    with sqlite3.connect(tmp_path/"state.sqlite") as db:
        db.execute("UPDATE v1_transcript_memory SET expires='2000-01-01T00:00:00+00:00'")
    assert memory.read_transcript(conversation.conversation_id) is None
    assert not memory.list_transcripts()
