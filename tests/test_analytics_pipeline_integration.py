from __future__ import annotations

from copy import deepcopy

import pytest

from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.analytics_engine.analytics_service import AnalyticsService
from tools.analytics_engine.models import (
    AnalyticsOperation,
    AnalyticsRequest,
    FilterCondition,
    FilterGroup,
    FilterLogic,
    FilterOperator,
    MetricFunction,
    MetricSpec,
    SortOrder,
    SortSpec,
)


DATASET_ID = "pipeline_fixture"

PROFILE = {
    "dataset_id": DATASET_ID,
    "index": "pipeline-fixture-index",
    "source_type": "elasticsearch",
    "fields": {
        "major": {"type": "keyword", "roles": ["group_by", "filter", "sort"]},
        "career_relevance": {"type": "float", "roles": ["metric", "filter", "sort"]},
        "employment_months": {"type": "integer", "roles": ["metric", "filter", "sort"]},
    },
}

ACTUAL_FIELDS = {
    "major": {
        "types": ["keyword"], "mapping_type": "keyword",
        "searchable": True, "aggregatable": True, "type_conflict": False,
    },
    "career_relevance": {
        "types": ["float"], "mapping_type": "float",
        "searchable": True, "aggregatable": True, "type_conflict": False,
    },
    "employment_months": {
        "types": ["integer"], "mapping_type": "integer",
        "searchable": True, "aggregatable": True, "type_conflict": False,
    },
}

SCHEMA = {
    "schema_consistent": True,
    "actual_fields": ACTUAL_FIELDS,
    "comparison": {},
}


class RecordingAdapter:
    def __init__(self, result):
        self.result = deepcopy(result)
        self.plans = []

    def execute(self, plan):
        self.plans.append(deepcopy(plan))
        return deepcopy(self.result)


@pytest.fixture
def pipeline_environment(monkeypatch):
    import tools.analytics_engine.field_resolver as field_resolver
    import tools.analytics_engine.query_validator as query_validator
    import tools.adapters.elasticsearch_adapter as elasticsearch_adapter

    monkeypatch.setattr(field_resolver, "get_dataset_profile", lambda dataset_id: deepcopy(PROFILE))
    monkeypatch.setattr(
        field_resolver,
        "get_dataset_index",
        lambda dataset_id, classification: "pipeline-fixture-index",
    )
    monkeypatch.setattr(
        field_resolver,
        "discover_dataset_schema",
        lambda dataset_id, **_kwargs: deepcopy(SCHEMA),
    )
    monkeypatch.setattr(query_validator, "get_dataset_profile", lambda dataset_id: deepcopy(PROFILE))
    monkeypatch.setattr(
        query_validator,
        "discover_dataset_schema",
        lambda dataset_id, **_kwargs: deepcopy(SCHEMA),
    )
    monkeypatch.setattr(
        elasticsearch_adapter,
        "get_dataset_index",
        lambda dataset_id, classification: "pipeline-fixture-index",
    )


