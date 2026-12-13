from types import SimpleNamespace

import pytest

from tools.computational_engine.service import read_skill_frequency_ranking
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.dataset_registry import get_operational_alias
from tools.metric_registry import V1, get_metric


def read_result(*, rows, status="success", complete=True, source=None,
                classification="synthetic", diagnostics=None, warnings=(), more=False):
    counts = {}
    missing = 0
    for row in rows:
        skills = row.get("skills") or ()
        if not skills:
            missing += 1
        for skill in set(skills):
            counts[skill] = counts.get(skill, 0) + 1
    buckets = [{"key": (skill,), "documents": count}
               for skill, count in sorted(counts.items())]
    if missing:
        buckets.append({"key": (None,), "documents": missing})
    next_key = None
    if more:
        buckets, next_key = buckets[:500], ("skill-0499",)
    return SimpleNamespace(
        status=status, operation="group", dataset=MARKET, scope="operational",
        classification=classification, source=source or get_operational_alias(MARKET),
        complete=complete, data={"total_documents": len(rows), "buckets": buckets,
                                 **({"next": next_key} if more else {})},
        diagnostics=diagnostics or {}, warnings=warnings, trace_id="trace-test",
    )


class Access:
    def __init__(self, result):
        self.result = result
        self.requests = []

    def execute(self, request, *, budget=None):
        self.requests.append(request)
        return self.result


def test_ranking_deduplicates_each_posting_and_orders_ties_by_skill_id():
    rows = [
        {"skills": ["python", "python", "sql"]},
        {"skills": ["python", "rust"]},
        {"skills": ["sql", "rust", "rust"]},
    ]
    access = Access(read_result(rows=rows))
    observed = read_skill_frequency_ranking(access, limit=3)
    assert observed["status"] == "computed"
    assert observed["result"] == [
        {"rank": 1, "skill_id": "python", "posting_count": 2},
        {"rank": 2, "skill_id": "rust", "posting_count": 2},
        {"rank": 3, "skill_id": "sql", "posting_count": 2},
    ]
    contract = get_metric("skill_frequency_ranking", V1)
    assert observed["formula"] == contract.definition.formula
    assert observed["classification"] == "synthetic"
    assert observed["source"] == get_operational_alias(MARKET)
    assert observed["trace_id"] == "trace-test"
    assert access.requests[0].operation == "group"
    assert access.requests[0].keys == ("skills",)
    assert access.requests[0].limit == 500
    assert access.requests[0].record_type == "posting"
    assert contract.implementation == "tools.computational_engine.service.read_skill_frequency_ranking"


def test_empty_population_returns_an_exact_empty_ranking():
    observed = read_skill_frequency_ranking(Access(read_result(rows=[])))
    assert observed["status"] == "computed" and observed["result"] == []
    assert observed["population_documents"] == 0
    assert observed["skill_buckets"] == 0


@pytest.mark.parametrize("limit", [0, 51, True, 2.5, "5", None])
def test_invalid_ranking_limit_is_rejected_without_read(limit):
    access = Access(read_result(rows=[]))
    with pytest.raises(ValueError):
        read_skill_frequency_ranking(access, limit=limit)
    assert access.requests == []


@pytest.mark.parametrize(("status", "complete"), [
    ("partial", False), ("success", False), ("failed", False),
])
def test_incomplete_or_failed_aggregation_never_becomes_a_ranking(status, complete):
    access = Access(read_result(rows=[{"skills": ["python"]}], status=status, complete=complete))
    observed = read_skill_frequency_ranking(access)
    assert observed["status"] == "unavailable" and observed["result"] is None


def test_over_500_skill_buckets_returns_unavailable_instead_of_truncated_top_n():
    skills = [f"skill-{number:04d}" for number in range(501)]
    buckets = [{"key": (skill,), "documents": 1} for skill in skills[:500]]
    result = SimpleNamespace(
        status="success", operation="group", dataset=MARKET, scope="operational",
        classification="synthetic", source=get_operational_alias(MARKET), complete=False,
        data={"total_documents": 501, "buckets": buckets, "next": (skills[499],)},
        diagnostics={}, warnings=(), trace_id="trace-capped",
    )
    observed = read_skill_frequency_ranking(Access(result), limit=5)
    assert observed["status"] == "unavailable" and observed["result"] is None
    assert observed["reason"] == "skill_bucket_limit_exceeded"


@pytest.mark.parametrize(("diagnostics", "warnings", "data"), [
    ({"doc_count_error_upper_bound": 1}, (), None),
    ({"sum_other_doc_count": 4}, (), None),
    ({"approximate": True}, (), None),
    ({}, ("terms buckets omitted",), None),
    ({}, (), {"sum_other_doc_count": 1}),
])
def test_approximate_or_omitted_aggregation_is_unavailable(diagnostics, warnings, data):
    result = read_result(rows=[{"skills": ["python"]}], diagnostics=diagnostics,
                         warnings=warnings)
    if data:
        result.data.update(data)
    observed = read_skill_frequency_ranking(Access(result))
    assert observed["status"] == "unavailable" and observed["result"] is None
    assert observed["reason"] == "approximate_or_omitted_aggregation_evidence"


def test_missing_or_empty_indexed_skill_values_are_unavailable():
    for rows in ([{"skills": ["python"]}, {}], [{"skills": ["python"]}, {"skills": []}]):
        observed = read_skill_frequency_ranking(Access(read_result(rows=rows)))
        assert observed["status"] == "unavailable" and observed["result"] is None
        assert observed["reason"] == "missing_indexed_skill_values"
        assert observed["missing_skill_documents"] == 1


@pytest.mark.parametrize(("source", "classification"), [
    ("some_other_alias", "synthetic"),
    (get_operational_alias(MARKET), "real"),
])
def test_wrong_source_or_classification_is_unavailable(source, classification):
    observed = read_skill_frequency_ranking(Access(read_result(
        rows=[{"skills": ["python"]}], source=source, classification=classification,
    )))
    assert observed["status"] == "unavailable" and observed["result"] is None
    assert observed["reason"] == "source_or_scope_mismatch"
