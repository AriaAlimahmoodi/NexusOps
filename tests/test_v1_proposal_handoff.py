import json

import pytest
from fastapi.testclient import TestClient

from tools.agent.conversation_service import ConversationService
from tools.agent.llm_settings import LLMSettings
from tools.agent.model_failover import HybridModelGateway
from tools.conversation_gateway import ModelGateway
from tools.conversation_memory import ConversationOwners
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.persian_ui.app import create_app
from tools.semantic_relationships import CATALOG
from tests.test_semantic_execution import data_client, read


def canonical_count_proposal(*goals):
    return json.dumps({"dialogue_acts": [], "goals": list(goals), "reply": None})


def count_goal(dataset, span, **slots):
    return {"operation": "count", "dataset": dataset, "scope": "operational",
            "goal_span": span, **slots}


@pytest.fixture
def harness(tmp_path, monkeypatch):
    import tools.dataset_registry as registry

    original = registry.list_registered_datasets

    def static_catalog(*, include_dynamic=False, client=None):
        return original(include_dynamic=False, client=client)

    monkeypatch.setattr(registry, "list_registered_datasets", static_catalog)
    state = tmp_path / "v1.sqlite3"
    owners = ConversationOwners(state)
    owner_token = owners.provision()
    other_token = owners.provision()
    backend = data_client()
    primary = ModelGateway(LLMSettings("groq", "https://provider.invalid/openai/v1",
                                       "qwen/qwen3.8-27b", "test-only", 1))
    primary._send = lambda *_a, **_kw: pytest.fail("Proposal handoff must not call a provider.")
    gateway = HybridModelGateway(primary, ModelGateway(LLMSettings(
        "ollama", "http://ollama.invalid/v1", "qwen3:8b", "", 1)))
    service = ConversationService(owners, access=read(backend), gateway=gateway)
    client = TestClient(create_app(v1_conversation_service=service,
                                   state_file=tmp_path / "app-state.sqlite3"))
    return client, backend, owner_token, other_token, primary


def post_proposal(harness, question, proposal, *, session_id="", token=None):
    client, *_ = harness
    return client.post("/api/v1/chat/proposal",
                       headers={"Authorization": f"Bearer {token or harness[2]}"},
                       json={"question": question, "proposal": proposal, "session_id": session_id})


def post_recovery(harness, question, session_id, *, token=None):
    client, *_ = harness
    return client.post("/api/v1/chat/proposal/recover",
                       headers={"Authorization": f"Bearer {token or harness[2]}"},
                       json={"question": question, "session_id": session_id})


def test_valid_proposal_uses_one_existing_typed_session_without_second_inference(harness):
    proposal = canonical_count_proposal(
        count_goal(CATALOG, "Count courses"),
        count_goal(MARKET, "count postings"),
    )
    response = post_proposal(harness, "Count courses and count postings", proposal)
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "verified"
    assert [item["data"]["total_documents"] for item in result["evidence"]] == [2, 3]
    assert result["model"] == {"provider": "n8n_model_gateway",
                                "model": "nexusops-v1-understanding",
                                "routing_reason": None}
    assert len(harness[1].calls) == 2
    assert harness[4].last_semantic_error is None


def test_proposal_followup_preserves_previous_count_filter_and_rejects_other_owner(harness):
    session_id = "n8n-abcdef0123456789abcdef0123456789"
    initial = canonical_count_proposal(count_goal(
        MARKET, "Count job postings including Python",
        filters=[{"field": "skills", "operator": "eq", "value": "Python", "evidence": "Python"}],
    ))
    first = post_proposal(harness, "Count job postings including Python", initial, session_id=session_id)
    assert first.json()["status"] == "verified"
    assert first.json()["evidence"][0]["data"]["total_documents"] == 2

    question = "Now just during 2024"
    refinement = canonical_count_proposal(count_goal(
        MARKET, question, continuation="refine", date_field="published_at", date_span="2024",
    ))
    backend = harness[1]
    original_reads = len(backend.calls)
    denied = post_proposal(harness, question, refinement, session_id=session_id, token=harness[3])
    assert denied.status_code == 404
    assert len(backend.calls) == original_reads
    followup = post_proposal(harness, question, refinement, session_id=session_id)
    assert followup.json()["status"] == "verified"
    assert followup.json()["session_id"] == session_id
    assert len(backend.calls) == original_reads + 1
    query = json.dumps(backend.calls[-1])
    assert '"skills": "python"' in query
    assert '"gte": "2024-01-01"' in query
    assert '"lt": "2025-01-01"' in query