def test_analytics_pipeline_executes_nested_filters_and_formats_aggregate(pipeline_environment):
    adapter = RecordingAdapter({
        "operation": "aggregate",
        "buckets": [{
            "key": {"major": "Computer Engineering"},
            "doc_count": 7,
            "metrics": {"avg_relevance": 4.4},
        }],
        "execution_time_ms": 3.5,
        "total_records": None,
        "warnings": [],
    })
    nested_filters = FilterGroup(
        logic=FilterLogic.AND,
        conditions=(
            FilterCondition("career_relevance", FilterOperator.GTE, 4),
            FilterGroup(
                logic=FilterLogic.OR,
                conditions=(
                    FilterCondition("employment_months", FilterOperator.GT, 6),
                    FilterCondition("major", FilterOperator.EQ, "Computer Engineering"),
                ),
            ),
        ),
    )
    request = AnalyticsRequest(
        dataset_id=DATASET_ID,
        operation=AnalyticsOperation.AGGREGATE,
        group_by=("major",),
        metrics=(
            MetricSpec(MetricFunction.AVG, "career_relevance", "avg_relevance"),
        ),
        filters=nested_filters,
        sort=(SortSpec("avg_relevance", SortOrder.DESC),),
        limit=25,
    )

    response = AnalyticsService(adapter=adapter).analyze(request)

    assert response["status"] == "success"
    assert response["dataset_id"] == DATASET_ID
    assert response["operation"] == "aggregate"
    assert response["result"]["buckets"] == [{
        "group": {"major": "Computer Engineering"},
        "metrics": {"avg_relevance": 4.4},
        "document_count": 7,
    }]
    assert response["metadata"]["returned_records"] == 1
    assert response["metadata"]["total_records"] is None
    assert adapter.plans[0]["filters"] == {
        "node_type": "group",
        "logic": "and",
        "children": [
            {
                "node_type": "condition",
                "field": {
                    "name": "career_relevance",
                    "profile_type": "float",
                    "actual_types": ["float"],
                    "mapping_type": "float",
                    "searchable": True,
                },
                "operator": "gte",
                "value": 4,
            },
            {
                "node_type": "group",
                "logic": "or",
                "children": [
                    {
                        "node_type": "condition",
                        "field": {
                            "name": "employment_months",
                            "profile_type": "integer",
                            "actual_types": ["integer"],
                            "mapping_type": "integer",
                            "searchable": True,
                        },
                        "operator": "gt",
                        "value": 6,
                    },
                    {
                        "node_type": "condition",
                        "field": {
                            "name": "major",
                            "profile_type": "keyword",
                            "actual_types": ["keyword"],
                            "mapping_type": "keyword",
                            "searchable": True,
                        },
                        "operator": "eq",
                        "value": "Computer Engineering",
                    },
                ],
            },
        ],
    }
    assert adapter.plans[0]["aggregation"]["metrics"][0]["alias"] == "avg_relevance"
    assert adapter.plans[0]["aggregation"]["sort"] == [{
        "target_type": "metric",
        "target": "avg_relevance",
        "order": "desc",
    }]


def test_aggregate_sort_resolves_group_by_field_before_building_plan(pipeline_environment):
    adapter = RecordingAdapter({
        "operation": "aggregate",
        "buckets": [],
        "execution_time_ms": 1,
        "total_records": 0,
        "warnings": [],
    })
    request = AnalyticsRequest(
        dataset_id=DATASET_ID,
        operation=AnalyticsOperation.AGGREGATE,
        group_by=("major",),
        metrics=(MetricSpec(MetricFunction.COUNT_DOCUMENTS, alias="document_count"),),
        sort=(SortSpec("major", SortOrder.ASC),),
        limit=10,
    )

    response = AnalyticsService(adapter=adapter).analyze(request)

    assert response["status"] == "success"
    assert adapter.plans[0]["aggregation"]["sort"] == [{
        "target_type": "group_field",
        "target": "major",
        "order": "asc",
    }]


def test_nested_group_metric_sort_uses_metric_at_each_bucket_level():
    adapter = ElasticsearchAdapter(client=object())
    aggregation = adapter._build_aggregations({
        "group_by": [
            {"name": "course_id"},
            {"name": "course_name"},
        ],
        "metrics": [{
            "function": "max",
            "field": {"name": "market_gap"},
            "alias": "max_market_gap",
        }],
        "sort": [{
            "target_type": "metric",
            "target": "max_market_gap",
            "order": "desc",
        }],
        "limit": 50,
    })

    root = aggregation["group_0"]
    assert root["terms"]["order"] == [{"max_market_gap": "desc"}]
    assert root["aggs"]["max_market_gap"] == {
        "max": {"field": "market_gap"},
    }

    child = root["aggs"]["group_1"]
    assert child["terms"]["order"] == [{"max_market_gap": "desc"}]
    assert child["aggs"]["max_market_gap"] == {
        "max": {"field": "market_gap"},
    }


def test_analytics_pipeline_count_preserves_exact_filtered_count(pipeline_environment):
    adapter = RecordingAdapter({
        "operation": "count",
        "count": 12,
        "execution_time_ms": 1,
        "warnings": [],
    })
    request = AnalyticsRequest(
        dataset_id=DATASET_ID,
        operation=AnalyticsOperation.COUNT,
        filters=FilterGroup(
            logic=FilterLogic.AND,
            conditions=(
                FilterCondition("career_relevance", FilterOperator.GTE, 4),
            ),
        ),
    )

    response = AnalyticsService(adapter=adapter).analyze(request)

    assert response["status"] == "success"
    assert response["result"] == {"count": 12}
    assert response["metadata"]["returned_records"] == 1
    assert response["metadata"]["total_records"] == 12
    assert adapter.plans[0]["operation"] == "count"
    assert adapter.plans[0]["filters"]["children"][0]["value"] == 4


