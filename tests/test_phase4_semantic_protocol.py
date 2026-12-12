import json
from datetime import datetime, timezone
import pytest
from tools.agent.llm_settings import LLMSettings
from tools.conversation_gateway import ModelGateway
from tools.conversation_semantics import interpret_period, resolve_goal
from tools.semantic_relationships import CATALOG

NOW = datetime(2026,12,12,tzinfo=timezone.utc)

class Local(ModelGateway):
    def __init__(self, result):
        super().__init__(LLMSettings("ollama","http://localhost/v1","fixture","",1))
        self.result=result
    def _send(self,url,payload):
        self.payload=payload
        return json.dumps(self.result).encode()

def envelope(content, reason="stop"):
    return {"model":"fixture","done_reason":reason,"message":{"content":content}}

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

def test_canonical_plan_derives_redundant_intent_and_metric_slots():
    goal={"intent":"analysis","operation":"metric","dataset":"job_postings_synthetic_iran_ce",
          "source":None,"goal_span":"Peak publication year of job postings","scope":"operational",
          "classification":None,"scope_span":None,"classification_span":None,"metric":"peak_year",
          "relationship":None,"fields":[],"output_fields":[],"keys":[],"sort":None,"order":None,
          "logic":None,"rank_by":None,"limit":None,"limit_span":None,"format":None,"filters":[],
          "date_field":None,"date_span":None}
    inbound={"dialogue_acts":[],"goals":[goal],"reply":None}
    model=Local(envelope(json.dumps(inbound)))
    result=model.classify("Peak publication year of job postings")
    assert result.intents==("analysis",)
    assert result.metrics==("peak_year",)
    assert result.goals[0]["metric"]=="peak_year"

def test_groq_uses_same_json_schema_contract():
    class Groq(ModelGateway):
        def _send(self,url,payload):
            self.payload=payload
            data={"dialogue_acts":["greeting"],"goals":[],"reply":"Hello"}
            return json.dumps({"model":self.settings.model,"choices":[{"finish_reason":"stop",
                                "message":{"content":json.dumps(data)}}]}).encode()
    model=Groq(LLMSettings("groq","https://api.groq.com/openai/v1","qwen/qwen3.8-27b","test",1))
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

@pytest.mark.parametrize("intent,operation",[("count","select"),("forecast","count"),("rank","select")])
def test_incompatible_intent_and_operation_cannot_become_ready(intent,operation):
    proposal={"intent":intent,"operation":operation,"dataset":CATALOG,
             "scope":"operational","goal_span":"Count courses"}
    goal=resolve_goal(proposal,"Count courses",NOW,None)
    assert not goal.planner_ready
    assert goal.issue=="incompatible_intent_operation"
