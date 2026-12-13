from datetime import date
from types import SimpleNamespace

import pytest

from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.analytical_access import AnalyticalAccess, ReadBudget
from tools.computational_engine import monthly_demand
from tools.computational_engine.service import read_monthly_demand
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.dataset_registry import get_operational_alias
from tools.metric_registry import MONTHLY_VERSION, get_metric


def read_result(operation, data, *, complete=True, status="success", source=None,
                scope="operational", classification="synthetic", dataset=MARKET,
                next_key=None, diagnostics=None, warnings=()):
    if next_key is not None:
        data["next"] = next_key
    return SimpleNamespace(
        status=status, operation=operation, dataset=dataset, source=source or get_operational_alias(MARKET),
        scope=scope, classification=classification, complete=complete, data=data,
        trace_id=f"trace-{operation}", diagnostics=diagnostics or {}, warnings=warnings,
        limitations=("Pages read the current alias view.",) if operation == "calendar" else (),
    )


class MemoryAccess:
    """In-memory typed-read double that aggregates each (month, posting ID) once."""

    def __init__(self, rows, *, coverage_status="success", calendar_pages=None):
        self.rows = rows
        self.coverage_status = coverage_status
        self.calendar_pages = list(calendar_pages) if calendar_pages is not None else None
        self.requests = []

    def execute(self, request, *, budget=None):
        self.requests.append(request)
        if budget is not None:
            budget.requests += 1
        if request.operation == "counts":
            missing = sum(not row.get("published_at") for row in self.rows)
            return read_result("counts", {"total_documents": len(self.rows),
                                           "counts": {"missing_publication_date": missing}},
                               status=self.coverage_status)
        if self.calendar_pages is not None:
            return self.calendar_pages.pop(0)
        start, end = request.calendar[2:]
        skill = next(condition.value for label, condition in request.facets if label == "matching")
        grouped = {}
        for row in self.rows:
            published = row.get("published_at")
            if not published or not start <= published < end:
                continue
            month_key = published[:7] + "-01"
            key = (month_key, row.get("posting_id"))
            grouped.setdefault(key, []).append(row)
        buckets = []
        for (month_key, posting_id), docs in sorted(grouped.items(), key=lambda item: item[0]):
            recorded = sum(bool(doc.get("skills")) for doc in docs)
            matched = sum(skill in (doc.get("skills") or []) for doc in docs)
            buckets.append({"key": (month_key, posting_id), "documents": len(docs),
                            "facets": {"recorded": recorded, "matching": matched}})
        window_docs = sum(len(docs) for docs in grouped.values())
        return read_result("calendar", {"total_documents": window_docs, "buckets": buckets})


