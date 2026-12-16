import json
from datetime import datetime, timezone
import pytest
from tools.agent.llm_settings import LLMSettings
from tools.conversation_gateway import ModelGateway
from tools.conversation_semantics import interpret_period, resolve_goal
from tools.semantic_relationships import CATALOG
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET

NOW = datetime(2026,12,12,tzinfo=timezone.utc)

class Local(ModelGateway):
    def __init__(self, result):
        super().__init__(LLMSettings("ollama","http://localhost/v1","fixture","",1),
                         include_dynamic_catalog=False)
        self.result=result
    def _send(self,url,payload):
        self.payload=payload
        return json.dumps(self.result).encode()

def envelope(content, reason="stop"):
    return {"model":"fixture","done_reason":reason,"message":{"content":content}}

@pytest.mark.parametrize("operation", ["group", "rank"])
def test_grouped_proposals_preserve_temporal_slots(operation):
    text = "Group job postings by job field in 2021."
    goal = {"operation": operation, "dataset": MARKET, "scope": "operational",
            "goal_span": text, "keys": ["job_field"],
            "date_field": "published_at", "date_span": "2021"}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [goal], "reply": None})))
    assert model.classify(text).goals[0]["date_span"] == "2021"


def test_date_field_without_period_cannot_become_unfiltered_count():
    text = "Count job postings published in 2021."
    goal = resolve_goal({"operation": "count", "intent": "count", "dataset": MARKET,
                         "scope": "operational", "goal_span": text,
                         "date_field": "published_at"}, text, NOW, None)
    assert not goal.planner_ready
    assert goal.issue == "date_unresolved"


def test_n8n_proposal_recovers_one_explicit_publication_period_before_handoff():
    from tools.conversation import Conversation

    text = "How many synthetic job postings were published in 2024?"
    raw_goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
                "goal_span": text}
    model = ModelGateway(LLMSettings("groq", "https://provider.invalid/openai/v1",
                                     "qwen/qwen3.8-27b", "test-only", 1),
                         include_dynamic_catalog=False)
    turn = Conversation(model, clock=lambda: NOW).respond_with_proposal(
        text, json.dumps({"dialogue_acts": [], "goals": [raw_goal], "reply": None})
    )

    assert turn.status == "ready"
    assert turn.model_call.proposal["goals"] == [{
        **raw_goal, "date_field": "published_at", "date_span": "2024",
    }]
    assert model.last_structured_proposal == [raw_goal]
    assert model.last_constraint_recovery == {"field": "published_at", "span": "2024"}
    assert {(item.field, item.operator.value, item.value) for item in turn.handoff.filters} == {
        ("published_at", "gte", "2024-01-01"), ("published_at", "lt", "2025-01-01"),
    }


@pytest.mark.parametrize("operator,value,ready", [
    ("eq", "2024-01-01 to 2024-12-31", True),
    ("eq", "2024-01-01 to 2024-11-30", False),
    ("neq", "2024-01-01 to 2024-12-31", False),
])
def test_n8n_publication_window_equality_requires_exact_literal_boundaries(operator, value, ready):
    from tools.conversation import Conversation

    text = "How many synthetic job postings were published in 2024?"
    proposal = {"dialogue_acts": ["clarification"], "reply": None, "goals": [{
        "operation": "count", "dataset": MARKET, "scope": "operational",
        "goal_span": "published in 2024", "filters": [{
            "field": "published_at", "operator": operator, "value": value, "evidence": "2024",
        }],
    }]}
    gateway = ModelGateway(LLMSettings("groq", "https://provider.invalid/openai/v1",
                                      "qwen/qwen3.8-27b", "test-only", 1),
                           include_dynamic_catalog=False)
    turn = Conversation(gateway, clock=lambda: NOW).respond_with_proposal(text, json.dumps(proposal))
    if ready:
        assert turn.status == "ready"
        assert {(item.field, item.operator.value, item.value) for item in turn.handoff.filters} == {
            ("published_at", "gte", "2024-01-01"), ("published_at", "lt", "2025-01-01"),
        }
    else:
        assert turn.handoff is None


