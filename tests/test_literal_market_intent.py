import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from tools.agent.llm_settings import LLMSettings
from tools.conversation_gateway import ModelGateway
from tools.conversation_semantics import resolve_goal
from tools.literal_market_intent import literal_market_goal


@pytest.mark.parametrize("question,operation,field,year,metric", [
    ("چند آگهی دارای مهارت SQL هستند؟", "count", "skills", None, None),
    ("در سال ۲۰۲۴ چند آگهی دارای مهارت Python بوده است؟", "count", "skills", "۲۰۲۴", None),
    ("پنج مهارت با بیشترین تقاضا کدام‌اند؟", "rank", "skills", None, None),
    ("ده حوزهٔ شغلی برتر را بر اساس تعداد آگهی نشان بده.", "rank", "job_field", None, None),
    ("Rank the top ten skills by posting count.", "rank", "skills", None, None),
    ("سهم آگهی‌های دارای Python از کل آگهی‌های مصنوعی چقدر است؟", "metric", "skills", None, "demand_share"),
    ("سهم SQL از کل آگهی‌ها چقدر است؟", "metric", "skills", None, "demand_share"),
    ("سهم Python از آگهی‌هایی که مهارت ثبت‌شده دارند چقدر است؟", "metric", "skills", None, "recorded_share"),
    ("ده مهارت دارای بیشترین فراوانی را همراه نمودار نشان بده.", "rank", "skills", None, None),
])
def test_literal_market_contract_is_validated_even_if_model_selects_wrong_operation(
        question, operation, field, year, metric):
    class Gateway(ModelGateway):
        def _send(self, _url, _payload):
            wrong = {"operation": "count", "dataset": "job_postings_synthetic_iran_ce",
                     "scope": "operational", "goal_span": question}
            return json.dumps({"model": "fixture", "done_reason": "stop", "message": {
                "content": json.dumps({"dialogue_acts": [], "goals": [wrong], "reply": None})}}).encode()

    gateway = Gateway(LLMSettings("ollama", "http://localhost/v1", "fixture", "", 1),
                      include_dynamic_catalog=False)
    goal = gateway.classify(question).goals[0]
    assert goal["operation"] == operation
    assert goal.get("date_span") == year
    assert goal.get("metric") == metric
    assert (goal.get("keys") or [goal["filters"][0]["field"]]) == [field]

    class Access:
        def execute(self, _request):
            return SimpleNamespace(status="success", complete=True, data={"counts": {"0": 1}}, trace_id="fixture")

    resolved = resolve_goal(goal, question, datetime(2026, 12, 28, tzinfo=timezone.utc), Access())
    assert resolved.planner_ready, resolved.issue
    from tools.conversation import Conversation
    turn = Conversation(gateway, Access()).respond(question)
    assert turn.status in {"ready", "deferred"}, (turn.status, turn.response)


@pytest.mark.parametrize("question", [
    "چند آگهی بدون مهارت SQL هستند؟",
    "چند آگهی واقعی دارای مهارت SQL هستند؟",
    "چند آگهی دارای مهارت SQL هستند و محدودیت آن چیست؟",
    "سهم Python از آگهی‌های دارای مهارت ثبت‌شده چقدر است؟",
    "از همان آگهی‌ها در سال ۲۰۲۳ چند مورد وجود دارد؟",
])
def test_literal_recovery_does_not_guess_unsupported_constraints(question):
    assert literal_market_goal(question) is None


@pytest.mark.parametrize("question", [
    "درس مشخص‌شده متعلق به کدام برنامهٔ تحصیلی است؟",
    "منبع و صفحهٔ مستند یک مهارت در سرفصل کدام است؟",
    "چند نفر در گروه مشخص فارغ‌التحصیل شده‌اند؟",
])
def test_unbound_placeholder_asks_before_any_read_or_model(question):
    from tools.conversation import Conversation

    class NoGateway:
        def classify(self, _text):
            raise AssertionError("Unbound placeholders must not reach the model.")

    turn = Conversation(NoGateway()).respond(question)
    assert turn.status == "needs_clarification"
    assert turn.handoff is None


