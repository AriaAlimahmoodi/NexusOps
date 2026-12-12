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
            return Classification("count", "fixture", 0, None, None, ("count",), ("Python",))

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
