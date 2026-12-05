import pytest

from tools.dataset_registry import get_dataset_index, get_dataset_profile


class FakeIndices:
    def __init__(self):
        self.checked = []

    def exists(self, *, index):
        self.checked.append(index)
        return True


class FakeElasticsearch:
    def __init__(self):
        self.indices = FakeIndices()
        self.search_calls = []
        self.closed = False
        self.response = {"hits": {"hits": []}}

    def search(self, **kwargs):
        self.search_calls.append(kwargs)
        return self.response

    def count(self, **kwargs):
        self.search_calls.append(kwargs)
        return {"count": 0}

    def close(self):
        self.closed = True


def _classification_values(query):
    values = []
    if isinstance(query, dict):
        for key, value in query.items():
            if key == "data_classification":
                values.append(value)
            else:
                values.extend(_classification_values(value))
    elif isinstance(query, list):
        for item in query:
            values.extend(_classification_values(item))
    return values


def test_top_skill_gaps_requires_synthetic_alias_and_classification_filter(monkeypatch):
    import tools.analytics as analytics

    client = FakeElasticsearch()
    monkeypatch.setattr(analytics, "get_elasticsearch_client", lambda: client)

    result = analytics.get_top_skill_gaps(data_classification="synthetic")

    call = client.search_calls[0]
    assert call["index"] == get_dataset_index("skill_mapping", "synthetic")
    assert call["index"] != get_dataset_index("skill_mapping", "real")
    assert _classification_values(call["query"]) == ["synthetic"]
    assert call["size"] == 0
    assert call["aggs"]["top_skills"]["terms"]["field"] == "skill"
    assert call["aggs"]["top_skills"]["terms"]["order"] == [
        {"maximum_market_gap": "desc"},
        {"_key": "asc"},
    ]
    assert result["analysis"] == "top_skill_gaps"
    assert result["ranking_unit"] == "skill"
    assert result["ranking_metric"] == "maximum_market_gap_across_associated_courses"
    assert client.closed


def test_top_skill_gaps_returns_unique_skill_buckets_and_max_gap_witnesses(
    monkeypatch,
):
    import tools.analytics as analytics

    client = FakeElasticsearch()
    client.response = {
        "aggregations": {
            "top_skills": {
                "buckets": [
                    {
                        "key": "algorithms",
                        "maximum_market_gap": {"value": 4.41},
                        "representative_course": {
                            "hits": {
                                "hits": [{
                                    "_source": {
                                        "course_id": "SYN-IR-FUM-MSC-SW-C002",
                                        "course_name": "Advanced Algorithms",
                                        "course_coverage": 0.59,
                                        "market_demand": 5.0,
                                        "market_gap": 4.41,
                                    }
                                }]
                            }
                        },
                    },
                    {
                        "key": "databases",
                        "maximum_market_gap": {"value": 3.04},
                        "representative_course": {
                            "hits": {
                                "hits": [{
                                    "_source": {
                                        "course_id": "SYN-IR-SUT-MSC-SW-C020",
                                        "course_name": "Semantic Web",
                                        "course_coverage": 1.96,
                                        "market_demand": 5.0,
                                        "market_gap": 3.04,
                                    }
                                }]
                            }
                        },
                    },
                ]
            }
        }
    }
    monkeypatch.setattr(analytics, "get_elasticsearch_client", lambda: client)

    result = analytics.get_top_skill_gaps(
        limit=2,
        data_classification="synthetic",
    )

    assert [row["ranked_skill"] for row in result["results"]] == [
        "algorithms",
        "databases",
    ]
    assert len({row["ranked_skill"] for row in result["results"]}) == 2
    assert result["results"][0]["market_gap"] == 4.41
    assert result["results"][0]["associated_course_id"] == "SYN-IR-FUM-MSC-SW-C002"
    assert client.closed