@pytest.mark.parametrize("question", [
    "در سال ۲۰۲۲ چند آگهی دارای Java منتشر شده است؟",
    "چند آگهی دارای مهارت SQL هستند؟",
    "سهم SQL از کل آگهی‌ها چقدر است؟",
])
def test_complete_literal_uses_canonical_validation_without_provider(question):
    from tools.conversation import Conversation

    class Gateway(ModelGateway):
        def _send(self, *_args):
            raise AssertionError("A complete literal need not contact the provider.")

    class Access:
        def execute(self, _request):
            return SimpleNamespace(status="success", complete=True, data={"counts": {"0": 1}}, trace_id="fixture")

    gateway = Gateway(LLMSettings("ollama", "http://localhost/v1", "fixture", "", 1),
                      include_dynamic_catalog=False)
    turn = Conversation(gateway, Access()).respond(question)
    assert turn.status in {"ready", "deferred"}, (turn.status, turn.response)
    assert turn.model_call.provider == "validated_literal_contract"


def test_persian_population_followup_preserves_prior_count_context():
    from tools.conversation_constraint_evidence import recover_explicit_followup_proposal

    prior = SimpleNamespace(read=SimpleNamespace(
        scope="operational", operation="count", dataset="job_postings_synthetic_iran_ce"))
    proposal = recover_explicit_followup_proposal(
        "از همان آگهی‌ها در سال ۲۰۲۳ چند مورد وجود دارد؟", prior)
    assert proposal is not None
    assert proposal["continuation"] == "refine"
    assert proposal["date_field"] == "published_at"
    assert proposal["date_span"] == "۲۰۲۳"


def test_proposal_validation_does_not_wait_for_an_unrelated_model_call():
    from tools.agent.conversation_service import SerializedGateway

    gateway = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "fixture", "", 1),
                           include_dynamic_catalog=False)
    serialized = SerializedGateway(gateway)
    question = "چند آگهی دارای مهارت SQL هستند؟"
    proposal = json.dumps({"dialogue_acts": [], "goals": [literal_market_goal(question)],
                           "reply": None}, ensure_ascii=False)
    with serialized.lock:
        result = serialized.classify_proposal(question, proposal)
    assert result.goals[0]["filters"][0]["value"] == "SQL"


def test_explicit_skill_comparison_preserves_both_count_goals():
    from tools.literal_market_intent import literal_skill_comparison
    from tools.agent.conversation_service import SerializedGateway
    from tools.conversation import Conversation

    gateway = SerializedGateway(ModelGateway(LLMSettings("ollama", "http://localhost/v1", "fixture", "", 1),
                                            include_dynamic_catalog=False))
    question = "تفاوت فراوانی Python و SQL را در دادهٔ مصنوعی توضیح بده."
    # The wording includes the object marker before the population qualifier.
    goals = literal_skill_comparison(question)
    assert goals is not None
    class Access:
        def execute(self, _request):
            return SimpleNamespace(status="success", complete=True, data={"counts": {"0": 1}}, trace_id="fixture")

    turn = Conversation(gateway, access=Access()).respond(question)
    assert turn.status == "ready"
    assert [g.read.filters[0].value for g in turn.semantic.resolved_goals] == ["python", "sql"]


def test_explicit_posting_count_and_course_coverage_remain_separate():
    from tools.literal_market_intent import literal_market_course_coverage
    from tools.agent.conversation_service import SerializedGateway
    from tools.conversation import Conversation

    question = "چند آگهی مصنوعی Python را ذکر کرده‌اند و چند درس برای آن شاهد مستند دارند؟"
    assert len(literal_market_course_coverage(question)) == 2
    class Access:
        def execute(self, _request):
            return SimpleNamespace(status="success", complete=True, data={"counts": {"0": 1}}, trace_id="fixture")

    gateway = SerializedGateway(ModelGateway(LLMSettings("ollama", "http://localhost/v1", "fixture", "", 1),
                                            include_dynamic_catalog=False))
    turn = Conversation(gateway, access=Access()).respond(question)
    assert turn.status == "deferred", (turn.status, turn.response, turn.semantic.resolved_goals)
    assert [g.operation for g in turn.semantic.resolved_goals] == ["count", "metric"]