def test_anaphoric_skill_followup_inherits_year_only_from_same_owner_session(harness):
    session_id = "n8n-abcdef0123456789abcdef0123456789"
    initial_question = "How many synthetic job postings were published in 2024?"
    initial = canonical_count_proposal(count_goal(
        MARKET, initial_question, date_field="published_at", date_span="2024",
    ))
    first = post_proposal(harness, initial_question, initial, session_id=session_id)
    assert first.json()["status"] == "verified"

    followup_question = "How many of those list Python?"
    followup_proposal = canonical_count_proposal(count_goal(
        MARKET, followup_question,
        filters=[{"field": "skills", "operator": "eq", "value": "Python", "evidence": "Python"}],
    ))
    backend = harness[1]
    before = len(backend.calls)
    followup = post_proposal(harness, followup_question, followup_proposal, session_id=session_id)

    assert followup.json()["status"] == "verified"
    # One bounded skill-grounding lookup and the final date+skill count are
    # expected; the existing resolver owns both reads.
    assert len(backend.calls) == before + 2
    query = json.dumps(backend.calls[-1])
    assert '"skills": "python"' in query
    assert '"gte": "2024-01-01"' in query
    assert '"lt": "2025-01-01"' in query


def test_anaphoric_count_followup_without_owner_bound_context_clarifies_before_read(harness):
    question = "How many of those list Python?"
    proposal = canonical_count_proposal(count_goal(
        MARKET, question,
        filters=[{"field": "skills", "operator": "eq", "value": "Python", "evidence": "Python"}],
    ))
    backend = harness[1]
    before = len(backend.calls)

    response = post_proposal(harness, question, proposal, session_id="n8n-new-unbound-session")

    assert response.status_code == 200
    assert response.json()["status"] == "needs_clarification"
    assert response.json()["evidence"] == []
    assert len(backend.calls) == before


def test_recovery_error_handoff_is_owner_bound_and_never_reinterprets_or_reads_on_ambiguity(harness):
    session_id = "n8n-abcdef0123456789abcdef0123456789"
    initial_question = "Count job postings with Python published in 2021"
    initial = canonical_count_proposal(count_goal(
        MARKET, initial_question,
        filters=[{"field": "skills", "operator": "eq", "value": "Python", "evidence": "Python"}],
        date_field="published_at", date_span="2021",
    ))
    first = post_proposal(harness, initial_question, initial, session_id=session_id)
    assert first.status_code == 200 and first.json()["status"] == "verified"
    assert first.json()["evidence"][0]["data"]["total_documents"] == 0
    assert first.json()["model"]["provider"] == "n8n_model_gateway"

    backend = harness[1]
    before = len(backend.calls)
    recovered = post_recovery(harness, "Instead use sql, keeping the date unchanged.", session_id)
    assert recovered.status_code == 200
    assert recovered.json()["status"] == "verified"
    assert recovered.json()["model"] == {
        "provider": "deterministic_followup_recovery", "model": "none",
        "routing_reason": "validated_literal_followup_recovery",
    }
    # The canonical resolver performs its bounded skill grounding read and the
    # final count read; neither is a second model interpretation.
    assert len(backend.calls) == before + 2
    query = json.dumps(backend.calls[-1])
    assert '"skills": "sql"' in query
    assert '"gte": "2021-01-01"' in query and '"lt": "2022-01-01"' in query

    after_verified_recovery = len(backend.calls)
    denied = post_recovery(harness, "Instead use Python and Java, keeping the date unchanged.",
                           session_id, token=harness[3])
    assert denied.status_code == 404
    ambiguous = post_recovery(harness, "Instead use Python and Java, keeping the date unchanged.",
                              session_id)
    assert ambiguous.status_code == 200
    assert ambiguous.json()["status"] == "needs_clarification"
    assert len(backend.calls) == after_verified_recovery


def test_proposal_handoff_binds_n8n_session_once_and_reuses_it_for_same_owner(harness):
    proposal = canonical_count_proposal(count_goal(CATALOG, "Count courses"))
    session_id = "n8n-0123456789abcdef0123456789abcdef"

    first = post_proposal(harness, "Count courses", proposal, session_id=session_id)
    assert first.status_code == 200
    assert first.json()["session_id"] == session_id

    second = post_proposal(harness, "Show the previous result again",
                           canonical_count_proposal(), session_id=session_id)
    assert second.status_code == 200
    assert second.json()["session_id"] == session_id
    assert second.json()["status"] == "verified"
    assert "Previous verified result" in second.json()["answer"]
    assert len(harness[1].calls) == 1

    cross_owner = post_proposal(harness, "Count courses", proposal,
                                session_id=session_id, token=harness[3])
    assert cross_owner.status_code == 404
    assert len(harness[1].calls) == 1


@pytest.mark.parametrize("question,proposal", [
    ("Count courses and count postings", "{"),
    ("Count courses", canonical_count_proposal(
        {"operation": "delete", "dataset": CATALOG, "scope": "operational", "goal_span": "Count courses"})),
    ("Count courses", canonical_count_proposal(
        count_goal("unregistered_dataset", "Count courses"))),
    ("Count courses", canonical_count_proposal(
        count_goal(CATALOG, "Count courses", filters=[{"field": "unknown_field", "operator": "eq",
                                                         "value": "x", "evidence": "x"}]))),
    ("Count courses", canonical_count_proposal(
        count_goal(CATALOG, "Count courses", fields=["person_id"]))),
])
def test_malformed_unsupported_unregistered_and_protected_proposals_do_not_read(harness, question, proposal):
    response = post_proposal(harness, question, proposal)
    assert response.status_code == 200
    assert response.json()["status"] in {"semantic_failure", "unauthorized"}
    assert harness[1].calls == []