def test_analytics_pipeline_select_preserves_records_sort_and_totals(pipeline_environment):
    records = [
        {"major": "Computer Engineering", "career_relevance": 4.7},
        {"major": "Computer Engineering", "career_relevance": 4.2},
    ]
    adapter = RecordingAdapter({
        "operation": "select",
        "records": records,
        "returned_records": 2,
        "total_records": 9,
        "execution_time_ms": 2,
        "warnings": [],
    })
    request = AnalyticsRequest(
        dataset_id=DATASET_ID,
        operation=AnalyticsOperation.SELECT,
        filters=FilterGroup(
            logic=FilterLogic.AND,
            conditions=(
                FilterCondition("career_relevance", FilterOperator.GTE, 4),
            ),
        ),
        sort=(SortSpec("career_relevance", SortOrder.DESC),),
        limit=2,
    )

    response = AnalyticsService(adapter=adapter).analyze(request)

    assert response["status"] == "success"
    assert response["result"] == records
    assert response["metadata"]["returned_records"] == 2
    assert response["metadata"]["total_records"] == 9
    assert adapter.plans[0]["sort"] == [{
        "field": "career_relevance",
        "order": "desc",
    }]
    assert adapter.plans[0]["limit"] == 2


def test_analytics_pipeline_rejects_profile_schema_drift_before_adapter_execution(
    pipeline_environment, monkeypatch
):
    import tools.analytics_engine.field_resolver as field_resolver
    import tools.analytics_engine.query_validator as query_validator

    inconsistent_schema = deepcopy(SCHEMA)
    inconsistent_schema["schema_consistent"] = False
    monkeypatch.setattr(
        field_resolver, "discover_dataset_schema",
        lambda dataset_id, **_kwargs: deepcopy(inconsistent_schema),
    )
    monkeypatch.setattr(
        query_validator, "discover_dataset_schema",
        lambda dataset_id, **_kwargs: deepcopy(inconsistent_schema),
    )
    adapter = RecordingAdapter({
        "operation": "count", "count": 0,
        "execution_time_ms": 0, "warnings": [],
    })
    request = AnalyticsRequest(
        dataset_id=DATASET_ID,
        operation=AnalyticsOperation.COUNT,
    )

    with pytest.raises(Exception, match="inconsistent"):
        AnalyticsService(adapter=adapter).analyze(request)

    assert adapter.plans == []


class FakeElasticsearchClient:
    def __init__(self, *, search_response=None, count_response=None):
        self.search_response = deepcopy(search_response or {})
        self.count_response = deepcopy(count_response or {"count": 0})
        self.search_calls = []
        self.count_calls = []

    def search(self, **kwargs):
        self.search_calls.append(deepcopy(kwargs))
        return deepcopy(self.search_response)

    def count(self, **kwargs):
        self.count_calls.append(deepcopy(kwargs))
        return deepcopy(self.count_response)


