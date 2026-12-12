from fastapi.testclient import TestClient

from tests.test_conversation_session import Gateway
from tests.test_semantic_execution import data_client, read
from tools.agent.conversation_service import ConversationService
from tools.agent.model_quota import QuotaSchedule, reset_seconds
from tools.conversation_memory import ConversationOwners
from tools.persian_ui.app import create_app


def test_quota_checkpoint_honors_daily_limit_and_paces_success(tmp_path):
    now = [1000.0]
    path = tmp_path / "quota.json"
    args = {"clock": lambda: now[0], "jitter": lambda low, high: 0.5}
    schedule = QuotaSchedule(path, **args)
    schedule.observe({"Retry-After": "720", "Authorization": "irrelevant"},
                     limited=True, retry_after=720, dimension="TPD")
    resumed = QuotaSchedule(path, **args)
    assert resumed.delay == 720.5
    assert resumed.state["headers"] == {"retry-after":"720"}
    now[0] += 721
    assert resumed.delay == 0
    resumed.observe({"x-ratelimit-limit-tokens":"8000"}, used_tokens=2400)
    assert resumed.delay == 18
    assert abs(reset_seconds("1h2m3.5s10ms") - 3723.51) < 1e-8


def test_opt_in_v1_http_runs_and_replays_verified_result_without_another_read(tmp_path, monkeypatch):
    state = tmp_path / "state.sqlite"
    monkeypatch.setenv("NEXUSOPS_UI_STATE_FILE", str(state))
    owners = ConversationOwners(state)
    token, other = owners.provision(), owners.provision()
    model, backend = Gateway(), data_client()
    now = [10.0]
    service = ConversationService(owners, access=read(backend), gateway=model, ttl=20, clock=lambda: now[0])
    client = TestClient(create_app(v1_conversation_service=service))
    path = "/api/v1/chat"
    headers = {"Authorization": f"Bearer {token}"}
    assert client.post(path, json={"question":"Count courses and count postings"}).status_code == 401
    first = client.post(path, headers=headers, json={"question":"Count courses and count postings"})
    assert first.status_code == 200 and first.headers["Cache-Control"] == "no-store"
    reply = first.json()
    assert reply["status"] == "verified"
    assert [item["data"]["total_documents"] for item in reply["evidence"]] == [2,3]
    recall = {"question":"repeat my last result","session_id":reply["session_id"]}
    assert client.post(path, headers={"Authorization": f"Bearer {other}"}, json=recall).status_code == 404
    previous = client.post(path, headers=headers, json=recall).json()
    assert previous["source_request_id"] == reply["request_id"]
    assert len(backend.calls) == 2 and len(model.calls) == 1
    now[0] += 21
    assert client.post(path, headers=headers, json=recall).status_code == 404
    assert TestClient(create_app()).post(path, headers=headers, json=recall).status_code == 404

def test_archived_evidence_expires_without_new_provider_call():
    from tools.agent.conversation_session import ConversationSession
    from tools.conversation import Conversation

    now = [0.0]
    model, backend = Gateway(), data_client()
    session = ConversationSession(Conversation(model, read(backend)), evidence_ttl=5, clock=lambda: now[0])
    assert session.respond("Count courses and count postings").turn.status == "verified"
    now[0] = 5
    assert session.respond("repeat my last result").turn.status == "empty_memory"
    assert len(backend.calls) == 2 and len(model.calls) == 1

def test_checkpoint_preserves_completed_rows_and_rejects_changed_fixtures(tmp_path):
    import json
    import pytest
    from scripts.phase4a_stabilization_evaluation import evaluate

    case = {"id":"a","text":"hello","expected":{"status":"general","goals":[]}}
    output = tmp_path / "checkpoint.json"
    class NeverCall:
        def classify(self, text):
            pytest.fail("A completed request should never run again.")
    # A model-independent successful request also has no model proposal.
    output.write_text(json.dumps([{**case,"observed":{"status":"general"},"proposal":None}]),encoding="utf-8")
    initial = output.read_bytes()
    evaluate([case], None, NeverCall(), output)
    assert output.read_bytes() == initial
    with pytest.raises(ValueError, match="frozen fixture"):
        evaluate([{**case,"text":"changed"}], None, NeverCall(), output)

def test_academic_style_adds_verified_source_and_preserves_numbers(tmp_path):
    from tools.agent.conversation_session import ConversationSession
    from tools.conversation import Conversation

    owners = ConversationOwners(tmp_path / "style.sqlite")
    token = owners.provision()
    memory = owners.authenticate(token)
    memory.enable()
    memory.remember_style("academic", "fixture-conversation", "fixture-request")
    backend = data_client()
    conversation = Conversation.authenticated(owners, token, authorized_gateway=Gateway(), access=read(backend))
    reply = ConversationSession(conversation).respond("Count courses and count postings")
    assert reply.turn.status == "verified"
    assert "Sources: " in reply.turn.response and "Synthetic findings apply to the stored scenario." in reply.turn.response
    assert [step.read.data["total_documents"] for step in reply.execution.steps] == [2,3]