def test_period_recovery_does_not_guess_ambiguous_date_field_or_goal():
    from tools.conversation_constraint_evidence import recover_unambiguous_period

    text = "Count synthetic job postings in 2024."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational", "goal_span": text}
    proposals, recovery = recover_unambiguous_period(text, [goal])
    assert proposals == [goal]
    assert recovery is None

    publication = "Count postings published in 2024, and courses published in 2023."
    goals = [goal | {"goal_span": "Count postings published in 2024"},
             goal | {"goal_span": "courses published in 2023"}]
    proposals, recovery = recover_unambiguous_period(publication, goals)
    assert proposals == goals
    assert recovery is None

    dynamic = goal | {"dataset": "tenant_dynamic_source"}
    proposals, recovery = recover_unambiguous_period(
        "Count tenant records published in 2024.", [dynamic | {
            "goal_span": "Count tenant records published in 2024",
        }]
    )
    assert proposals == [dynamic | {"goal_span": "Count tenant records published in 2024"}]
    assert recovery is None


def test_period_recovery_never_overwrites_a_model_selected_field():
    from tools.conversation_constraint_evidence import recover_unambiguous_period

    text = "Count job postings published in 2024."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "date_field": "observed_at", "date_span": "2024"}
    proposals, recovery = recover_unambiguous_period(text, [goal])
    assert proposals == [goal]
    assert recovery is None


def test_common_catalog_json_protocol_and_multigoal_budget():
    inbound={"dialogue_acts":["greeting"],"goals":[],"reply":"Hello"}
    model=Local(envelope(json.dumps(inbound)))
    assert model.classify("hi").intent=="greeting"
    assert model.payload["format"]["type"]=="object"
    assert {"dialogue_acts","goals","reply"} <= set(model.payload["format"]["required"])
    assert model.payload["format"]["additionalProperties"] is False
    assert model.payload["options"]["num_predict"]>=2048
    prompt=model.payload["messages"][0]["content"]
    assert all(token in prompt for token in ("fields_by_role","Relationship catalog","Metric catalog","course_witness","peak_year"))
    goal_schema=model.payload["format"]["properties"]["goals"]["items"]
    properties=goal_schema["properties"]
    assert "intent" not in properties
    assert set(properties["operation"]["enum"])=={"count","select","group","rank","metric","relationship","compare","forecast","retrieve"}
    assert {"fields","keys","metric","relationship"} <= set(properties)
    assert "person_id" not in properties["fields"]["items"]["enum"]
    assert goal_schema["dependentRequired"] == {
        "limit_span": ["limit"], "date_field": ["date_span"], "date_span": ["date_field"],
    }


def test_semantic_request_uses_resolved_period_without_interpreting_it_twice(monkeypatch):
    import tools.conversation_semantics as semantics
    from tools.conversation import Conversation
    from tools.conversation_gateway import Classification

    text = "Count job postings published in 2021."
    proposal = {"intent": "count", "operation": "count", "dataset": MARKET,
                "scope": "operational", "goal_span": text,
                "date_field": "published_at", "date_span": "2021"}

    class Gateway:
        def classify(self, _text):
            return Classification("count", "fixture", 0, 0, 0, ("count",), (), ("2021",),
                                  ("2021",), (), (), (proposal,), None)

    original = semantics.interpret_period
    calls = []

    def counted(span, now):
        calls.append(span)
        return original(span, now)

    monkeypatch.setattr(semantics, "interpret_period", counted)
    turn = Conversation(Gateway()).respond(text)
    assert turn.status == "ready"
    assert turn.semantic.periods == turn.semantic.resolved_goals[0].periods
    assert calls == ["2021"]

