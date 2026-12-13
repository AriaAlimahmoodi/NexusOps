from types import SimpleNamespace

import pytest

from tools.computational_engine import service
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.dataset_registry import get_operational_alias
from tools.metric_registry import V1, get_metric


def read_result(operation, data, *, complete=True, status="success", source=None,
                dataset=MARKET, scope="operational", classification="synthetic"):
    return SimpleNamespace(status=status, operation=operation, dataset=dataset,
                           source=source or get_operational_alias(MARKET), scope=scope,
                           classification=classification, complete=complete, data=data,
                           trace_id=f"trace-{operation}", warnings=(), diagnostics={})


class CalendarAccess:
    def __init__(self, *, previous=(10, 2), current=(10, 4), missing_dates=0,
                 calendar_complete=True, coverage_complete=True):
        self.previous, self.current = previous, current
        self.missing_dates = missing_dates
        self.calendar_complete, self.coverage_complete = calendar_complete, coverage_complete
        self.requests = []

    def execute(self, request, *, budget=None):
        self.requests.append(request)
        if request.operation == "counts":
            return read_result("counts", {"total_documents": 20,
                                           "counts": {"missing_publication_date": self.missing_dates}},
                               complete=self.coverage_complete)
        rows = []
        total = 0
        for month, (count, matching) in (("2024-01", self.previous), ("2024-03", self.current)):
            if count:
                rows.append({"key": (month + "-01",), "documents": count,
                             "facets": {"matching": matching}})
                total += count
        return read_result("calendar", {"total_documents": total, "buckets": rows},
                           complete=self.calendar_complete)


def test_demand_growth_uses_registered_monthly_share_formula_and_calendar_boundaries():
    access = CalendarAccess()
    observed = service.read_demand_growth(access, "Python", "2024-01", "2024-03")
    assert observed["status"] == "computed"
    assert observed["months"]["2024-01"]["share"] == 20
    assert observed["months"]["2024-03"]["share"] == 40
    assert observed["result"] == 100
    assert observed["result"] == service.compute("demand_growth", 40 - 20, 20)["result"]
    assert observed["time_basis"] == "published_at"
    assert access.requests[1].calendar == ("published_at", "month", "2024-01-01", "2024-04-01")
    assert access.requests[1].facets[0][0] == "matching"
    assert get_metric("demand_growth", V1).implementation.endswith("read_demand_growth")


@pytest.mark.parametrize("access,reason", [
    (CalendarAccess(previous=(0, 0), current=(10, 3)), "empty_period"),
    (CalendarAccess(previous=(10, 0), current=(10, 3)), "zero_denominator"),
    (CalendarAccess(missing_dates=1), "missing_publication_dates"),
    (CalendarAccess(calendar_complete=False), "incomplete_read_evidence"),
    (CalendarAccess(coverage_complete=False), "incomplete_read_evidence"),
])
def test_demand_growth_does_not_turn_empty_zero_or_incomplete_evidence_into_zero(access, reason):
    observed = service.read_demand_growth(access, "python", "2024-01", "2024-03")
    assert observed["result"] is None
    assert observed["reason"] == reason
    assert observed["status"] in {"not_computable", "unavailable"}


def test_demand_growth_rejects_bad_month_order_before_reading():
    access = CalendarAccess()
    with pytest.raises(ValueError):
        service.read_demand_growth(access, "python", "2024-03", "2024-01")
    assert not access.requests


def test_market_frequency_share_reuses_complete_skill_buckets(monkeypatch):
    evidence = read_result("group", {"total_documents": 3, "buckets": [
        {"key": ("python",), "documents": 2}, {"key": ("sql",), "documents": 2},
    ]})
    monkeypatch.setattr(service, "read_skill_frequency_ranking", lambda *a, **k: {
        "status": "computed", "evidence": evidence,
    })
    result = service.read_market_frequency_share(object(), "python")
    assert result["status"] == "computed"
    assert result["numerator"] == 2 and result["denominator"] == 4
    assert result["result"] == 50
    assert result["classification"] == "synthetic"


def test_market_frequency_share_fails_closed_when_ranking_buckets_are_unavailable(monkeypatch):
    monkeypatch.setattr(service, "read_skill_frequency_ranking", lambda *a, **k: {
        "status": "unavailable", "reason": "skill_bucket_limit_exceeded", "evidence": None,
    })
    result = service.read_market_frequency_share(object(), "python")
    assert result["status"] == "unavailable" and result["result"] is None


class RelationshipReader:
    def __init__(self, result):
        self.result = result
        self.request = None

    def execute(self, request, *, budget=None):
        self.request = request
        return self.result


def relationship_result(rows, *, complete=True, status="success", total=None,
                        right_classification="real", duplicate=False):
    from tools.semantic_relationships import CATALOG, EVIDENCE

    left = get_metric("documented_course_coverage", V1).source_aliases[0]
    right = get_metric("documented_course_coverage", V1).source_aliases[1]
    return SimpleNamespace(
        status=status, complete=complete, relationship="course_witness", dataset=CATALOG,
        source=left, scope="operational", classification="real", data={
            "rows": rows, "total_documents": len(rows) if total is None else total, "next": None,
        }, provenance={
            "left": {"alias": left, "classification": "real"},
            "right": {"alias": right, "classification": right_classification},
        }, diagnostics={}, trace_id="trace-course-witness",
    )


def test_documented_course_coverage_deduplicates_witnesses_by_program_course():
    rows = [
        {"key": ("program-a", "course-1"), "documented_skills": ["python"]},
        {"key": ("program-b", "course-1"), "documented_skills": ["sql"]},
    ]
    reader = RelationshipReader(relationship_result(rows))
    result = service.read_documented_course_coverage(reader, "python")
    assert result["status"] == "computed" and result["result"] == 50
    assert result["numerator"] == 1 and result["denominator"] == 2
    assert result["classification"] == "real"
    assert reader.request.name == "course_witness" and reader.request.limit == 500


@pytest.mark.parametrize("result", [
    relationship_result([], complete=False),
    relationship_result([], status="failed"),
    relationship_result([{"key": ("program", "course"), "documented_skills": []}], total=2),
    relationship_result([
        {"key": ("program", "course"), "documented_skills": ["python"]},
        {"key": ("program", "course"), "documented_skills": ["python"]},
    ]),
    relationship_result([], right_classification="synthetic"),
])
def test_documented_course_coverage_rejects_incomplete_ambiguous_or_mixed_scope(result):
    observed = service.read_documented_course_coverage(RelationshipReader(result), "python")
    assert observed["status"] == "unavailable" and observed["result"] is None


def test_documented_market_curriculum_gap_preserves_independent_denominators(monkeypatch):
    monkeypatch.setattr(service, "read_market_frequency_share", lambda *a, **k: {
        "status": "computed", "skill_id": "python", "result": 25.0,
        "denominator": 200, "source": "synthetic-market",
    })
    monkeypatch.setattr(service, "read_documented_course_coverage", lambda *a, **k: {
        "status": "computed", "skill_id": "python", "result": 10.0,
        "denominator": 100, "sources": ("national-catalog", "course-evidence"),
    })
    result = service.read_documented_market_curriculum_gap(object(), object(), "python")
    assert result["status"] == "computed" and result["result"] == 15.0
    assert result["classifications"] == {"market": "synthetic", "curriculum": "real"}
    assert result["market_occurrence_denominator"] == 200
    assert result["curriculum_course_denominator"] == 100


def test_peak_year_registry_points_to_typed_reader():
    assert get_metric("peak_year", V1).implementation == "tools.computational_engine.service.read_peak_year"
