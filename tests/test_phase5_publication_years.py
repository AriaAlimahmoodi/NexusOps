from types import SimpleNamespace

import pytest

from tools.computational_engine.service import read_publication_years
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.dataset_registry import get_operational_alias
from tools.metric_registry import V1, get_metric


def result(operation, data, *, complete=True, status="success"):
    return SimpleNamespace(
        status=status, operation=operation, dataset=MARKET, source=get_operational_alias(MARKET),
        scope="operational", classification="synthetic", complete=complete, data=data,
    )


class Access:
    def __init__(self, *, coverage=None, calendar=None):
        self.coverage = coverage or result(
            "counts", {"total_documents": 4, "counts": {"missing_publication_date": 0}}
        )
        self.calendar = calendar or result("calendar", {
            "total_documents": 3,
            "buckets": [
                {"key": ("2024-01-01",), "documents": 2},
                {"key": ("2025-01-01",), "documents": 1},
            ],
        })
        self.requests = []

    def execute(self, request, *, budget=None):
        self.requests.append(request)
        return self.coverage if request.operation == "counts" else self.calendar


def test_publication_year_counts_use_registered_operational_calendar_contract():
    access = Access()
    observed = read_publication_years(access, "2024-01-01", "2026-01-01")
    contract = get_metric("publication_years", V1)
    assert observed["status"] == "computed"
    assert observed["result"] == {"2024": 2, "2025": 1}
    assert observed["window_documents"] == 3
    assert observed["population_documents"] == 4
    assert observed["missing_publication_date_documents"] == 0
    assert observed["source"] == get_operational_alias(MARKET)
    assert observed["formula"] == "count scoped posting documents by publication year"
    assert contract.implementation == "tools.computational_engine.service.read_publication_years"
    assert [request.operation for request in access.requests] == ["counts", "calendar"]
    assert access.requests[1].calendar == ("published_at", "year", "2024-01-01", "2026-01-01")
    assert access.requests[1].record_type == "posting"


def test_empty_window_is_an_empty_computed_result_not_an_invented_zero_year():
    access = Access(
        coverage=result("counts", {"total_documents": 0, "counts": {"missing_publication_date": 0}}),
        calendar=result("calendar", {"total_documents": 0, "buckets": []}),
    )
    observed = read_publication_years(access, "2024-01-01", "2025-01-01")
    assert observed["status"] == "computed" and observed["result"] == {}
    assert observed["window_documents"] == 0


def test_missing_publication_date_makes_year_distribution_unavailable():
    access = Access(coverage=result(
        "counts", {"total_documents": 4, "counts": {"missing_publication_date": 1}}
    ))
    observed = read_publication_years(access, "2024-01-01", "2026-01-01")
    assert observed["status"] == "unavailable" and observed["result"] is None
    assert observed["reason"] == "missing_publication_dates"
    assert observed["missing_publication_date_documents"] == 1


@pytest.mark.parametrize("bad_result", [
    result("counts", {"total_documents": 4, "counts": {"missing_publication_date": 0}}, complete=False),
    result("counts", {"total_documents": 4, "counts": {"missing_publication_date": 0}}, status="partial"),
    result("calendar", {"total_documents": 3, "buckets": []}, complete=False),
])
def test_incomplete_read_never_becomes_a_metric(bad_result):
    access = Access(coverage=bad_result)
    observed = read_publication_years(access, "2024-01-01", "2026-01-01")
    assert observed["status"] == "unavailable" and observed["result"] is None
    assert observed["reason"] == "incomplete_read_evidence"


@pytest.mark.parametrize(("start", "end"), [
    ("2024-01-01", "2024-01-01"),
    ("2024-01-01", "2036-01-01"),
    ("2024-02-30", "2025-01-01"),
])
def test_invalid_calendar_window_is_rejected_before_any_read(start, end):
    access = Access()
    with pytest.raises(ValueError):
        read_publication_years(access, start, end)
    assert access.requests == []


@pytest.mark.parametrize("calendar_data", [
    {"total_documents": 3, "buckets": [{"key": ("2024-01-01",), "documents": 2}]},
    {"total_documents": 2, "buckets": [
        {"key": ("2024-01-01",), "documents": 1},
        {"key": ("2024-01-01",), "documents": 1},
    ]},
    {"total_documents": 1, "buckets": [{"key": ("2024-01-01",), "documents": True}]},
])
def test_inconsistent_calendar_evidence_is_unavailable(calendar_data):
    access = Access(calendar=result("calendar", calendar_data))
    observed = read_publication_years(access, "2024-01-01", "2026-01-01")
    assert observed["status"] == "unavailable" and observed["result"] is None
    assert observed["reason"] in {"inconsistent_calendar_total", "duplicate_calendar_year",
                                   "malformed_calendar_bucket"}