def test_market_skill_analytics_use_classified_synthetic_targets(monkeypatch):
    import tools.analytics as analytics
    import tools.market_skills as market_skills

    top_client = FakeElasticsearch()
    top_client.response = {"aggregations": {"top_skills": {"buckets": []}}}
    monkeypatch.setattr(analytics, "get_elasticsearch_client", lambda: top_client)
    analytics.get_top_market_skills(data_classification="synthetic")
    top_call = top_client.search_calls[0]
    assert top_call["index"] == get_dataset_index("labor_market", "synthetic")
    assert _classification_values(top_call["query"]) == ["synthetic"]

    details_client = FakeElasticsearch()
    details_client.response = {"aggregations": {"skills": {"buckets": []}}}
    monkeypatch.setattr(
        market_skills,
        "get_elasticsearch_client",
        lambda: details_client,
    )
    market_skills.get_market_skill_details(
        ["Python"],
        data_classification="synthetic",
    )
    details_call = details_client.search_calls[0]
    assert details_call["index"] == get_dataset_index("labor_market", "synthetic")
    assert _classification_values(details_call["query"]) == ["synthetic"]


def test_top_skill_gaps_fails_closed_without_classification_or_synthetic_index(
    monkeypatch,
):
    import tools.analytics as analytics

    monkeypatch.setattr(
        analytics,
        "get_elasticsearch_client",
        lambda: pytest.fail("No client should be opened"),
    )
    with pytest.raises(ValueError, match="explicitly 'synthetic'"):
        analytics.get_top_skill_gaps()

    monkeypatch.setattr(
        analytics,
        "get_dataset_index",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            ValueError("synthetic index is unavailable")
        ),
    )
    with pytest.raises(ValueError, match="synthetic index is unavailable"):
        analytics.get_top_skill_gaps(data_classification="synthetic")


def test_generic_search_uses_classified_registered_indexes_and_filters(
    monkeypatch,
):
    import tools.search as search

    client = FakeElasticsearch()
    monkeypatch.setattr(search, "get_elasticsearch_client", lambda: client)

    search.search_elasticsearch(
        "synthetic lookup query",
        data_classification="synthetic",
    )

    expected_indexes = [
        get_dataset_index(dataset_id, "synthetic")
        for dataset_id in search.INDEX_FIELDS
        if not get_dataset_profile(dataset_id).get("supported_classifications")
        or "synthetic" in get_dataset_profile(dataset_id)["supported_classifications"]
    ]
    assert client.indices.checked == expected_indexes
    assert [call["index"] for call in client.search_calls] == expected_indexes
    assert all(
        _classification_values(call["query"]) == ["synthetic"]
        for call in client.search_calls
    )
    assert all(
        index != get_dataset_index(dataset_id, "real")
        for dataset_id, index in zip(search.INDEX_FIELDS, expected_indexes)
    )
    assert client.closed


def test_generic_search_rejects_missing_classification_before_connecting(
    monkeypatch,
):
    import tools.search as search

    monkeypatch.setattr(
        search,
        "get_elasticsearch_client",
        lambda: pytest.fail("No client should be opened"),
    )

    with pytest.raises(ValueError, match="explicitly"):
        search.search_elasticsearch("synthetic lookup query")


def test_generic_synthetic_search_fails_if_a_registered_index_is_missing(
    monkeypatch,
):
    import tools.search as search

    client = FakeElasticsearch()
    client.indices.exists = lambda *, index: False
    monkeypatch.setattr(search, "get_elasticsearch_client", lambda: client)

    result = search.search_elasticsearch(
        "synthetic lookup query",
        data_classification="synthetic",
    )

    assert "Registered synthetic index" in result
    assert client.search_calls == []


