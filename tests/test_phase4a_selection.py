import pytest
from tools.agent.llm_settings import LLMSettings, load_v1_settings
from tools.conversation_gateway import ModelGateway, source_span
from tools.conversation_calendar import civil_date
from datetime import date

@pytest.mark.parametrize("task", ["understanding", "generation", "memory", "reasoning"])
def test_explicit_task_selection(task):
    with pytest.raises(ValueError, match="Configure"):
        load_v1_settings(task, {"OLLAMA_MODEL":"qwen3:8b"})
    prefix = "NEXUSOPS_V1_" + task.upper()
    env = {prefix+"_PROVIDER":"ollama", prefix+"_MODEL":"qwen3:8b"}
    assert load_v1_settings(task, env).model == "qwen3:8b"
    env[prefix+"_MODEL"] = "Qwen3:4B"
    with pytest.raises(ValueError, match="retired"):
        load_v1_settings(task, env)

@pytest.mark.parametrize("name", ["qwen3:4b","ollama/qwen3:4b-q4_K_M","Qwen/Qwen3-4B"])
def test_direct_gateway_rejects_retired(name):
    with pytest.raises(ValueError):
        ModelGateway(LLMSettings("ollama", "unused", name, "", 1))

def test_grounded_span():
    assert source_span("در ۲۰۲۴ چند آگهی SQL داشتیم؟", "2024") == "۲۰۲۴"
    assert source_span("تقاضای C++ چیست؟", "c++") == "C++"
    with pytest.raises(ValueError):
        source_span("PostgreSQL", "SQL")
    with pytest.raises(ValueError):
        source_span("سال آینده", "next year")

def test_persian_calendar():
    assert civil_date(1403,12,30) == date(2025,3,20)
    assert civil_date(1404,1,1) == date(2025,3,21)
    with pytest.raises(ValueError):
        civil_date(1402,12,30)

def test_explicit_scope_requires_unique_target():
    from tools.conversation_semantics import explicit_reference
    assert explicit_reference("reference job_postings synthetic") == ("reference", "job_postings", "synthetic")
    assert explicit_reference("reference job_postings") == ("reference", None, None)
    assert explicit_reference("reference job_postings real synthetic") == ("reference", None, None)
    assert explicit_reference("compare market demand") is None

@pytest.mark.parametrize(("expression", "start", "end"), [
    ("مارس ۲۰۲۴", "2024-03-01", "2024-04-01"),
    ("from March to May 2024", "2024-03-01", "2024-06-01"),
    ("از فروردین تا خرداد ۱۴۰۳", "2024-03-20", "2024-06-21"),
    ("before 2024", None, "2024-01-01"),
    ("after 2024-02-29", "2024-03-01", None),
])
def test_extended_periods(expression, start, end):
    from datetime import datetime, timezone
    from tools.conversation_semantics import interpret_period
    actual = interpret_period(expression, datetime(2026, 12, 12, tzinfo=timezone.utc))
    assert tuple(str(x) if x else None for x in (actual.start, actual.end_exclusive)) == (start, end)

def test_social_slots_are_discarded_before_grounding():
    import json
    from tools.conversation import Conversation

    class SocialGateway(ModelGateway):
        def _send(self, url, payload):
            obj = {"intents": ["capabilities"], "entities": ["assistant topics"], "constraints": [],
                   "periods": [], "metrics": [], "relationships": []}
            return json.dumps({"model":"fixture","message":{"content":json.dumps(obj)}}).encode()

    gateway = SocialGateway(LLMSettings("ollama", "http://localhost/v1", "fixture", "", 1))
    turn = Conversation(gateway).respond("What are your capabilities?")
    assert turn.semantic.intents == ("capabilities",)
    assert turn.semantic.proposed_entities == ()
    assert turn.semantic.analytical_goals == ()

