import pytest

from tools.computational_engine.service import read_peak_year
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.dataset_registry import get_operational_alias


def years(status="computed", result=None, reason=None):
    return {
        "status": status, "result": result,
        "reason": reason,
        "classification": "synthetic", "source": get_operational_alias(MARKET),
        "scope": "operational", "window": {"start": "2020-01-01", "end_exclusive": "2026-01-01"},
        "evidence": {"calendar": "trace"}, "window_documents": sum((result or {}).values()),
        "population_documents": sum((result or {}).values()), "missing_publication_date_documents": 0,
    }


class Access:
    def __init__(self, value): self.value=value


def test_peak_year_selects_largest_count(monkeypatch):
    monkeypatch.setattr("tools.computational_engine.service.read_publication_years", lambda *a, **k: years(result={"2022":3,"2023":8,"2024":4}))
    result=read_peak_year(Access(None),"2020-01-01","2026-01-01")
    assert result["status"]=="computed" and result["result"]=="2023"
    assert result["year_counts"]=={"2022":3,"2023":8,"2024":4}
    assert result["evidence"]=={"calendar":"trace"}


def test_peak_year_breaks_ties_by_earlier_year(monkeypatch):
    monkeypatch.setattr("tools.computational_engine.service.read_publication_years", lambda *a, **k: years(result={"2024":5,"2022":5,"2023":2}))
    result=read_peak_year(Access(None),"2020-01-01","2026-01-01")
    assert result["result"]=="2022"


@pytest.mark.parametrize("value", [years(result={}), years(status="unavailable",reason="missing_publication_dates"), years(status="unavailable",reason="incomplete_read_evidence")])
def test_peak_year_preserves_unavailable_or_empty(value, monkeypatch):
    monkeypatch.setattr("tools.computational_engine.service.read_publication_years", lambda *a, **k: value)
    result=read_peak_year(Access(None),"2020-01-01","2026-01-01")
    assert result["result"] is None
    assert result["status"] in {"not_computable","unavailable"}


def test_peak_year_rejects_malformed_counts(monkeypatch):
    monkeypatch.setattr("tools.computational_engine.service.read_publication_years", lambda *a, **k: years(result={"20x4":3}))
    result=read_peak_year(Access(None),"2020-01-01","2026-01-01")
    assert result["status"]=="unavailable" and result["reason"]=="malformed_year_counts"
