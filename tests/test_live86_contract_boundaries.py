import json

import pytest

from tools.agent.llm_settings import LLMSettings
from tools.conversation import Conversation
from tools.conversation_gateway import ModelGateway
from tools.literal_academic_intent import literal_course_goal, literal_coverage_goal
from tools.literal_market_intent import is_all_skill_ranking, literal_market_goal


class OfflineGateway(ModelGateway):
    def _send(self, *_args):
        raise AssertionError("Literal contract must not call a model")


def gateway():
    return OfflineGateway(LLMSettings("ollama", "http://localhost/v1", "fixture", "", 1),
                          include_dynamic_catalog=False)


@pytest.mark.parametrize("question,fragment", [
    ("سهم تقاضای Java در دو ماه مشخص چه تفاوتی دارد؟", "دو ماه"),
    ("رشد تقاضای یک مهارت بین دو ماه مشخص چقدر بوده است؟", "نام مهارت"),
    ("میانگین امتیاز ماهانهٔ تقاضای Python چقدر است؟", "بازه"),
    ("عبارت مشخصی را در منابع برنامهٔ درسی جست‌وجو کن.", "عبارت دقیق"),
    ("اگر برای عبارت مشخص‌شده شاهدی پیدا نشد، اعلام کن.", "عبارت دقیق"),
])
def test_missing_slots_do_not_read_or_call_model(question, fragment):
    turn = Conversation(gateway()).respond(question)
    assert turn.status == "needs_clarification"
    assert fragment in turn.response
    assert turn.handoff is None


def test_full_ranking_uses_bounded_validated_contract():
    question = "مهارت‌ها را بر اساس تعداد آگهی‌های ذکرکنندهٔ آن‌ها رتبه‌بندی کن."
    assert is_all_skill_ranking(question)
    assert literal_market_goal(question)["limit"] == 500
    turn = Conversation(gateway()).respond(question)
    assert turn.status == "ready", (turn.status, turn.response)
    assert turn.handoff is not None
    assert turn.handoff.keys == ("skills",)


def test_explicit_synthetic_total_uses_registered_count_without_model():
    turn = Conversation(gateway()).respond("تعداد کل آگهی‌های مصنوعی بازار کار ایران چند است؟")
    assert turn.status == "ready"
    assert turn.handoff is not None and turn.handoff.operation == "count"


@pytest.mark.parametrize("question,operation,field", [
    ("درس CSE-112 چند واحد دارد؟", "select", "credits"),
    ("نام کامل درس CSE-113 چیست؟", "select", "course_name_fa"),
    ("منبع ادعای مربوط به تعداد واحدهای CSE-112 چیست؟", "select", "source_document"),
    ("شواهد FPGA در درس CSE-113 چه چیزی را نشان می‌دهند؟", "retrieve", None),
    ("چه شواهدی دربارهٔ FPGA در درس CSE-113 وجود دارد؟", "retrieve", None),
])
def test_course_literal_keeps_identifier_and_requested_field(question, operation, field):
    goal = literal_course_goal(question)
    assert goal is not None and goal["operation"] == operation
    assert goal["filters"][0]["field"] == "course_id"
    if field:
        assert field in goal["fields"]
    else:
        assert goal["query"] == "FPGA"
    proposal = json.dumps({"dialogue_acts": [], "goals": [goal], "reply": None}, ensure_ascii=False)
    classified = gateway().classify_proposal(question, proposal)
    assert classified.goals, classified


def test_course_parser_does_not_drop_additional_constraints():
    assert literal_course_goal("درس CSE-112 چند واحد دارد و در کدام سال؟") is None


@pytest.mark.parametrize("question,metric", [
    ("در کدام سال بیشترین تعداد آگهی ثبت شده است؟", "peak_year"),
    ("تعداد آگهی‌ها به تفکیک سال انتشار چقدر است؟", "publication_years"),
    ("کدام دو مهارت بیشتر از سایر جفت‌ها در یک آگهی با هم دیده می‌شوند؟", "top_pair"),
])
def test_unqualified_registered_market_metrics(question, metric):
    goal = literal_market_goal(question)
    assert goal is not None and goal["metric"] == metric
    turn = Conversation(gateway()).respond(question)
    assert turn.status == "deferred", (turn.status, turn.response)


@pytest.mark.parametrize("question,skill", [
    ("برای مهارت Python چند درس دارای شاهد مستند وجود دارد؟", "Python"),
    ("پوشش مستند مهارت Linux در برنامهٔ درسی چقدر است؟", "Linux"),
])
def test_coverage_keeps_requested_skill(question, skill):
    goal = literal_coverage_goal(question)
    assert goal is not None
    assert goal["metric"] == "documented_course_coverage"
    assert goal["filters"][0]["value"] == skill


def test_program_uncertainty_question_uses_registered_source():
    goal = literal_course_goal("آیا در منابع ثبت‌شده دربارهٔ احتساب سمینار در مجموع واحدها ابهام وجود دارد؟")
    assert goal and goal["dataset"] == "national_curriculum_program_rules"


def test_course_identifier_retrieval_is_structured():
    goal = literal_course_goal("Retrieve evidence for course CSE-112 and cite the source.")
    assert goal and goal["filters"][0]["value"] == "CSE-112"
    proposal = json.dumps({"dialogue_acts": [], "goals": [goal], "reply": None})
    assert gateway().classify_proposal("Retrieve evidence for course CSE-112 and cite the source.", proposal).goals


def test_metric_transport_omits_intermediate_rows():
    from tools.agent.v1_controller_mcp import _compact_metric_evidence
    result = _compact_metric_evidence({"relationship": {"operation": "relationship", "trace_id": "trace",
        "data": {"rows": [{"large": "value"}], "total_documents": 1, "next": None}}})
    assert result["relationship"]["data"] == {"total_documents": 1, "next": None}


@pytest.mark.parametrize("question,expected", [
    ("تفاوت پوشش مستند مهارت با تسلط واقعی دانشجو چیست؟", "تسلط"),
    ("آیا داده‌های موجود ثابت می‌کنند آموزش یک درس باعث اشتغال بیشتر می‌شود؟", "علّی"),
    ("محدودیت‌های مقایسهٔ بازار مصنوعی با برنامهٔ درسی واقعی چیست؟", "مصنوعی"),
])
def test_conceptual_explanation_does_not_invent_a_read(question, expected):
    from tools.agent.conversation_session import _conceptual_explanation
    answer = _conceptual_explanation(question, "fa")
    assert answer and expected in answer