def test_canonical_plan_derives_redundant_intent_and_metric_slots():
    goal={"operation":"metric","dataset":"job_postings_synthetic_iran_ce",
          "goal_span":"Peak publication year of job postings","scope":"operational","metric":"peak_year"}
    inbound={"dialogue_acts":[],"goals":[goal],"reply":None}
    model=Local(envelope(json.dumps(inbound)))
    result=model.classify("Peak publication year of job postings")
    assert result.intents==("analysis",)
    assert result.metrics==("peak_year",)
    assert result.goals[0]["metric"]=="peak_year"
    assert result.goals[0]["intent"]=="analysis"


def test_operation_derives_legacy_intent_and_rejects_redundant_model_intent():
    text="Group national catalog by specialization"
    clean={"operation":"group","dataset":CATALOG,"scope":"operational",
           "goal_span":text,"keys":["specialization"]}
    model=Local(envelope(json.dumps({"dialogue_acts":[],"goals":[clean],"reply":None})))
    result=model.classify(text)
    assert result.intents==("analysis",)
    assert result.goals[0]["intent"]=="analysis"

    contradictory=clean|{"intent":"count","fields":["specialization"]}
    rejected=Local(envelope(json.dumps({"dialogue_acts":[],"goals":[contradictory],"reply":None})))
    with pytest.raises(ValueError):
        rejected.classify(text)
    assert rejected.last_semantic_error=="goal_shape"
    assert rejected.last_structured_proposal==[contradictory]
    assert rejected.last_semantic_diagnostics=={"stage":"goal_shape","code":"operation_incompatible_fields",
                                                "goal_index":0,"fields":["fields","intent"]}


@pytest.mark.parametrize("slot,value,accepted", [
    ("fields", None, True),
    ("fields", ["job_field"], False),
    ("unknown_slot", None, False),
])
def test_provider_null_unused_slots_do_not_override_operation_contract(slot, value, accepted):
    question = "Count synthetic job postings."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": question, slot: value}
    gateway = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [goal], "reply": None})))
    if accepted:
        assert slot not in gateway.classify(question).proposal["goals"][0]
        assert gateway.last_structured_proposal == [goal]
    else:
        with pytest.raises(ValueError):
            gateway.classify(question)
        assert gateway.last_semantic_diagnostics["code"] == "operation_incompatible_fields"

def test_groq_uses_same_json_schema_contract():
    class Groq(ModelGateway):
        def __init__(self):
            super().__init__(LLMSettings("groq", "https://api.groq.com/openai/v1",
                                         "qwen/qwen3.8-27b", "test", 1),
                             include_dynamic_catalog=False)

        def _send(self,url,payload):
            self.payload=payload
            data={"dialogue_acts":["greeting"],"goals":[],"reply":"Hello"}
            return json.dumps({"model":self.settings.model,"choices":[{"finish_reason":"stop",
                                "message":{"content":json.dumps(data)}}]}).encode()
    model=Groq()
    assert model.classify("hello").intent=="greeting"
    response=model.payload["response_format"]
    assert response["type"]=="json_schema"
    assert response["json_schema"]["strict"] is False
    assert response["json_schema"]["schema"]["required"]==["dialogue_acts","goals","reply"]

@pytest.mark.parametrize("result,stage",[(envelope("{","length"),"completion_length"),(envelope("{"),"json_payload"),(envelope("{}"),"dialogue_acts")])
def test_non_sensitive_validation_stage(result,stage):
    model=Local(result)
    with pytest.raises(ValueError):
        model.classify("unrelated question")
    assert model.last_semantic_error==stage

@pytest.mark.parametrize("text,expected",[("2018 and 2019 combined",("2018-01-01","2020-01-01")),("۱۴۰۰ و ۱۴۰۱",("2021-03-21","2023-03-21"))])
def test_contiguous_year_union(text,expected):
    period=interpret_period(text,NOW)
    assert (str(period.start),str(period.end_exclusive))==expected

def test_disjoint_years_not_silently_expanded():
    assert interpret_period("2018 and 2022 combined",NOW) is None