def test_explicit_constraint_omission_clarifies_without_read(harness):
    response = post_proposal(
        harness, "Count postings with skill Python",
        canonical_count_proposal(count_goal(MARKET, "Count postings with skill Python")),
    )
    assert response.status_code == 200
    assert response.json()["status"] == "needs_clarification"
    assert harness[1].calls == []


def test_owner_bound_session_rejects_another_owner_before_any_read(harness):
    proposal = canonical_count_proposal(count_goal(CATALOG, "Count courses"))
    first = post_proposal(harness, "Count courses", proposal)
    assert first.status_code == 200 and first.json()["status"] == "verified"
    denied = post_proposal(harness, "Count courses", proposal,
                           session_id=first.json()["session_id"], token=harness[3])
    assert denied.status_code == 404
    assert len(harness[1].calls) == 1


def test_handoff_requires_owner_auth_and_rejects_oversized_proposal(harness):
    client = harness[0]
    body = {"question": "Count courses", "proposal": "{}"}
    assert client.post("/api/v1/chat/proposal", json=body).status_code == 401
    owner_forged = {**body, "owner_id": "some-owner"}
    assert client.post("/api/v1/chat/proposal",
                       headers={"Authorization": f"Bearer {harness[2]}"},
                       json=owner_forged).status_code == 422
    too_large = {"question": "Count courses", "proposal": "x" * 65537}
    assert client.post("/api/v1/chat/proposal",
                       headers={"Authorization": f"Bearer {harness[2]}"},
                       json=too_large).status_code == 422
    assert harness[1].calls == []


def test_handoff_rejects_unsafe_n8n_session_identifier_before_read(harness):
    response = post_proposal(harness, "Count courses",
                             canonical_count_proposal(count_goal(CATALOG, "Count courses")),
                             session_id="bad\nidentifier")
    assert response.status_code == 422
    assert harness[1].calls == []


def test_normal_chat_still_rejects_unknown_client_session_id(harness):
    client = harness[0]
    response = client.post("/api/v1/chat",
                           headers={"Authorization": f"Bearer {harness[2]}"},
                           json={"question": "hello", "session_id": "n8n-unknown"})
    assert response.status_code == 404
    assert harness[1].calls == []


def test_proposal_validation_does_not_consume_quota_or_obey_provider_cooldown(monkeypatch):
    import tools.dataset_registry as registry

    original = registry.list_registered_datasets
    monkeypatch.setattr(registry, "list_registered_datasets",
                        lambda *, include_dynamic=False, client=None:
                        original(include_dynamic=False, client=client))
    class Quota:
        delay = 600

        def __init__(self):
            self.observations = []

        def observe(self, *args, **kwargs):
            self.observations.append((args, kwargs))

    quota = Quota()
    gateway = ModelGateway(LLMSettings("groq", "https://provider.invalid/openai/v1",
                                       "qwen/qwen3.8-27b", "test-only", 1), quota=quota)
    gateway._send = lambda *_a, **_kw: pytest.fail("Proposal validation must not call a provider.")
    proposal = json.dumps({"dialogue_acts": ["thanks"], "goals": [], "reply": "You are welcome."})
    result = gateway.classify_proposal("Thanks", proposal)
    assert result.intent == "thanks"
    assert result.provider == "n8n_model_gateway"
    assert result.model == "nexusops-v1-understanding"
    assert quota.observations == []


@pytest.mark.parametrize("provider, base_url, model", [
    ("groq", "https://provider.invalid/openai/v1", "qwen/qwen3.8-27b"),
    ("ollama", "http://ollama.invalid/v1", "qwen3:8b"),
])
def test_canonical_proposal_is_independent_of_provider_wire_format(
    harness, monkeypatch, provider, base_url, model,
):
    monkeypatch.setenv("NEXUSOPS_GROQ_STRICT_STRUCTURED_OUTPUTS", "1")
    gateway = ModelGateway(LLMSettings(provider, base_url, model, "test-only", 1),
                           include_dynamic_catalog=False)
    gateway._send = lambda *_a, **_kw: pytest.fail("Unexpected provider call.")
    question = "Count courses"
    result = gateway.classify_proposal(question, canonical_count_proposal(count_goal(CATALOG, question)))
    assert result.intents == ("count",)


def test_existing_chat_route_still_interprets_once_and_keeps_response_contract(harness):
    client = harness[0]
    proposal = canonical_count_proposal(
        count_goal(CATALOG, "Count courses"),
        count_goal(MARKET, "count postings"),
    )
    harness[4]._send = lambda *_a, **_kw: json.dumps({
        "model": "qwen/qwen3.8-27b", "choices": [{
            "message": {"content": proposal}, "finish_reason": "stop"}],
    }).encode()
    response = client.post("/api/v1/chat", headers={"Authorization": f"Bearer {harness[2]}"},
                           json={"question": "Count courses and count postings"})
    assert response.status_code == 200
    assert {"session_id", "request_id", "status", "answer", "evidence"} <= response.json().keys()
    assert len(harness[1].calls) == 2
