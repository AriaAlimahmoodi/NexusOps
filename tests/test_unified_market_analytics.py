from __future__ import annotations

import sys
from types import ModuleType, SimpleNamespace

from tools.unified_market_analytics import collect_market_skill_metrics


class FakeClient:
    def __init__(self, documents):
        self.documents = documents
        self.indices = SimpleNamespace(
            exists=lambda *, index: index in documents
        )


def test_market_skills_pool_real_synthetic_text_and_manual_observations(monkeypatch):
    docs = {
        "job_postings_real": [
            {"skills": ["Python"], "raw_skill_labels": ["Python programming"]},
            {"skills": [], "raw_skill_labels": []},
        ],
        "job_postings_synthetic": [
            {"skills": ["Python", "SQL"], "raw_skill_labels": ["SQL"]},
        ],
        "iranitjobs2021_market_real": [
            {"posting_id": "example", "keywords_raw": "Python, SQL",
             "ad_title": "Python developer",
             "ad_text": "Python preferred. SQL is required. Our projects use SQL."},
        ],
        "labor_market": [
            {"skill": "Python", "frequency": 100, "demand_score": 4.5},
            {"skill": "SQL", "frequency": 50, "demand_score": 4.0},
        ],
    }

    helpers = ModuleType("elasticsearch.helpers")
    helpers.scan = lambda client, *, index, query, allow_partial_search_results: (
        {"_source": record} for record in client.documents[index]
    )
    elasticsearch = ModuleType("elasticsearch")
    elasticsearch.helpers = helpers
    monkeypatch.setitem(sys.modules, "elasticsearch", elasticsearch)
    monkeypatch.setitem(sys.modules, "elasticsearch.helpers", helpers)

    rows, sources = collect_market_skill_metrics(FakeClient(docs))

    assert [row["skill"] for row in rows] == ["Python", "SQL"]
    assert rows[0]["record_count"] == 4
    assert rows[0]["total_frequency"] == 103
    assert rows[0]["average_demand_score"] == 4.47
    assert rows[1]["record_count"] == 3
    assert rows[1]["total_frequency"] == 52
    assert {source["classification"] for source in sources} == {"real", "synthetic"}
    assert sum(source["records_read"] for source in sources) == 6
    iran = next(source for source in sources if source["source"] == "iranitjobs2021_real")
    assert iran["records_with_skill"] == 1
    by_skill = {row["skill_id"]: row for row in iran["skill_evidence"]}
    assert len(iran["skill_evidence"]) == len(by_skill) == 2
    assert by_skill["python"]["posting_id"] == "example"
    assert by_skill["python"]["evidence"] == [
        {"source_field": "keywords_raw", "phrase": "Python", "kind": "keyword_tag"},
        {"source_field": "ad_title", "phrase": "Python", "kind": "title_mention"},
        {"source_field": "ad_text", "phrase": "Python preferred", "kind": "preferred"},
    ]
    assert [item for item in by_skill["sql"]["evidence"] if item["source_field"] == "ad_text"] == [
        {"source_field": "ad_text", "phrase": "SQL is required", "kind": "required"},
        {"source_field": "ad_text", "phrase": "SQL", "kind": "unclassified"},
    ]



def test_missing_any_configured_market_input_fails_clearly():
    import pytest

    from tools.unified_market_analytics import UnifiedMarketAnalyticsError

    client = FakeClient({"job_postings_real": []})
    with pytest.raises(UnifiedMarketAnalyticsError, match="Required unified market inputs"):
        collect_market_skill_metrics(client)


def test_iran_text_matching_uses_exact_terms_not_substrings(monkeypatch):
    docs = {
        "job_postings_real": [{"skills": ["Go"], "raw_skill_labels": ["Go"]}],
        "job_postings_synthetic": [],
        "iranitjobs2021_market_real": [
            {"keywords_raw": "ongoing development", "ad_title": "Developer", "ad_text": ""},
        ],
        "labor_market": [],
    }
    helpers = ModuleType("elasticsearch.helpers")
    helpers.scan = lambda client, *, index, query, allow_partial_search_results: (
        {"_source": record} for record in client.documents[index]
    )
    elasticsearch = ModuleType("elasticsearch")
    elasticsearch.helpers = helpers
    monkeypatch.setitem(sys.modules, "elasticsearch", elasticsearch)
    monkeypatch.setitem(sys.modules, "elasticsearch.helpers", helpers)

    rows, _ = collect_market_skill_metrics(FakeClient(docs))
    assert rows[0]["record_count"] == 1
