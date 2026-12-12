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
    inbound={"intents":["greeting"],"entities":[],"constraints":[],"periods":[],"metrics":[],"relationships":[],"reply":"Hello"}
    model=Local(envelope(json.dumps(inbound)))
    assert model.classify("hi").intent=="greeting"
    assert model.payload["format"]=="json"
    assert model.payload["options"]["num_predict"]>=2048
    prompt=model.payload["messages"][0]["content"]
    assert all(token in prompt for token in ("fields_by_role","Relationship catalog","Metric catalog","course_witness","peak_year"))

@pytest.mark.parametrize("result,stage",[(envelope("{","length"),"completion_length"),(envelope("{"),"json_payload"),(envelope("{}"),"top_level_keys")])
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
