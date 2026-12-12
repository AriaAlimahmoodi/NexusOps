import json

from scripts.phase4_an_hybrid import evaluate, load_fixture, GROUP_COUNTS, score
from tests.test_phase4_model_failover import Stub
from tools.agent.model_failover import HybridModelGateway
from tools.conversation_gateway import Classification, ModelRateLimitError
from tests.test_semantic_execution import data_client, read, CATALOG


def test_full_remaining_suite_is_frozen_and_not_counted_as_passed():
    cases = load_fixture()
    assert len(cases) == sum(GROUP_COUNTS.values()) == 175
    assert len({c["id"] for c in cases}) == 175
    assert len([c for c in cases if c.get("review_rubric")]) == 25
    assert all(c["steps"] for c in cases)
    empty = score(cases, [])
    assert empty["intent_accuracy"] is None and empty["semantic_request_match"] is None
    assert all(v["completed"] == 0 and v["passed"] == 0 for v in empty["groups"].values())


def test_acceptance_resume_keeps_pass_and_needs_manual_quality_review(tmp_path):
    generic = Classification("general","fixture",1,1,1,("general",),reply="A useful answer.")
    primary, fallback = Stub("groq",[ModelRateLimitError(100), generic]), Stub("ollama")
    gateway = HybridModelGateway(primary, fallback)
    cases = [
        {"id":"C00","group":"C","steps":[{"text":"hello","intents":["greeting"]}]},
        {"id":"L00","group":"L","steps":[{"text":"Explain a syllabus","intents":["general"],"status":"general"}],
         "review_rubric":"Must explain the concept."},
    ]
    path = tmp_path/"checkpoint.json"
    rows = evaluate(cases,None,gateway,path)
    assert rows[0]["passed"] and rows[0]["turns"][0]["proposal"]["provider"] == "ollama"
    assert rows[1]["automatic_checks_passed"] and not rows[1]["passed"]
    assert rows[1]["review_rubric"]
    result = path.read_bytes()
    evaluate(cases,None,gateway,path)
    assert path.read_bytes() == result
    assert len(primary.calls) == 2 and len(fallback.calls) == 1


def test_multiturn_recall_is_not_another_inference(tmp_path):
    proposal = dict(intent="count",operation="count",dataset=CATALOG,scope="operational",
                    goal_span="Count all courses",source="courses")
    primary = Stub("groq",[Classification("count","fixture",1,1,1,("count",),goals=(proposal,))])
    gateway = HybridModelGateway(primary, Stub("ollama"))
    backend=data_client()
    cases=[{"id":"F00","group":"F","steps":[{"text":"Count all courses","status":"verified"},
            {"text":"repeat my last result","status":"verified","recall":True}]}]
    rows=evaluate(cases,read(backend),gateway,tmp_path/"checkpoint.json")
    assert rows[0]["passed"] and len(primary.calls)==len(backend.calls)==1


def test_infrastructure_failure_remains_pending(tmp_path):
    primary, fallback = Stub("groq",[ModelRateLimitError(100)]), Stub("ollama",[ModelRateLimitError(1)])
    gateway=HybridModelGateway(primary,fallback)
    path=tmp_path/"checkpoint.json"
    cases=[{"id":"C00","group":"C","steps":[{"text":"hello","intents":["greeting"]}]}]
    rows=evaluate(cases,None,gateway,path)
    assert rows[0]["state"]=="in_progress" and not rows[0]["passed"]
    assert rows[0]["blocker"]["kind"]=="infrastructure_failure"
    rows=evaluate(cases,None,gateway,path)
    assert rows[0]["state"]=="completed" and rows[0]["passed"]
