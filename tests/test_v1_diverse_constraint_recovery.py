from types import SimpleNamespace

import pytest

from tools.conversation_constraint_evidence import (
    _recover_bare_posting_skill_filter,
    _recover_explicit_category_rank,
    explicit_posting_skill_rank_proposal,
    recover_explicit_followup_proposal,
)
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID


@pytest.mark.parametrize("skill", ["Git", "Java", "SQL"])
def test_explicit_skill_label_restores_filter(skill):
    question = f"در آگهی‌های مصنوعی بازار کار چند آگهی مهارت {skill} را ذکر کرده‌اند؟"
    goal = {"operation": "count", "dataset": IRAN_CE_POSTINGS_ID}
    filters = []
    assert _recover_bare_posting_skill_filter(question, goal, filters)
    assert filters == [{"field": "skills", "operator": "eq", "value": skill, "evidence": skill}]


@pytest.mark.parametrize("question", [
    "از همان‌ها در سال ۲۰۲۳ چند آگهی منتشر شده است؟",
    "And how many of those were published in 2022?",
])
def test_explicit_population_year_followup_is_a_refinement(question):
    prior = SimpleNamespace(read=SimpleNamespace(dataset=IRAN_CE_POSTINGS_ID,
                                                scope="operational", operation="count"))
    proposal = recover_explicit_followup_proposal(question, prior)
    assert proposal and proposal["continuation"] == "refine"
    assert proposal.get("date_field") == "published_at"
    assert proposal.get("date_span")


def test_word_number_frequency_rank():
    question = "ده مهارت پرتکرار در آگهی‌های مصنوعی را بر اساس تعداد آگهی رتبه‌بندی کن."
    goal = {"operation": "count", "dataset": IRAN_CE_POSTINGS_ID}
    assert _recover_explicit_category_rank(question, goal)
    assert (goal["operation"], goal["keys"], goal["limit"], goal["limit_span"]) == (
        "rank", ["skills"], 10, "ده")


def test_ambiguous_count_is_not_bound_to_a_dataset():
    from tools.conversation import _UNBOUND_COUNT_ANAPHOR
    assert _UNBOUND_COUNT_ANAPHOR.fullmatch("تعدادشان چند تاست؟")


@pytest.mark.parametrize("number,limit", [("سه", 3), ("پنج", 5), ("۱۰", 10)])
def test_literal_frequency_ranking_is_bounded(number, limit):
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    question = f"{number} مهارت پرتکرار در آگهی‌های مصنوعی را بر اساس تعداد آگهی رتبه‌بندی کن."
    proposal = explicit_posting_skill_rank_proposal(question)
    assert proposal and proposal["limit"] == limit and proposal["keys"] == ["skills"]
    resolved = resolve_goal({**proposal, "intent": "rank"}, question,
                            datetime(2026, 12, 28, tzinfo=timezone.utc), None)
    assert resolved.planner_ready
    assert explicit_posting_skill_rank_proposal(question + " فقط در سال ۲۰۲۴") is None