def test_real_elasticsearch_adapter_translates_nested_aggregate_plan_and_normalizes_response(
    pipeline_environment,
):
    from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter

    client = FakeElasticsearchClient(search_response={
        "aggregations": {
            "group_0": {
                "buckets": [{
                    "key": "Computer Engineering",
                    "doc_count": 7,
                    "avg_relevance": {"value": 4.4},
                }],
                "sum_other_doc_count": 0,
            },
        },
        "_shards": {"failed": 0},
    })
    request = AnalyticsRequest(
        dataset_id=DATASET_ID,
        operation=AnalyticsOperation.AGGREGATE,
        group_by=("major",),
        metrics=(MetricSpec(MetricFunction.AVG, "career_relevance", "avg_relevance"),),
        filters=FilterGroup(
            logic=FilterLogic.AND,
            conditions=(
                FilterCondition("career_relevance", FilterOperator.GTE, 4),
                FilterGroup(
                    logic=FilterLogic.OR,
                    conditions=(
                        FilterCondition("employment_months", FilterOperator.GT, 6),
                        FilterCondition("major", FilterOperator.EQ, "Computer Engineering"),
                    ),
                ),
            ),
        ),
        sort=(SortSpec("avg_relevance", SortOrder.DESC),),
        limit=25,
    )

    response = AnalyticsService(
        adapter=ElasticsearchAdapter(client=client),
    ).analyze(request)

    assert response["status"] == "success"
    assert response["result"]["buckets"][0]["group"] == {
        "major": "Computer Engineering",
    }
    assert response["result"]["buckets"][0]["metrics"] == {
        "avg_relevance": 4.4,
    }
    assert response["result"]["buckets"][0]["document_count"] == 7

    call = client.search_calls[0]
    assert call["index"] == "pipeline-fixture-index"
    assert call["size"] == 0
    assert call["query"] == {
        "bool": {
            "filter": [
                {"term": {"data_classification": "synthetic"}},
                {
                    "bool": {
                        "filter": [
                            {"range": {"career_relevance": {"gte": 4}}},
                            {
                                "bool": {
                                    "should": [
                                        {"range": {"employment_months": {"gt": 6}}},
                                        {"term": {"major": "Computer Engineering"}},
                                    ],
                                    "minimum_should_match": 1,
                                },
                            },
                        ],
                    },
                },
            ],
        },
    }
    assert call["aggs"]["group_0"]["terms"]["field"] == "major"
    assert call["aggs"]["group_0"]["terms"]["size"] == 25
    assert call["aggs"]["group_0"]["terms"]["order"] == [
        {"avg_relevance": "desc"},
    ]
    assert call["aggs"]["group_0"]["aggs"]["avg_relevance"] == {
        "avg": {"field": "career_relevance"},
    }


def test_real_elasticsearch_adapter_count_uses_filtered_count_api(pipeline_environment):
    from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter

    client = FakeElasticsearchClient(count_response={"count": 12})
    request = AnalyticsRequest(
        dataset_id=DATASET_ID,
        operation=AnalyticsOperation.COUNT,
        filters=FilterGroup(
            logic=FilterLogic.AND,
            conditions=(
                FilterCondition("career_relevance", FilterOperator.GTE, 4),
            ),
        ),
    )

    response = AnalyticsService(
        adapter=ElasticsearchAdapter(client=client),
    ).analyze(request)

    assert response["result"] == {"count": 12}
    assert response["metadata"]["total_records"] == 12
    assert client.count_calls == [{
        "index": "pipeline-fixture-index",
        "query": {
            "bool": {
                "filter": [
                    {"term": {"data_classification": "synthetic"}},
                    {
                        "bool": {
                            "filter": [
                                {"range": {"career_relevance": {"gte": 4}}},
                            ],
                        },
                    },
                ],
            },
        },
    }]
    assert client.search_calls == []


def test_real_elasticsearch_adapter_select_preserves_hit_totals_and_sort(pipeline_environment):
    from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter

    records = [
        {"major": "Computer Engineering", "career_relevance": 4.7},
        {"major": "Computer Engineering", "career_relevance": 4.2},
    ]
    client = FakeElasticsearchClient(search_response={
        "hits": {
            "total": {"value": 9, "relation": "eq"},
            "hits": [{"_source": record} for record in records],
        },
        "_shards": {"failed": 0},
        "timed_out": False,
    })
    request = AnalyticsRequest(
        dataset_id=DATASET_ID,
        operation=AnalyticsOperation.SELECT,
        filters=FilterGroup(
            logic=FilterLogic.AND,
            conditions=(
                FilterCondition("career_relevance", FilterOperator.GTE, 4),
            ),
        ),
        sort=(SortSpec("career_relevance", SortOrder.DESC),),
        limit=2,
    )

    response = AnalyticsService(
        adapter=ElasticsearchAdapter(client=client),
    ).analyze(request)

    assert response["result"] == records
    assert response["metadata"]["returned_records"] == 2
    assert response["metadata"]["total_records"] == 9
    assert client.search_calls[0]["sort"] == [{
        "career_relevance": {"order": "desc"},
    }]
    assert client.search_calls[0]["size"] == 2