def test_course_identifier_search_checks_only_relevant_synthetic_indexes(
    monkeypatch,
):
    import json
    import tools.search as search

    client = FakeElasticsearch()
    monkeypatch.setattr(search, "get_elasticsearch_client", lambda: client)

    result = json.loads(search.search_elasticsearch(
        "SYN-IR-SUT-BSC-CE-C001",
        data_classification="synthetic",
    ))

    expected = [
        get_dataset_index(dataset_id, "synthetic")
        for dataset_id, fields in search.INDEX_FIELDS.items()
        if "course_id" in fields
        and (
            not get_dataset_profile(dataset_id).get("supported_classifications")
            or "synthetic" in get_dataset_profile(dataset_id)["supported_classifications"]
        )
    ]
    assert client.indices.checked == expected
    assert result["data_source"]["indexes"] == expected
    assert all(call["index"] in expected for call in client.search_calls)
    assert all(
        _classification_values(call["query"]) == ["synthetic"]
        for call in client.search_calls
    )


def test_short_course_identifier_fails_with_explicit_ambiguity(monkeypatch):
    import json
    import tools.search as search

    client = FakeElasticsearch()
    client.response = {
        "aggregations": {
            "course_candidates": {
                "buckets": [
                    {
                        "key": "SYN-IR-FUM-MSC-SW-C002",
                        "course_names": {"buckets": [{"key": "Advanced Algorithms"}]},
                    },
                    {
                        "key": "SYN-IR-SUT-BSC-CE-C002",
                        "course_names": {"buckets": [{"key": "Algorithm Design"}]},
                    },
                ]
            }
        }
    }
    monkeypatch.setattr(search, "get_elasticsearch_client", lambda: client)

    result = json.loads(search.search_elasticsearch(
        "C002",
        data_classification="synthetic",
    ))

    assert result["entity_resolution"]["status"] == "ambiguous"
    assert result["entity_resolution"]["requested_course_id"] == "C002"
    assert [item["course_id"] for item in result["entity_resolution"]["candidates"]] == [
        "SYN-IR-FUM-MSC-SW-C002",
        "SYN-IR-SUT-BSC-CE-C002",
    ]
    assert client.search_calls[0]["index"] == get_dataset_index(
        "university_courses", "synthetic"
    )
    assert _classification_values(client.search_calls[0]["query"]) == ["synthetic"]
    assert client.closed


def test_short_course_identifier_reports_no_data_without_guessing(monkeypatch):
    import json
    import tools.search as search

    client = FakeElasticsearch()
    client.response = {
        "aggregations": {"course_candidates": {"buckets": []}}
    }
    monkeypatch.setattr(search, "get_elasticsearch_client", lambda: client)

    result = json.loads(search.search_elasticsearch(
        "C999",
        data_classification="synthetic",
    ))

    assert result["entity_resolution"]["status"] == "not_found"
    assert result["entity_resolution"]["candidates"] == []
    assert result["results"] == []
    assert client.closed


def test_analytics_adapter_enforces_registered_target_and_classification():
    from tools.adapters.elasticsearch_adapter import (
        ElasticsearchAdapter,
        ElasticsearchAdapterError,
    )

    client = FakeElasticsearch()
    adapter = ElasticsearchAdapter(client=client)
    plan = {
        "plan_version": "1.0",
        "dataset": {
            "dataset_id": "skill_mapping",
            "index": get_dataset_index("skill_mapping", "synthetic"),
            "classification": "synthetic",
            "source_type": "elasticsearch",
            "schema_consistent": True,
        },
        "operation": "count",
        "filters": None,
    }

    adapter.execute(plan)

    call = client.search_calls[0]
    assert call["index"] == get_dataset_index("skill_mapping", "synthetic")
    assert _classification_values(call["query"]) == ["synthetic"]

    unsafe_plan = {
        **plan,
        "dataset": {
            **plan["dataset"],
            "index": get_dataset_index("skill_mapping", "real"),
        },
    }
    with pytest.raises(ElasticsearchAdapterError, match="does not match"):
        adapter.execute(unsafe_plan)
    assert len(client.search_calls) == 1


def test_synthetic_only_requests_cannot_use_unscoped_skill_evidence():
    from server import _skill_evidence

    with pytest.raises(ValueError, match="cannot serve synthetic-only"):
        _skill_evidence("synthetic-only: show FPGA skill indicators")
