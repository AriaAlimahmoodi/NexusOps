from __future__ import annotations

from types import SimpleNamespace

from tools import search


class FakeClient:
    def __init__(self):
        self.closed = False
        self.search_calls = []
        self.indices = SimpleNamespace(
            exists=lambda *, index: index in {"courses_real", "jobs_synthetic", "fpga_evidence_real", "orphan_synthetic__v_1234"},
            get_alias=lambda *, index: {"fpga-evidence-concrete": {"aliases": {"fpga_evidence_real": {}}}},
            get=lambda *, index: {"orphan_synthetic__v_1234": {}},
            get_mapping=lambda *, index: {index: {"mappings": {"properties": {
                "title": {"type": "text"}, "labels": {"type": "keyword"}
            }}}},
        )

    def search(self, *, index, size, allow_partial_search_results, query):
        self.search_calls.append(index)
        assert size == 5
        assert allow_partial_search_results is False
        assert query["simple_query_string"]["query"] == "python"
        assert query["simple_query_string"]["fields"] == ["*"]
        assert set(index) == {
            "courses_real", "jobs_synthetic", "fpga_evidence_real",
            "orphan_synthetic__v_1234",
        }
        hits = []
        concrete_by_target = {"fpga_evidence_real": "fpga-evidence-concrete"}
        for target in index:
            classification = "synthetic" if "synthetic" in target else "real"
            concrete = concrete_by_target.get(target, target)
            hits.append({
                "_index": concrete, "_id": "1", "_score": 2.0,
                "_source": {"title": "Python", "data_classification": classification},
            })
        return {"hits": {"total": {"value": len(hits)}, "hits": hits}}

    def close(self):
        self.closed = True


def test_global_search_pools_registered_targets_and_preserves_classification(monkeypatch):
    client = FakeClient()
    monkeypatch.setattr(search, "get_elasticsearch_client", lambda: client)
    monkeypatch.setattr(search, "list_registered_datasets", lambda: [
        {"dataset_id": "university_courses", "query_targets": [{"index": "courses_real", "classification": "real"}]},
        {"dataset_id": "job_postings", "query_targets": [{"index": "jobs_synthetic", "classification": "synthetic"}]},
    ])
    result = search.search_all_registered_elasticsearch("python", limit=5)
    assert result["status"] == "success"
    assert result["total_returned"] == 4
    assert {row["classification"] for row in result["results"]} == {"real", "synthetic"}
    assert {row["dataset_id"] for row in result["results"]} == {"university_courses", "job_postings", "unregistered_alias", "unaliased_index"}
    assert result["query_mode"] == "single_pooled_request"
    assert result["stale_registry_target_count"] == 0
    assert len(client.search_calls) == 1
    assert client.closed is True


def test_global_search_rejects_empty_query_and_invalid_limit():
    import pytest
    with pytest.raises(ValueError, match="must not be empty"):
        search.search_all_registered_elasticsearch(" ")
    with pytest.raises(ValueError, match="between 1 and 100"):
        search.search_all_registered_elasticsearch("python", limit=0)