def test_scalar_aggregate_executes_without_group_by(pipeline_environment):
    from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter

    client = FakeElasticsearchClient(search_response={
        "hits": {"total": {"value": 30, "relation": "eq"}},
        "aggregations": {"average_employment_months": {"value": 6.93}},
        "_shards": {"failed": 0},
        "timed_out": False,
    })
    request = AnalyticsRequest(
        dataset_id=DATASET_ID,
        operation=AnalyticsOperation.AGGREGATE,
        group_by=(),
        metrics=(
            MetricSpec(MetricFunction.COUNT_DOCUMENTS, alias="graduate_count"),
            MetricSpec(MetricFunction.AVG, "employment_months", "average_employment_months"),
        ),
        limit=1,
    )
    response = AnalyticsService(adapter=ElasticsearchAdapter(client=client)).analyze(request)
    assert response["status"] == "success"
    assert response["result"]["buckets"] == [{
        "group": {},
        "metrics": {"graduate_count": 30, "average_employment_months": 6.93},
        "document_count": 30,
    }]
    assert client.search_calls[0]["track_total_hits"] is True
    assert client.search_calls[0]["aggs"] == {
        "average_employment_months": {"avg": {"field": "employment_months"}}
    }


def test_analytics_request_enforces_engine_resource_limits():
    from tools.analytics_engine.models import AnalyticsModelError

    with pytest.raises(AnalyticsModelError, match="between 1 and 1000"):
        AnalyticsRequest(
            dataset_id=DATASET_ID,
            operation=AnalyticsOperation.SELECT,
            limit=1001,
        )

    with pytest.raises(AnalyticsModelError, match="At most 3 group_by"):
        AnalyticsRequest(
            dataset_id=DATASET_ID,
            operation=AnalyticsOperation.AGGREGATE,
            group_by=("major", "major_2", "major_3", "major_4"),
            metrics=(MetricSpec(MetricFunction.COUNT_DOCUMENTS, alias="documents"),),
        )

    with pytest.raises(AnalyticsModelError, match="Metric alias"):
        MetricSpec(MetricFunction.COUNT_DOCUMENTS, alias="Bad Alias")



def test_real_elasticsearch_adapter_preserves_bad_request_body_and_aggregation_dsl(
    pipeline_environment,
):
    from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
    from tools.analytics_engine.analytics_service import AnalyticsServiceError

    class BadRequestError(Exception):
        def __init__(self):
            super().__init__("Bad Request")
            self.meta = type("Meta", (), {"status": 400})()
            self.body = {"error": {"type": "search_phase_execution_exception",
                                   "reason": "fielddata disabled"}, "status": 400}

    class RejectingClient(FakeElasticsearchClient):
        def search(self, **kwargs):
            self.search_calls.append(deepcopy(kwargs))
            raise BadRequestError()

    request = AnalyticsRequest(
        dataset_id=DATASET_ID,
        operation=AnalyticsOperation.AGGREGATE,
        group_by=("major",),
        metrics=(MetricSpec(MetricFunction.AVG, "career_relevance", "avg_relevance"),),
        sort=(SortSpec("avg_relevance", SortOrder.DESC),),
        limit=10,
    )
    with pytest.raises(AnalyticsServiceError) as captured:
        AnalyticsService(adapter=ElasticsearchAdapter(client=RejectingClient())).analyze(request)

    details = captured.value.details
    assert details["request"]["index"] == "pipeline-fixture-index"
    assert details["request"]["query"] == {
        "bool": {
            "filter": [
                {"term": {"data_classification": "synthetic"}},
                {"match_all": {}},
            ]
        }
    }
    assert details["request"]["aggregations"]["group_0"]["terms"]["field"] == "major"
    assert details["backend_exception"]["status_code"] == 400
    assert details["backend_exception"]["body"]["error"]["reason"] == "fielddata disabled"

