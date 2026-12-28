from types import SimpleNamespace

import pytest

from tools.literal_academic_intent import literal_documented_ranking, literal_gap_ranking
from tools.computational_engine import service
from tools.agent.llm_settings import LLMSettings
from tools.agent.conversation_service import SerializedGateway
from tools.conversation import Conversation
from tools.conversation_gateway import ModelGateway


@pytest.mark.parametrize("question,metric", [
    ("پنج درس با بیشترین هم‌ترازی مستند با بازار کار ایران کدام‌اند؟", "documented_content_alignment_ranking"),
    ("پنج درس با بیشترین شاخص هم‌ترازی مستند با مهارت‌های بازار کدام‌اند؟", "documented_content_alignment_ranking"),
    ("شکاف مستند میان فراوانی بازار و پوشش درسی مهارت‌ها چقدر است؟", "documented_market_curriculum_gap_ranking"),
    ("کدام مهارت‌ها در دادهٔ بازار فراوان‌اند و در شواهد درسی پوشش مستند کمتری دارند؟", "documented_market_curriculum_gap_ranking"),
])
def test_documented_ranking_compiles_without_unbounded_model_proposal(question, metric):
    gateway = SerializedGateway(ModelGateway(LLMSettings("ollama", "http://localhost/v1", "fixture", "", 1),
                                            include_dynamic_catalog=False))
    turn = Conversation(gateway, access=None).respond(question)
    assert turn.status == "deferred", (turn.status, turn.response)
    assert turn.semantic.resolved_goals[0].metrics == ((metric, "1.0.0"),)
    assert literal_documented_ranking(question) or literal_gap_ranking(question)


def test_gap_ranking_uses_distinct_denominators_and_rejects_partial(monkeypatch):
    market_read = SimpleNamespace(data={"buckets": [{"key": ("python",), "documents": 60},
                                                    {"key": ("sql",), "documents": 40}]},
                                  source="market", trace_id="market-trace")
    course_read = SimpleNamespace(data={"rows": [{"documented_skills": ["python"]},
                                                 {"documented_skills": []}]}, trace_id="course-trace")
    monkeypatch.setattr(service, "read_skill_frequency_ranking", lambda *a, **kw: {
        "status": "computed", "result": [{"skill_id": "python"}], "evidence": market_read})
    monkeypatch.setattr(service, "read_documented_course_coverage", lambda *a, **kw: {
        "status": "computed", "denominator": 2, "relationship": course_read, "sources": ["catalog", "evidence"]})
    result = service.read_documented_market_curriculum_gap_ranking(None, None)
    assert result["result"]["skills"] == [{"skill_id": "python", "market_share_percent": 60.0,
        "course_coverage_percent": 50.0, "gap_percentage_points": 10.0},
        {"skill_id": "sql", "market_share_percent": 40.0, "course_coverage_percent": 0.0,
         "gap_percentage_points": 40.0}][::-1]
    monkeypatch.setattr(service, "read_documented_course_coverage", lambda *a, **kw: {"status": "unavailable"})
    assert service.read_documented_market_curriculum_gap_ranking(None, None)["result"] is None
