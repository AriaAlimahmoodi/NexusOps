from datetime import datetime, timezone

import pytest

from tools.conversation_constraint_evidence import (
    normalize_external_proposal_evidence,
    normalize_proposal_evidence,
)
from tools.conversation_semantics import resolve_goal
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID


@pytest.mark.parametrize("normalize", [normalize_proposal_evidence, normalize_external_proposal_evidence])
@pytest.mark.parametrize("question", [
    "What are the top 10 skills in synthetic job postings?",
    "Rank the top 10 skills by document count in synthetic job postings.",
    "۱۰ مهارت برتر آگهی‌های مصنوعی را نشان بده.",
])
def test_scalar_count_cannot_replace_category_ranking(normalize, question):
    proposal = {"operation": "count", "dataset": IRAN_CE_POSTINGS_ID,
                "scope": "operational", "goal_span": question}
    normalized, repairs = normalize(question, [proposal])
    assert "explicit_category_rank_recovered" in repairs
    goal = normalized[0]
    assert (goal["operation"], goal["keys"], goal["rank_by"], goal["limit"]) == (
        "rank", ["skills"], "document_count", 10)
    resolved = resolve_goal({**goal, "intent": "rank"}, question,
                            datetime(2026, 12, 22, tzinfo=timezone.utc), None)
    assert resolved.planner_ready


@pytest.mark.parametrize("question", [
    "How many synthetic job postings list Python?",
    "How many records contain the text 'top 10 skills'?",
])
def test_scalar_count_is_not_rewritten_without_ranking(question):
    proposal = {"operation": "count", "dataset": IRAN_CE_POSTINGS_ID,
                "scope": "operational", "goal_span": question}
    normalized, _ = normalize_proposal_evidence(question, [proposal])
    assert normalized[0]["operation"] == "count"


def test_rank_recovery_after_removal_of_model_added_slots():
    question = "What are the top 10 skills in synthetic job postings?"
    proposal = {"operation": "count", "dataset": IRAN_CE_POSTINGS_ID, "scope": "operational",
                "goal_span": question, "metric": "demand_share", "relationship": "course_witness",
                "fields": ["skills"]}
    normalized, repairs = normalize_proposal_evidence(question, [proposal])
    assert normalized[0]["operation"] == "rank"
    assert "explicit_category_rank_recovered" in repairs


@pytest.mark.parametrize("normalize", [normalize_proposal_evidence, normalize_external_proposal_evidence])
def test_rank_with_missing_keys_and_limit_uses_explicit_category(normalize):
    question = "Rank the top 10 skills by document count in synthetic job postings."
    proposal = {"operation": "rank", "dataset": IRAN_CE_POSTINGS_ID, "scope": "operational",
                "goal_span": question, "rank_by": "document_count"}
    normalized, _ = normalize(question, [proposal])
    assert normalized[0]["keys"] == ["skills"]
    assert normalized[0]["limit"] == 10


@pytest.mark.parametrize("normalize", [normalize_proposal_evidence, normalize_external_proposal_evidence])
def test_retrieval_topic_cannot_be_used_as_course_identifier(normalize):
    from tools.semantic_relationships import EVIDENCE

    question = 'Retrieve evidence for "FPGA" in CSE-113, limit 1, and cite the source.'
    proposal = {"operation": "retrieve", "dataset": EVIDENCE, "scope": "operational",
                "goal_span": question, "query": "FPGA", "limit": 1,
                "filters": [{"field": "course_id", "operator": "eq", "value": "FPGA", "evidence": "FPGA"}]}
    normalized, _ = normalize(question, [proposal])
    assert normalized[0]["filters"][0]["value"] == "CSE-113"


@pytest.mark.parametrize("normalize", [normalize_proposal_evidence, normalize_external_proposal_evidence])
def test_retrieval_identifier_contains_is_exact_identity(normalize):
    from tools.semantic_relationships import EVIDENCE

    question = 'Retrieve evidence for "FPGA" in CSE-113, limit 1, and cite the source.'
    proposal = {"operation": "retrieve", "dataset": EVIDENCE, "scope": "operational",
                "goal_span": question, "query": "FPGA", "limit": 1,
                "filters": [{"field": "course_id", "operator": "contains", "value": "CSE-113",
                             "evidence": "CSE-113"}]}
    normalized, _ = normalize(question, [proposal])
    assert normalized[0]["filters"][0]["operator"] == "eq"
    resolved = resolve_goal({**normalized[0], "intent": "analysis"}, question,
                            datetime(2026, 12, 22, tzinfo=timezone.utc), None)
    assert resolved.planner_ready, resolved.issue


def test_explicit_retrieval_does_not_override_conflicting_identifier():
    from tools.semantic_relationships import EVIDENCE

    question = 'Retrieve evidence for "FPGA" in CSE-113, limit 1, and cite the source.'
    proposal = {"operation": "retrieve", "dataset": EVIDENCE, "scope": "operational",
                "goal_span": question, "query": "FPGA", "limit": 1,
                "filters": [{"field": "course_id", "operator": "eq", "value": "CSE-112", "evidence": "CSE-112"}]}
    normalized, _ = normalize_proposal_evidence(question, [proposal])
    assert normalized[0]["filters"][0]["value"] == "CSE-112"
