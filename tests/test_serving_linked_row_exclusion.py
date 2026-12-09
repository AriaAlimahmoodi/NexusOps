from elasticsearch import Elasticsearch

from config import ServingElasticsearch
from tools.retained_sources import EXCLUDED_PROGRAMS


class _FakeServingClient(ServingElasticsearch):
    def __init__(self):
        self.lookups = 0

    def _course_graduate_backing_indexes(self, targets):
        assert targets == ["course_graduate_records_synthetic"]
        return ["course_graduate_records_synthetic__v_test"]

    def _excluded_synthetic_graduate_ids(self):
        self.lookups += 1
        return ["G-SUT-1", "G-FUM-1"]


def _excluded_link_predicate(query):
    must_not = query["bool"]["must_not"]
    return next(
        clause["bool"]["filter"]
        for clause in must_not
        if isinstance(clause, dict) and "bool" in clause
    )


def test_linked_rows_are_excluded_before_search_aggregation_and_pagination(monkeypatch):
    captured = {}

    def fake_search(self, **kwargs):
        captured.update(kwargs)
        return {"hits": {"hits": []}}

    monkeypatch.setattr(Elasticsearch, "search", fake_search)
    client = _FakeServingClient()
    client.search(
        index="course_graduate_records_synthetic",
        query={"term": {"course_id": "C-1"}},
        size=10,
        aggs={"by_course": {"terms": {"field": "course_id"}}},
    )

    filters = _excluded_link_predicate(captured["query"])
    assert {"terms": {"graduate_id": ["G-SUT-1", "G-FUM-1"]}} in filters
    assert {"terms": {"_index": ["course_graduate_records_synthetic__v_test"]}} in filters
    assert captured["size"] == 10
    assert "aggs" in captured
    assert client.lookups == 1


def test_linked_rows_are_excluded_before_count_and_generic_paths_are_preserved(monkeypatch):
    captured = {}

    def fake_count(self, **kwargs):
        captured.update(kwargs)
        return {"count": 0}

    monkeypatch.setattr(Elasticsearch, "count", fake_count)
    client = _FakeServingClient()
    client.count(index="course_graduate_records_synthetic", query=None)
    assert _excluded_link_predicate(captured["query"])

    preserved = client._retained_serving_query(
        {"term": {"course_id": "GENERIC-1"}}, "course_graduate_records_real"
    )
    assert all(
        "graduate_id" not in clause.get("bool", {}).get("filter", [{}])[0].get("terms", {})
        for clause in preserved["bool"]["must_not"]
    )
    assert set(preserved["bool"]["must_not"][0]["terms"]["program_id"]) == EXCLUDED_PROGRAMS
    assert client.lookups == 1