def test_projection_conflict_and_protected_field_never_discarded():
    question="Show course names from the national catalog"
    base=dict(intent="analysis",operation="select",dataset=CATALOG,scope="operational",goal_span=question)
    assert resolve_goal(base|{"fields":["course_name"],"output_fields":[]},question,NOW,None).planner_ready
    assert not resolve_goal(base|{"fields":["course_name"],"output_fields":["course_id"]},question,NOW,None).planner_ready
    assert resolve_goal(base|{"fields":["person_id"],"output_fields":["course_name"]},question,NOW,None).status=="unauthorized"


def test_temporal_evidence_cannot_be_accepted_as_an_equality_filter():
    text="Count job postings published in year 1402."
    proposal={"intent":"count","operation":"count","dataset":MARKET,"scope":"operational",
              "goal_span":text,"filters":[{"field":"activation_month","operator":"eq",
              "value":"1402","evidence":"year 1402"}]}
    result=resolve_goal(proposal,text,NOW,None,require_goal_span=True)
    assert not result.planner_ready
    assert result.issue=="misplaced_temporal_filter"


@pytest.mark.parametrize("text,proposal",[
    ("Show course names from the national catalog, at most 5 items.", {"limit":5}),
    ("Show course names from the national catalog, at most 5 items.", {"limit":5,"limit_span":"at most 5 items"}),
    ("نام دوره‌های catalog ملی را حداکثر ۵ مورد نشان بده.", {"limit":5}),
])
def test_limit_is_verified_against_one_literal_number_without_requiring_duplicate_extraction(text,proposal):
    base={"intent":"analysis","operation":"select","dataset":CATALOG,"scope":"operational",
          "goal_span":text,"fields":["course_name"]}
    result=resolve_goal(base|proposal,text,NOW,None,require_goal_span=True)
    assert result.planner_ready
    assert result.read.limit==5


def test_ambiguous_or_mismatched_limit_evidence_is_rejected():
    text="Show at most 5 course names and compare it to 5 other courses."
    proposal={"intent":"analysis","operation":"select","dataset":CATALOG,"scope":"operational",
              "goal_span":text,"fields":["course_name"],"limit":5}
    assert resolve_goal(proposal,text,NOW,None,require_goal_span=True).issue=="unverified_limit"
    proposal["limit_span"]="3 other courses"
    assert resolve_goal(proposal,text,NOW,None,require_goal_span=True).issue=="unverified_limit"


def test_unstated_limit_is_still_rejected():
    text="Show course names from the national catalog."
    proposal={"intent":"analysis","operation":"select","dataset":CATALOG,"scope":"operational",
              "goal_span":text,"fields":["course_name"],"limit":1000}
    result=resolve_goal(proposal,text,NOW,None,require_goal_span=True)
    assert not result.planner_ready
    assert result.issue=="unverified_limit"

@pytest.mark.parametrize("intent,operation",[("count","select"),("forecast","count"),("rank","select")])
def test_incompatible_intent_and_operation_cannot_become_ready(intent,operation):
    proposal={"intent":intent,"operation":operation,"dataset":CATALOG,
             "scope":"operational","goal_span":"Count courses"}
    goal=resolve_goal(proposal,"Count courses",NOW,None)
    assert not goal.planner_ready
    assert goal.issue=="incompatible_intent_operation"

@pytest.mark.parametrize("acts,reply,expected", [
    (["general"], None, ("count",)),
    (["general","thanks"], None, ("count","thanks")),
    (["general"], "Here is a separate explanation.", ("count","general")),
    (["clarification"], None, ("count","clarification")),
])
def test_redundant_general_act_without_dialogue_content(acts, reply, expected):
    question = "Count all national program rules."
    goal = {"operation":"count","dataset":"national_curriculum_program_rules",
            "scope":"operational","goal_span":question}
    gateway = Local(envelope(json.dumps({"dialogue_acts":acts,"goals":[goal],"reply":reply})))
    result = gateway.classify(question)
    assert result.intents == expected
    assert result.goals == (goal | {"intent":"count"},)