class PendingClient:
    """Transport fixture for exercising the actual Phase 3 adapter request/response path."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def options(self, **options):
        assert options["max_retries"] == 0 and not options["retry_on_timeout"]
        return self

    def search(self, **params):
        self.calls.append(params)
        return self.responses.pop(0)


def test_typed_monthly_scores_match_existing_formula_with_duplicate_posting_rows(monkeypatch):
    rows = [
        {"posting_id": "A", "published_at": "2024-01-03", "skills": ["python", "python"]},
        {"posting_id": "A", "published_at": "2024-01-03", "skills": ["python", "sql"]},
        {"posting_id": "B", "published_at": "2024-01-09", "skills": ["sql"]},
        {"posting_id": "C", "published_at": "2024-02-01", "skills": []},
        {"posting_id": "D", "published_at": "2024-03-19", "skills": ["python"]},
    ]
    monkeypatch.setattr(monthly_demand, "scan", lambda *args, **kwargs: (
        {"_source": row} for row in rows
    ))
    legacy = monthly_demand.monthly_demand(object(), "Python", date(2024, 1, 1), date(2024, 3, 1))
    access = MemoryAccess(rows)
    typed = read_monthly_demand(access, "Python", date(2024, 1, 1), date(2024, 3, 1))
    for key in ("months", "computable_months", "frequency", "average_demand_score",
                "start_date", "end_date_exclusive", "metric_version", "unit"):
        assert typed[key] == legacy[key]
    assert [row["demand_score"] for row in typed["months"]] == [50, None, 100]
    assert typed["average_demand_score"] == 75
    assert typed["status"] == "computed"
    assert typed["metric_version"] == MONTHLY_VERSION
    assert typed["classification"] == "synthetic"
    assert typed["source"] == get_operational_alias(MARKET)
    assert typed["monthly_formula"] == get_metric("demand_score", MONTHLY_VERSION).definition.formula
    assert typed["average_formula"] == get_metric(
        "average_demand_score", MONTHLY_VERSION
    ).definition.formula
    assert typed["limitations"] == (
        get_metric("demand_score", MONTHLY_VERSION).limitation,
        get_metric("average_demand_score", MONTHLY_VERSION).limitation,
    )
    assert [request.operation for request in access.requests] == ["counts", "calendar"]
    assert access.requests[1].calendar == ("published_at", "month", "2024-01-01", "2024-04-01")
    assert access.requests[1].keys == ("posting_id",)
    assert {name: get_metric(name, MONTHLY_VERSION).implementation
            for name in ("demand_score", "average_demand_score")} == {
                "demand_score": "tools.computational_engine.service.read_monthly_demand",
                "average_demand_score": "tools.computational_engine.service.read_monthly_demand",
            }


def test_calendar_facets_use_the_real_phase3_composite_adapter_contract():
    client = PendingClient([
        {"hits": {"total": {"relation": "eq", "value": 4}, "hits": []},
         "_shards": {"failed": 0}, "timed_out": False,
         "aggregations": {"facets": {"buckets": {"missing_publication_date": {"doc_count": 0}}}}},
        {"hits": {"total": {"relation": "eq", "value": 4}, "hits": []},
         "_shards": {"failed": 0}, "timed_out": False,
         "aggregations": {"groups": {"buckets": [
             {"key": {"published_at": "2024-01-01", "posting_id": "A"}, "doc_count": 2,
              "facets": {"buckets": {"recorded": {"doc_count": 2}, "matching": {"doc_count": 1}}}},
             {"key": {"published_at": "2024-01-01", "posting_id": "B"}, "doc_count": 2,
              "facets": {"buckets": {"recorded": {"doc_count": 2}, "matching": {"doc_count": 0}}}},
         ]}}},
    ])
    typed = read_monthly_demand(AnalyticalAccess(ElasticsearchAdapter(client)), "python",
                                date(2024, 1, 1), date(2024, 1, 1))
    assert typed["status"] == "computed"
    assert typed["months"] == [{"month": "2024-01", "numerator": 1,
                                "denominator": 2, "demand_score": 50.0}]
    calendar = client.calls[1]
    composite = calendar["aggs"]["groups"]["composite"]
    assert composite["sources"][0]["published_at"]["date_histogram"]["calendar_interval"] == "month"
    assert composite["sources"][1]["posting_id"]["terms"]["missing_bucket"] is True
    assert calendar["aggs"]["groups"]["aggs"]["facets"]["filters"]["filters"].keys() == {
        "recorded", "matching",
    }
    normalized = typed["evidence"]["read_requests"]
    assert normalized == 2


def test_month_boundary_is_inclusive_through_end_month_and_exclusive_after_it():
    rows = [
        {"posting_id": "A", "published_at": "2024-01-01", "skills": ["python"]},
        {"posting_id": "B", "published_at": "2024-03-31", "skills": ["python"]},
        {"posting_id": "C", "published_at": "2024-04-01", "skills": ["python"]},
    ]
    access = MemoryAccess(rows)
    result = read_monthly_demand(access, "python", date(2024, 1, 1), date(2024, 3, 1))
    assert result["end_date_exclusive"] == "2024-04-01"
    assert [month["month"] for month in result["months"]] == ["2024-01", "2024-02", "2024-03"]
    assert [month["numerator"] for month in result["months"]] == [1, 0, 1]
    assert [month["demand_score"] for month in result["months"]] == [100.0, None, 100.0]
    assert result["average_demand_score"] == 100


def test_empty_period_and_zero_denominator_months_are_not_zero_filled():
    empty = read_monthly_demand(MemoryAccess([]), "python", date(2024, 1, 1), date(2024, 2, 1))
    assert empty["status"] == "computed"
    assert [row["demand_score"] for row in empty["months"]] == [None, None]
    assert empty["average_demand_score"] is None and empty["computable_months"] == 0

    rows = [
        {"posting_id": "A", "published_at": "2024-01-02", "skills": []},
        {"posting_id": "B", "published_at": "2024-02-02", "skills": ["sql"]},
    ]
    zero = read_monthly_demand(MemoryAccess(rows), "python", date(2024, 1, 1), date(2024, 2, 1))
    assert [row["denominator"] for row in zero["months"]] == [0, 1]
    assert [row["demand_score"] for row in zero["months"]] == [None, 0.0]
    assert zero["average_demand_score"] == 0 and zero["computable_months"] == 1


def test_missing_publication_date_makes_monthly_result_unavailable():
    access = MemoryAccess([{"posting_id": "A", "skills": ["python"]}])
    result = read_monthly_demand(access, "python", date(2024, 1, 1), date(2024, 1, 1))
    assert result["status"] == "unavailable" and result["result"] is None
    assert result["reason"] == "missing_publication_dates"
    assert len(access.requests) == 1


@pytest.mark.parametrize("coverage_status", ["partial", "failed"])
def test_incomplete_date_coverage_never_becomes_a_score(coverage_status):
    access = MemoryAccess([], coverage_status=coverage_status)
    result = read_monthly_demand(access, "python", date(2024, 1, 1), date(2024, 1, 1))
    assert result["status"] == "unavailable" and result["result"] is None


def test_partial_calendar_page_never_returns_partial_month_scores():
    partial_page = read_result(
        "calendar", {"total_documents": 1, "buckets": []}, complete=False,
        status="partial", next_key=("2024-01-01", "A"),
    )
    access = MemoryAccess([], calendar_pages=[partial_page])
    result = read_monthly_demand(access, "python", date(2024, 1, 1), date(2024, 1, 1))
    assert result["status"] == "unavailable" and result["result"] is None
    assert result["reason"] == "incomplete_monthly_aggregation"


def test_missing_grouped_documents_make_the_monthly_read_unavailable():
    page = read_result("calendar", {
        "total_documents": 2,
        "buckets": [{"key": ("2024-01-01", "A"), "documents": 1,
                     "facets": {"recorded": 1, "matching": 1}}],
    })
    access = MemoryAccess([], calendar_pages=[page])
    result = read_monthly_demand(access, "python", date(2024, 1, 1), date(2024, 1, 1))
    assert result["status"] == "unavailable" and result["result"] is None
    assert result["reason"] == "monthly_bucket_population_mismatch"


def test_exhausted_shared_request_budget_returns_unavailable_without_calendar_read():
    access = MemoryAccess([])
    budget = ReadBudget(requests=59)
    result = read_monthly_demand(access, "python", date(2024, 1, 1), date(2024, 1, 1), budget=budget)
    assert result["status"] == "unavailable" and result["result"] is None
    assert result["reason"] == "monthly_bucket_page_limit_exceeded"
    assert [request.operation for request in access.requests] == ["counts"]


@pytest.mark.parametrize(("start", "end"), [
    (date(2024, 1, 2), date(2024, 2, 1)),
    (date(2024, 2, 1), date(2024, 1, 1)),
    (date(2010, 1, 1), date(2020, 1, 1)),
])
def test_invalid_or_unsupported_month_windows_do_not_read(start, end):
    access = MemoryAccess([])
    with pytest.raises(ValueError):
        read_monthly_demand(access, "python", start, end)
    assert access.requests == []


def test_incomplete_scope_and_missing_posting_identity_are_unavailable():
    wrong_source = read_result("counts", {"total_documents": 0,
                                           "counts": {"missing_publication_date": 0}},
                               source="other_alias")
    access = MemoryAccess([], calendar_pages=[])
    access.execute = lambda request, budget=None: (access.requests.append(request) or wrong_source)
    result = read_monthly_demand(access, "python", date(2024, 1, 1), date(2024, 1, 1))
    assert result["status"] == "unavailable" and result["reason"] == "incomplete_publication_date_coverage"

    missing_id = MemoryAccess([{"published_at": "2024-01-02", "skills": ["python"]}])
    result = read_monthly_demand(missing_id, "python", date(2024, 1, 1), date(2024, 1, 1))
    assert result["status"] == "unavailable" and result["reason"] == "malformed_monthly_bucket"