def test_natural_metric_handoff():
    from tools.conversation import Conversation
    from tools.conversation_gateway import Classification

    class Gateway:
        def classify(self, text):
            return Classification("analysis", "fixture", 0, None, None, ("analysis",))

    turn = Conversation(Gateway()).respond("Show the average course satisfaction.")
    assert turn.semantic.metric_versions == (("mean_satisfaction_1_to_5", "1.0.0"),)
    assert turn.semantic.analytical_goals == ("analysis",)
    assert turn.semantic.clarification_reasons

@pytest.mark.parametrize(("text", "condition"), [
    ("How many job postings mention Python?", "eq"),
    ("Count job ads without Python during 2024.", "neq"),
    ("چند آگهی استخدام با Python در ۲۰۲۴ منتشر شد؟", "eq"),
])
def test_grounded_count_handoff(text, condition):
    from types import SimpleNamespace
    from tools.conversation import Conversation
    from tools.conversation_gateway import Classification

    class Gateway:
        def classify(self, text):
            from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
            evidence = "without Python" if condition == "neq" else "Python"
            proposal = {"intent": "count", "operation": "count", "dataset": IRAN_CE_POSTINGS_ID,
                        "source": text, "filters": [{"field": "skills", "operator": condition,
                                                     "value": "Python", "evidence": evidence}]}
            return Classification("count", "fixture", 0, None, None, ("count",), ("Python",), goals=(proposal,))

    class Access:
        def execute(self, request):
            assert request.operation == "counts"
            return SimpleNamespace(complete=True, status="success", data={"counts": {"0": 20}}, trace_id="fixture")

    turn = Conversation(Gateway(), Access()).respond(text)
    assert turn.status == "ready"
    assert turn.handoff.filters[0].operator.value == condition
    assert turn.semantic.goal_slots[0].filters == turn.handoff.filters
    assert turn.semantic.classification == "synthetic"


def test_personal_identifier_is_not_sent_to_gateway():
    from tools.conversation import Conversation

    class Gateway:
        def classify(self, text):
            pytest.fail("Sensitive identifier was sent to the model")

    assert Conversation(Gateway()).respond("Find student ID ST-000014").status == "unauthorized"

def test_structured_goals_keep_different_sources_and_reject_private_projection():
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.semantic_relationships import CATALOG, OUTCOMES
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

    text = "Count job postings and show national catalog course codes"
    now = datetime(2026, 12, 12, tzinfo=timezone.utc)
    posting = resolve_goal(dict(intent="count", operation="count", dataset=IRAN_CE_POSTINGS_ID,
                                source="job postings"), text, now, None)
    catalog = resolve_goal(dict(intent="analysis", operation="select", dataset=CATALOG,
                                source="national catalog", fields=["course_id"]), text, now, None)
    assert (posting.status, catalog.status) == ("ready", "ready")
    assert posting.read.fields == ()
    assert catalog.read.fields == ("course_id",)
    assert (posting.classification, catalog.classification) == ("synthetic", "real")
    private = resolve_goal(dict(intent="analysis", operation="select", dataset=OUTCOMES,
                                source="student records", fields=["person_id"]),
                           "Show student records", now, None)
    assert private.status == "unauthorized"
    assert private.read is None


def test_structured_goal_rejects_unspoken_exclusion():
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
    goal = resolve_goal(dict(intent="count", operation="count", dataset=IRAN_CE_POSTINGS_ID,
                             source="job ads", filters=[dict(field="skills", operator="neq",
                                                           value="SQL", evidence="with SQL")]),
                        "Count job ads with SQL", datetime(2026, 12, 12, tzinfo=timezone.utc), None)
    assert goal.issue == "unverified_filter_polarity"
    assert goal.read is None