def test_count_documents_sort_uses_bucket_count_for_nested_course_groups():
    from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter

    adapter = ElasticsearchAdapter(client=FakeElasticsearchClient())
    aggregation_plan = {
        "dataset_id": DATASET_ID,
        "group_by": [
            {"name": "course_id"},
            {"name": "course_name"},
        ],
        "metrics": [
            {"function": "count_documents", "field": None, "alias": "relationship_records"},
        ],
        "sort": [
            {"target_type": "metric", "target": "relationship_records", "order": "desc"},
        ],
        "limit": 1000,
        "options": {},
    }

    dsl = adapter._build_aggregations(aggregation_plan)
    root_terms = dsl["group_0"]["terms"]
    nested_terms = dsl["group_0"]["aggs"]["group_1"]["terms"]

    assert root_terms["order"] == [{"_count": "desc"}]
    assert "order" not in nested_terms
    assert "relationship_records" not in dsl["group_0"]["aggs"]["group_1"].get("aggs", {})


def test_count_documents_sort_uses_bucket_count_for_single_group():
    from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter

    adapter = ElasticsearchAdapter(client=FakeElasticsearchClient())
    aggregation_plan = {
        "dataset_id": DATASET_ID,
        "group_by": [{"name": "course_id"}],
        "metrics": [
            {"function": "count_documents", "field": None, "alias": "relationship_records"},
        ],
        "sort": [
            {"target_type": "metric", "target": "relationship_records", "order": "desc"},
        ],
        "limit": 1000,
        "options": {},
    }

    dsl = adapter._build_aggregations(aggregation_plan)
    assert dsl["group_0"]["terms"]["order"] == [{"_count": "desc"}]




def test_keyword_group_by_includes_documents_missing_the_group_value():
    from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter

    adapter = ElasticsearchAdapter(client=FakeElasticsearchClient())
    aggregation_plan = {
        "dataset_id": DATASET_ID,
        "group_by": [{"name": "job_field", "mapping_type": "keyword"}],
        "metrics": [
            {"function": "count_documents", "field": None, "alias": "record_count"},
        ],
        "sort": [],
        "limit": 100,
        "options": {},
    }

    dsl = adapter._build_aggregations(aggregation_plan)

    assert dsl["group_0"]["terms"]["missing"] == "__NEXUSOPS_MISSING_GROUP__"


class FakeBadRequestError(Exception):
    def __init__(self):
        super().__init__("search_phase_execution_exception: fielddata disabled")
        self.status_code = 400
        self.body = {
            "error": {
                "type": "search_phase_execution_exception",
                "reason": "Fielddata is disabled on [major] in [pipeline-fixture-index]",
                "root_cause": [{
                    "type": "illegal_argument_exception",
                    "reason": "Fielddata is disabled on [major] in [pipeline-fixture-index]",
                }],
            },
            "status": 400,
        }


def test_elasticsearch_bad_request_preserves_backend_body_and_query_details(
    pipeline_environment,
):
    from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter

    class FailingElasticsearchClient(FakeElasticsearchClient):
        def search(self, **kwargs):
            self.search_calls.append(deepcopy(kwargs))
            raise FakeBadRequestError()

    client = FailingElasticsearchClient()
    request = AnalyticsRequest(
        dataset_id=DATASET_ID,
        operation=AnalyticsOperation.AGGREGATE,
        group_by=("major",),
        metrics=(
            MetricSpec(MetricFunction.AVG, "career_relevance", "avg_relevance"),
        ),
        limit=10,
    )

    with pytest.raises(Exception) as captured:
        AnalyticsService(
            adapter=ElasticsearchAdapter(client=client),
        ).analyze(request)

    error = captured.value
    assert error.__class__.__name__ == "AnalyticsServiceError"
    assert error.details["request"]["index"] == "pipeline-fixture-index"
    assert error.details["request"]["operation"] == "aggregate"
    assert error.details["request"]["query"] == {
        "bool": {
            "filter": [
                {"term": {"data_classification": "synthetic"}},
                {"match_all": {}},
            ]
        }
    }
    assert error.details["request"]["aggregation_plan"]["group_by"][0]["name"] == "major"
    assert error.details["elasticsearch"]["exception_type"] == "FakeBadRequestError"
    assert error.details["elasticsearch"]["status_code"] == 400
    assert error.details["elasticsearch"]["body"]["error"]["type"] == "search_phase_execution_exception"
    assert client.search_calls[0]["index"] == "pipeline-fixture-index"
