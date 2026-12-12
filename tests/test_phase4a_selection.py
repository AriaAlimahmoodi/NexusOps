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
