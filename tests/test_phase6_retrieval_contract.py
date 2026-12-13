import pytest

from tools.analytics_engine.models import FilterCondition, FilterGroup, FilterLogic, FilterOperator
from tools.dataset_registry import resolve_scope
from tools.retrieval_contract import RetrievalRequest, RetrievalRequestError, prepare_retrieval


CATALOG = "national_curriculum_catalog"
POSTINGS = "job_postings_synthetic_iran_ce"


@pytest.mark.parametrize("query, normalized", [
    ("computer architecture", None),
    ("FPGA معماری", None),
    ("FPGA معماري‌كامپيوتر", "FPGA معماری کامپیوتر"),
])
def test_text_uses_only_analyzed_fields_and_preserves_provenance(query, normalized):
    prepared = prepare_retrieval(RetrievalRequest(CATALOG, query, fields=("course_id",), limit=7))
    assert prepared.alias == resolve_scope(dataset_id=CATALOG)[0]
    assert prepared.classification == "real"
    assert prepared.selection.limit == 7
    assert {"course_id", "source_document", "source_url", "source_document_sha256",
            "collection_batch"} <= set(prepared.selection.fields)
    clauses = prepared.text_query["dis_max"]["queries"] if normalized else [prepared.text_query]
    assert [clause["multi_match"]["query"] for clause in clauses] == (
        [query, normalized] if normalized else [query]
    )
    assert all(clause["multi_match"]["fields"] == ["syllabus_text_fa"] for clause in clauses)


def test_structured_lookup_preserves_filters_and_classification():
    filters = (FilterGroup(FilterLogic.AND, (
        FilterCondition("skills", FilterOperator.IN, ["python"]),
        FilterCondition("published_at", FilterOperator.GTE, "2024-01-01"),
    )),)
    prepared = prepare_retrieval(RetrievalRequest(POSTINGS, filters=filters))
    assert prepared.selection.filters == filters
    assert prepared.classification == "synthetic"
    assert prepared.alias == resolve_scope(dataset_id=POSTINGS)[0]
    assert prepared.text_query is None


@pytest.mark.parametrize("args, code", [
    ({"query": ""}, "invalid_request"),
    ({"query": "   "}, "invalid_request"),
    ({"query": "a" * 501}, "invalid_request"),
    ({"query": None}, "invalid_request"),
    ({"limit": 101}, "invalid_request"),
    ({"limit": True}, "invalid_request"),
    ({"dataset": "*"}, "unauthorized_scope"),
    ({"dataset": "labor_market"}, "unauthorized_scope"),
    ({"dataset": "labor_market", "scope": "reference", "classification": "synthetic"}, "unauthorized_scope"),
    ({"dataset": "student_outcomes_synthetic_iran_ce"}, "unauthorized_scope"),
    ({"classification": "synthetic"}, "unauthorized_scope"),
    ({"fields": ("*",)}, "unsupported_field"),
    ({"fields": ("student_id",)}, "unsupported_field"),
    ({"dataset": POSTINGS}, "unsupported_field"),
    ({"record_type": "bogus"}, "unsupported_filter"),
    ({"filters": (FilterCondition("published_at", FilterOperator.GTE, "2024-02-30"),)}, "unsupported_filter"),
    ({"filters": (FilterGroup(FilterLogic.OR, (
        FilterCondition("data_classification", FilterOperator.EQ, "real"),
    )),)}, "unsupported_filter"),
])
def test_rejects_unsupported_or_invalid_requests(args, code):
    with pytest.raises(RetrievalRequestError) as error:
        prepare_retrieval(RetrievalRequest(**({"dataset": CATALOG, "query": "FPGA"} | args)))
    assert error.value.code == code