def test_local_identity_checks_owner_before_composite_lookup(tmp_path):
    from types import SimpleNamespace
    from tools.conversation import Conversation
    from tools.conversation_identity import StudentIdentityAccess
    from tools.conversation_memory import ConversationOwners

    class Reader:
        def __init__(self):
            self.reads = []

        def execute(self, request):
            self.reads.append(request)
            return SimpleNamespace(status="success", complete=True, data={"total_documents": 1})

    reader = Reader()
    path = ConversationOwners(tmp_path / "synthetic.sqlite3")
    entitled = path.provision()
    owner = path.authenticate(entitled).authenticated_owner
    access = StudentIdentityAccess(reader, lambda caller, person, episode:
                                   (caller, person, episode) == (owner, "fixture-person", "fixture-episode"))
    assert Conversation(identity_access=access).resolve_student_identity(
        "fixture-person", "fixture-episode").status == "unauthorized"
    assert Conversation.authenticated(path, path.provision(), identity_access=access).resolve_student_identity(
        "fixture-person", "fixture-episode").status == "unauthorized"
    assert reader.reads == []
    result = Conversation.authenticated(path, entitled, identity_access=access).resolve_student_identity(
        "fixture-person", "fixture-episode")
    assert result.status == "resolved"
    assert [(f.field, f.value) for f in reader.reads[0].filters] == [
        ("person_id", "fixture-person"), ("degree_episode_id", "fixture-episode")]


def test_composite_course_key_grounds_in_one_read():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from tools.conversation_semantics import resolve_goal
    from tools.semantic_relationships import CATALOG

    class Reader:
        def execute(self, request):
            assert request.operation == "count"
            assert [(f.field, f.value) for f in request.filters] == [
                ("program_id", "P-1"), ("course_id", "CSE-112")]
            return SimpleNamespace(status="success", complete=True, trace_id="fixture", data={"total_documents": 1})

    goal = resolve_goal(dict(intent="analysis", operation="select", dataset=CATALOG,
                             source="national catalog", fields=["course_name"], filters=[
                                 dict(field="program_id", operator="eq", value="P-1", evidence="program P-1"),
                                 dict(field="course_id", operator="eq", value="CSE-112", evidence="course CSE-112"),
                             ]), "Show the name of course CSE-112 in program P-1 from the national catalog.",
                        datetime(2026, 12, 12, tzinfo=timezone.utc), Reader())
    assert goal.status == "ready"
    assert [entity.canonical for entity in goal.entities] == ["P-1", "CSE-112"]

def test_reference_does_not_require_spoken_internal_id():
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal

    proposal = dict(intent="count", operation="count", dataset="job_postings",
                    source="archived job ads")
    now = datetime(2026, 12, 12, tzinfo=timezone.utc)
    ready = resolve_goal(proposal, "Count archived job ads in the synthetic reference dataset.", now, None)
    assert (ready.status, ready.scope, ready.classification) == ("ready", "reference", "synthetic")
    absent = resolve_goal(proposal, "Count archived job ads in the reference dataset.", now, None)
    assert absent.issue == "incomplete_reference_scope"
    assert absent.read is None

@pytest.mark.parametrize(("operation", "extras"), [
    ("metric", {"metric": "documented_content_alignment"}),
    ("relationship", {"relationship": "course_witness"}),
])
def test_deferred_contract_can_validate_without_row_projection(operation, extras):
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.semantic_relationships import EVIDENCE

    goal = resolve_goal(dict(intent="analysis", operation=operation, dataset=EVIDENCE,
                             source="syllabus evidence", **extras), "Analyze the syllabus evidence.",
                        datetime(2026, 12, 12, tzinfo=timezone.utc), None)
    assert goal.status == "deferred"
    assert goal.read.operation == "count"
    assert goal.dataset == EVIDENCE

def test_malformed_nested_span_abstains():
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.semantic_relationships import CATALOG

    goal = resolve_goal(dict(intent="count", operation="count", dataset=CATALOG, source=123),
                        "How many catalog rows?", datetime(2026, 12, 12, tzinfo=timezone.utc), None)
    assert goal.issue == "invalid_semantic_fields"
    assert goal.read is None