def test_contextual_followup_only_transmits_shape_and_carries_verified_constraints():
    from tools.agent.conversation_session import ConversationSession
    from tools.conversation import Conversation
    from tools.conversation_gateway import Classification
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

    class Model:
        def classify(self, text):
            goal = dict(intent="count", operation="count", dataset=IRAN_CE_POSTINGS_ID,
                        source="job postings", filters=[
                            dict(field="skills", operator="eq", value="Python", evidence="with Python")])
            return Classification("count", "fixture", 0, None, None, ("count",), goals=(goal,))

        def classify_with_context(self, text, context):
            assert context == {"dataset":IRAN_CE_POSTINGS_ID,"operation":"count","filter_fields":["skills"]}
            assert text == "Now just during 2024"
            goal = dict(intent="count", operation="count", dataset=IRAN_CE_POSTINGS_ID,
                        source="during 2024", continuation="refine", date_field="published_at", date_span="2024")
            return Classification("count", "fixture", 0, None, None, ("count",), goals=(goal,))

    session = ConversationSession(Conversation(Model(), read(data_client())))
    assert session.respond("Count job postings with Python").turn.status == "verified"
    next_reply = session.respond("Now just during 2024")
    assert next_reply.turn.status == "verified"
    goal = next_reply.turn.semantic.resolved_goals[0]
    assert [(item.field, item.value) for item in goal.read.filters] == [
        ("skills", "python"), ("published_at", "2024-01-01"), ("published_at", "2025-01-01")]

def test_provider_limit_is_distinct_from_semantic_error_at_http_boundary(tmp_path, monkeypatch):
    from tools.conversation_gateway import ModelRateLimitError

    class LimitedGateway:
        def classify(self, text):
            raise ModelRateLimitError(73.2)

    state = tmp_path / "limited.sqlite"
    monkeypatch.setenv("NEXUSOPS_UI_STATE_FILE",str(state))
    owners = ConversationOwners(state)
    token = owners.provision()
    service = ConversationService(owners, access=read(data_client()), gateway=LimitedGateway())
    response = TestClient(create_app(v1_conversation_service=service)).post(
        "/api/v1/chat", headers={"Authorization":f"Bearer {token}"}, json={"question":"How many courses?"})
    assert response.status_code == 429
    assert response.headers["Retry-After"] == "74"
    assert response.json()["status"] == "infrastructure_failure"
    assert response.json()["evidence"] == []

def test_schema_entity_covered_by_validated_clause_without_optional_source():
    from tools.conversation import Conversation
    from tools.conversation_gateway import Classification
    from tools.semantic_relationships import CATALOG

    class Model:
        def classify(self, text):
            proposal = dict(intent="analysis", operation="group", dataset=CATALOG,
                            scope="operational", goal_span=text, keys=["study_level"])
            return Classification("analysis", "fixture", 0, None, None, ("analysis",),
                                  ("national curriculum catalog",), goals=(proposal,))

    turn = Conversation(Model()).respond("Summarize the national curriculum catalog by degree level")
    assert turn.status == "ready"


def test_unrepresented_constraint_never_executes_unfiltered_read():
    from tools.conversation import Conversation
    from tools.conversation_gateway import Classification
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

    class Model:
        def classify(self, text):
            proposal = dict(intent="count", operation="count", dataset=IRAN_CE_POSTINGS_ID,
                            scope="operational", goal_span=text)
            return Classification("count", "fixture", 0, None, None, ("count",),
                                  constraints=("excluding Rust",), goals=(proposal,))

    turn = Conversation(Model()).respond("Count postings excluding Rust")
    assert turn.status == "needs_clarification"
    assert turn.handoff is None

def test_archived_evidence_survives_reopen_and_remains_owner_isolated(tmp_path):
    from tools.agent.conversation_session import ConversationSession
    from tools.conversation import Conversation
    from tools.conversation_memory import ConversationOwners

    path = tmp_path / "archive.sqlite"
    owners = ConversationOwners(path)
    token, other = owners.provision(), owners.provision()
    model, backend = Gateway(), data_client()
    conversation = Conversation.authenticated(owners, token, authorized_gateway=model, access=read(backend))
    conversation.memory.enable()
    session = ConversationSession(conversation)
    reply = session.respond("Count courses and count postings")
    request_id = session.archive_last_verified()
    assert request_id == reply.turn.request_id
    reopened = ConversationOwners(path)
    memory = reopened.authenticate(token)
    archived = memory.archived_count(request_id)
    assert archived["historical"]
    assert [row["total"] for row in archived["evidence"]] == [2,3]
    assert reopened.authenticate(other).archived_count(request_id) is None
    assert len(backend.calls) == 2 and len(model.calls) == 1
    memory.disable()
    memory.enable()
    assert memory.archived_count(request_id) is None
