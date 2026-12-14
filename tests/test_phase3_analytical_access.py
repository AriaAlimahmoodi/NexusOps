import pytest
from time import monotonic
from types import SimpleNamespace

from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.analytical_access import AnalyticalAccess, ReadBudget, ReadRequest
from tools.analytics_engine.models import FilterCondition, FilterOperator, MetricFunction, MetricSpec, SortSpec
from tools.dataset_registry import get_operational_alias
from tools.datasets.dynamic_contract_store import REGISTRY_INDEX, REGISTRY_MAPPING
from tools.persian_ui.market_chat import answer_scenario
from tools.relationship_access import RelationshipAccess, RelationshipRequest
from tools.semantic_relationships import CATALOG, EVIDENCE, OUTCOMES
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET


def term(field, value):
    return FilterCondition(field, FilterOperator.EQ, value)


def outcome(record_type, person_id, **values):
    return {"record_type": record_type, "person_id": person_id, "data_classification": "synthetic", **values}


def catalog(program_id, course_id):
    return {"record_type": "course_membership", "program_id": program_id, "course_id": course_id,
            "data_classification": "real"}


def witness(program_id, course_id, skill_id, review_status="approved"):
    return {"program_id": program_id, "course_id": course_id, "skill_id": skill_id,
            "review_status": review_status, "term_status": "explicit_textual_mention", "data_classification": "real"}


def matches(row, query):
    op, spec = next(iter(query.items()))
    if op == "bool":
        return (all(matches(row, sub) for sub in spec.get("filter", ()))
                and not any(matches(row, sub) for sub in spec.get("must_not", ()))
                and sum(matches(row, sub) for sub in spec.get("should", ())) >= spec.get("minimum_should_match", 0))
    if op == "exists":
        return row.get(spec["field"]) not in (None, [])
    if op == "match_all":
        return True
    key, wanted = next(iter(spec.items()))
    value = row.get(key)
    values = value if isinstance(value, list) else [value]
    if op == "term":
        return wanted in values
    if op == "terms":
        return any(item in wanted for item in values)
    assert op == "range"
    return value is not None and all({
        "gte": lambda: value >= limit, "lte": lambda: value <= limit,
        "lt": lambda: value < limit, "gt": lambda: value > limit,
    }[name]() for name, limit in wanted.items())


class Client:
    """Small in-process transport fixture. Queries use the real adapter translator."""

    def __init__(self, datasets=()):
        self.datasets = {get_operational_alias(key): rows for key, rows in dict(datasets).items()}
        self.calls = []
        self.pending = []
        self.indices = SimpleNamespace(get_mapping=self.mapping)

    def options(self, **options):
        assert options["max_retries"] == 0 and not options["retry_on_timeout"]
        assert 0 < options["request_timeout"] <= 8
        return self

    def mapping(self, *, index):
        self.calls.append({"index": index})
        return self.pending.pop(0)

    def get(self, *, index, id, seq_no_primary_term=False):
        self.calls.append({"get": index, "id": id})
        error = RuntimeError("not_found")
        error.meta = SimpleNamespace(status=404)
        error.error = "not_found"
        raise error

    def search(self, **params):
        self.calls.append(params)
        if self.pending:
            item = self.pending.pop(0)
            if isinstance(item, Exception):
                raise item
            return item
        assert params["allow_partial_search_results"] is False
        rows = [row for row in self.datasets[params["index"]] if matches(row, params["query"])]
        for ordering in reversed(params.get("sort", [])):
            if ordering == "_doc":
                continue
            field, direction = next(iter(ordering.items()))
            rows.sort(key=lambda row: (row.get(field) is None, row.get(field)), reverse=direction == "desc")
        page = rows[params.get("from_", 0):][:params["size"]]
        records = [dict((key, row[key]) for key in params["source"] if key in row) for row in page]
        result = {"hits": {"total": {"relation": "eq", "value": len(rows)},
                           "hits": [{"_source": row} for row in records]},
                  "_shards": {"failed": 0}, "timed_out": False}
        if "facets" in params.get("aggs", {}):
            result["aggregations"] = {"facets": {"buckets": {
                key: {"doc_count": sum(matches(row, condition) for row in rows)}
                for key, condition in params["aggs"]["facets"]["filters"]["filters"].items()
            }}}
        if "groups" in params.get("aggs", {}):
            comp = params["aggs"]["groups"]["composite"]
            keys = [next(iter(source)) for source in comp["sources"]]
            groups = {}
            for row in rows:
                key = tuple(row.get(name) for name in keys)
                groups[key] = groups.get(key, 0) + 1
            buckets = [{"key": dict(zip(keys, key)), "doc_count": count}
                       for key, count in sorted(groups.items(), key=lambda item: tuple(value or "" for value in item[0]))
                       if "after" not in comp or key > tuple(comp["after"][name] for name in keys)]
            page = buckets[:comp["size"]]
            result["aggregations"] = {"groups": {"buckets": page}}
            if page:
                result["aggregations"]["groups"]["after_key"] = page[-1]["key"]
        if params.get("aggs") and not result.get("aggregations"):
            result["aggregations"] = {}
            for name, spec in params["aggs"].items():
                operation, expression = next(iter(spec.items()))
                values = [row[expression["field"]] for row in rows if expression["field"] in row]
                value = len(values) if operation == "value_count" else sum(values)
                result["aggregations"][name] = {"value": value}
        return result


def read(client):
    return AnalyticalAccess(ElasticsearchAdapter(client))


@pytest.mark.parametrize("read_request", [
    {"operation": "count", "query": {"match_all": {}}},
    ReadRequest("*", "count"), ReadRequest("labor_market", "count"),
    ReadRequest("job_postings", "count", scope="reference"),
    ReadRequest(MARKET, "count", classification="real"), ReadRequest(MARKET, "delete"),
    ReadRequest(MARKET, "count", record_type="graduate_outcome"),
    ReadRequest(MARKET, "count", record_type=[]),
    ReadRequest(OUTCOMES, "count", filters=(term("record_type", "invented"),)),
    ReadRequest(MARKET, "count", filters=(term("data_classification", "real"),)),
    ReadRequest(MARKET, "count", filters=(term("skill_count", 2**31),)),
    ReadRequest(MARKET, "select", fields=("_source",)),
    ReadRequest(MARKET, "select", fields=("skills",), limit=501),
    ReadRequest(MARKET, "select", fields=("skills",), offset=5000),
    ReadRequest(MARKET, "count", filters=(FilterCondition("skill_count", FilterOperator.EQ, True),)),
    ReadRequest(MARKET, "count", filters=(FilterCondition("skills", FilterOperator.GT, "python"),)),
    ReadRequest(MARKET, "count", filters=(FilterCondition("published_at", FilterOperator.LT, "now-1d"),)),
    ReadRequest(MARKET, "count", filters=(FilterCondition("published_at", FilterOperator.LT, "2024-02-30"),)),
    ReadRequest(MARKET, "count", filters=(FilterCondition("published_at", FilterOperator.BETWEEN,
                                                        ["2024-02-01", "2024-01-01"]),)),
    ReadRequest(MARKET, "calendar", calendar=("published_at", "month", "2024-02-01", "2024-01-01")),
    ReadRequest(MARKET, "distinct", keys=("collection_batch", "skills")),
    ReadRequest(MARKET, "group", keys=("job_field",), after=(0,)),
    ReadRequest(MARKET, "aggregate", metrics=(MetricSpec(MetricFunction.CARDINALITY, "posting_id"),)),
])
def test_invalid_requests_stop_before_transport(read_request):
    client = Client()
    result = read(client).execute(read_request)
    assert result.status == "invalid" and not result.complete and result.requests == 0
    assert client.calls == []


def test_select_projection_count_and_composite_continuation():
    client = Client({CATALOG: [catalog("B", "X"), catalog("A", "X"), catalog("A", "Y")]})
    access = read(client)
    selected = access.execute(ReadRequest(CATALOG, "select", fields=("course_id",),
                                         sort=(SortSpec("program_id"),), limit=1))
    assert selected.data == {"total_documents": 3, "records": [{"course_id": "X"}], "next": 1}
    assert not selected.complete and selected.requests == 1
    assert "program_id" not in selected.data["records"][0]
    page = access.execute(ReadRequest(CATALOG, "distinct", keys=("program_id", "course_id"), limit=2))
    following = access.execute(ReadRequest(CATALOG, "distinct", keys=("program_id", "course_id"),
                                          limit=2, after=page.data["next"]))
    assert [bucket["key"] for bucket in page.data["buckets"] + following.data["buckets"]] == [
        ("A", "X"), ("A", "Y"), ("B", "X"),
    ]
    assert following.complete
    missing = access.execute(ReadRequest(CATALOG, "count", filters=(term("course_id", "missing"),)))
    assert missing.complete and missing.data["total_documents"] == 0


def test_numeric_missing_sum_is_not_zero():
    client = Client()
    client.pending.append({"hits": {"total": {"value": 2, "relation": "eq"}}, "_shards": {"failed": 0},
                           "aggregations": {"sum_skill_count": {"value": 0}, "_presence_0": {"value": 0}}})
    result = read(client).execute(ReadRequest(MARKET, "aggregate", metrics=(MetricSpec(MetricFunction.SUM, "skill_count"),)))
    assert result.complete and result.data["metrics"] == {"sum_skill_count": None}
    assert client.calls[0]["aggs"]["_presence_0"] == {"value_count": {"field": "skill_count"}}


@pytest.mark.parametrize(("events", "status", "code", "attempts"), [
    ([TimeoutError("secret"), TimeoutError("secret")], "failed", "timeout", 2),
    ([SimpleNamespace(status_code=401)], "forbidden", "authorization", 1),
    ([SimpleNamespace(status_code=404)], "unavailable", "unavailable", 1),
    ([SimpleNamespace(status_code=503), {"timed_out": True}], "partial", "partial", 2),
    ([{"_shards": {"failed": 1}}], "partial", "partial", 1),
    ([{"_shards": {"failed": 0}, "hits": {"total": {"relation": "gte"}}}], "partial", "partial", 1),
    ([{"_shards": {"failed": 0}, "hits": {}}], "failed", "backend", 1),
])
def test_fail_closed_and_retry_only_transient(events, status, code, attempts):
    class ResponseError(Exception):
        def __init__(self, status_code):
            self.status_code = status_code
            super().__init__("sensitive raw response")
    client = Client()
    client.pending.extend(ResponseError(item.status_code) if isinstance(item, SimpleNamespace) else item
                          for item in events)
    result = read(client).execute(ReadRequest(MARKET, "count"))
    assert (result.status, result.error["code"], result.requests) == (status, code, attempts)
    assert not result.data and not result.complete and "secret" not in str(result.error)
    assert len(client.calls) == attempts


def test_deadline_and_request_cap_make_no_transport_call():
    client = Client()
    access = read(client)
    for budget, code in ((ReadBudget(deadline=monotonic() - 1), "timeout"),
                         (ReadBudget(requests=60), "budget")):
        result = access._execute(ReadRequest(MARKET, "count"), budget, "trace")
        assert result.error["code"] == code
    assert client.calls == []


@pytest.fixture
def relationship_client():
    return Client({
        CATALOG: [catalog("A", "X"), catalog("A", "Y"), catalog("B", "X"), catalog("B", "Z")],
        EVIDENCE: [witness("A", "X", "python"), witness("A", "X", "python"),
                   witness("A", "X", "linux", "candidate"), witness("B", "X", "linux")],
        MARKET: [{"data_classification": "synthetic", "skills": ["python", "python programming", "linux"]},
                 {"data_classification": "synthetic", "skills": ["linux"]}],
        OUTCOMES: [
            outcome("academic_course_attempt", "p", record_id="a1", catalog_program_id="A", program_id="B", course_id="X"),
            outcome("academic_course_attempt", "p", record_id="a2", catalog_program_id="A", program_id="B", course_id="X"),
            outcome("academic_course_attempt", "p", record_id="a3", catalog_program_id="Z", program_id="A", course_id="X"),
            outcome("academic_course_attempt", "p", record_id="a4", course_id="X"),
            outcome("course_feedback", "p", record_id="f1", program_id="A", course_id="X", observed_on="2024-01-01", satisfaction_score=2),
            outcome("course_feedback", "p", record_id="f2", program_id="A", course_id="X", observed_on="2024-01-01", satisfaction_score=4),
            outcome("course_feedback", "p", record_id="f3", program_id="B", course_id="X", observed_on="2025-01-01", satisfaction_score=5),
            outcome("student_profile", "p", record_id="profile1"), outcome("student_profile", "q", record_id="profile2"),
            outcome("student_status", "p", record_id="s1", observed_on="2024-01-01", status="active"),
            outcome("student_status", "p", record_id="s2", observed_on="2024-01-01", status="graduated"),
            outcome("student_status", "p", record_id="s3", observed_on="2025-01-01", status="withdrawn"),
            outcome("academic_path", "p", record_id="e1", degree_episode_id="old"),
            outcome("academic_path", "p", record_id="e2", degree_episode_id="new", linked_prior_episode_id="old"),
            outcome("academic_path", "q", record_id="e3", degree_episode_id="old"),
            outcome("academic_component", "p", record_id="c1", degree_episode_id="old"),
            outcome("academic_component", "p", record_id="c2", degree_episode_id="new"),
            outcome("academic_component", "q", record_id="c3", degree_episode_id="old"),
        ],
    })


def test_course_witness_approval_and_distinct_documented_skills(relationship_client):
    engine = RelationshipAccess(read(relationship_client))
    result = engine.execute(RelationshipRequest("course_witness", filters=(term("program_id", "A"),)))
    assert result.complete and result.requests == 3 and result.diagnostics["unmatched"] == 1
    witness_row = result.data["rows"][0]
    assert witness_row["key"] == ("A", "X")
    assert len(witness_row["matches"]) == 2 and witness_row["documented_skills"] == ["python"]


def test_skill_comparison_independently_aggregates_each_side(relationship_client):
    engine = RelationshipAccess(read(relationship_client))
    result = engine.execute(RelationshipRequest("witness_market_skill", skills=("Python", "linux", "unknown")))
    assert result.complete and result.requests == 3
    assert [(row["documented_courses"], row["matching_postings"]) for row in result.data["rows"]] == [
        (1, 1), (1, 2), (0, 0),
    ]
    assert result.diagnostics == {"matched": 2, "unmatched": 1, "orphan_course_keys": 0,
                                  "orphan_witnesses": 0, "missing_witness_keys": 0}
    invalid = engine.execute(RelationshipRequest("witness_market_skill", skills=("python", "Python Programming")))
    assert invalid.status == "invalid" and invalid.requests == 0


def test_attempt_preserves_repeats_and_feedback_uses_latest_per_course(relationship_client):
    engine = RelationshipAccess(read(relationship_client))
    attempts = engine.execute(RelationshipRequest("attempt_catalog_course", fields=("record_id",)))
    assert attempts.complete and attempts.requests == 2
    assert attempts.diagnostics == {"matched": 2, "unmatched": 1, "missing": 1, "ambiguous": 0, "matched_records": 2}
    assert [row["record"]["record_id"] for row in attempts.data["rows"] if row["status"] == "matched"] == ["a1", "a2"]
    assert {row["matches"][0]["program_id"] for row in attempts.data["rows"] if row["matches"]} == {"A"}
    feedback = engine.execute(RelationshipRequest("feedback_catalog_course", as_of="2024-12-31"))
    assert feedback.complete
    assert [row["record"]["satisfaction_score"] for row in feedback.data["rows"]] == [4]


def test_profile_as_of_episode_components_and_prior_links(relationship_client):
    engine = RelationshipAccess(read(relationship_client))
    statuses = engine.execute(RelationshipRequest("profile_status_person", as_of="2024-12-31"))
    assert statuses.complete and statuses.diagnostics["unmatched"] == 1
    assert statuses.data["rows"][0]["matches"][0]["record_id"] == "s2"
    episodes = engine.execute(RelationshipRequest("episode_component", related_fields=("record_id",)))
    assert episodes.complete
    assert {r["key"]: r["matches"][0]["record_id"] for r in episodes.data["rows"]} == {
        ("p", "old"): "c1", ("p", "new"): "c2", ("q", "old"): "c3",
    }
    prior = engine.execute(RelationshipRequest("episode_prior_path", related_fields=("record_id",)))
    assert prior.complete and prior.diagnostics["missing"] == 2
    assert next(row for row in prior.data["rows"] if row["matches"])["matches"][0]["record_id"] == "e1"


def test_reject_cross_person_prior_and_duplicate_membership(relationship_client):
    engine = RelationshipAccess(read(relationship_client))
    outcomes = relationship_client.datasets[OUTCOMES]
    outcomes.append(outcome("academic_path", "wrong", record_id="e4", degree_episode_id="x", linked_prior_episode_id="old"))
    rejected = engine.execute(RelationshipRequest("episode_prior_path"))
    assert rejected.error["code"] == "invalid_prior_link" and rejected.diagnostics["unmatched"] == 1
    relationship_client.datasets[get_operational_alias(CATALOG)].append(catalog("A", "X"))
    ambiguous = engine.execute(RelationshipRequest("course_witness", limit=1))
    assert ambiguous.error["code"] == "ambiguous_key" and ambiguous.diagnostics["ambiguous"] == 1
    relationship_client.pending.append({REGISTRY_INDEX: {"mappings": REGISTRY_MAPPING}})
    assert engine.execute(RelationshipRequest("posting_to_student")).requests == 0


def test_batches_and_expansion_cap():
    courses = [catalog(f"P{i:02}", "X") for i in range(26)]
    client = Client({CATALOG: courses, EVIDENCE: [witness(c["program_id"], "X", "python") for c in courses]})
    engine = RelationshipAccess(read(client))
    result = engine.execute(RelationshipRequest("course_witness"))
    assert result.complete and result.requests == 5 and result.diagnostics["matched"] == 26
    client.datasets[get_operational_alias(EVIDENCE)] += [witness("P00", "X", "python")] * 500
    exceeded = engine.execute(RelationshipRequest("course_witness"))
    assert exceeded.error["code"] == "expansion_limit" and not exceeded.complete


def test_named_market_consumer_preserves_posting_share_denominators_and_shape(relationship_client):
    relationship_client.datasets[MARKET].append({"data_classification": "synthetic", "skills": []})
    all_postings = answer_scenario(relationship_client, "percent of postings with skill python")
    recorded = answer_scenario(relationship_client, "percent of postings with skill python among recorded skills")
    assert all_postings["evidence"]["percent"] == 33.33
    assert recorded["evidence"]["percent"] == 50
    assert recorded["evidence"]["denominator_scope"] == "postings_with_recorded_skills"
    assert len(relationship_client.calls) == 2


def test_explicit_reference_target_is_resolved_without_pooling():
    client = Client()
    client.datasets["job_postings_real"] = [{"posting_id": "j1", "data_classification": "real"}]
    client.pending.append(_reference_mapping())
    result = read(client).execute(ReadRequest("job_postings", "count", scope="reference", classification="real"))
    assert result.complete and result.data["total_documents"] == 1
    assert (result.source, result.scope, result.classification) == ("job_postings_real", "reference", "real")
    assert [call["index"] for call in client.calls] == ["job_postings_real"] * 2


def test_reject_malformed_and_self_referential_keys(relationship_client):
    relations = RelationshipAccess(read(relationship_client))
    rows = relationship_client.datasets[OUTCOMES]
    rows.append(outcome("academic_path", "p", record_id="loop", degree_episode_id="loop", linked_prior_episode_id="loop"))
    result = relations.execute(RelationshipRequest("episode_prior_path", filters=(term("record_id", "loop"),)))
    assert result.error["code"] == "invalid_prior_link" and result.diagnostics["ambiguous"] == 1
    rows.append(outcome("academic_course_attempt", "p", record_id="wrong", catalog_program_id=["A"], course_id="X"))
    result = relations.execute(RelationshipRequest("attempt_catalog_course", filters=(term("record_id", "wrong"),)))
    assert result.error["code"] == "malformed_key"


def test_components_can_resolve_paths_and_preserve_orphans(relationship_client):
    relationship_client.datasets[OUTCOMES].append(
        outcome("academic_component", "p", record_id="orphan", degree_episode_id="missing"),
    )
    engine = RelationshipAccess(read(relationship_client))
    result = engine.execute(RelationshipRequest("episode_component", anchor="right", fields=("record_id",)))
    assert result.complete and result.requests == 2
    assert result.diagnostics["matched"] == 3 and result.diagnostics["unmatched"] == 1
    orphan = next(row for row in result.data["rows"] if row["record"]["record_id"] == "orphan")
    assert orphan["status"] == "unmatched" and orphan["matches"] == []
    assert engine.execute(RelationshipRequest("course_witness", anchor="right")).requests == 0

def _reference_mapping(**attributes):
    return {"backing": {"mappings": {"properties": {"data_classification": {"type": "keyword", **attributes}}}}}


@pytest.mark.parametrize("classification", ["real", "synthetic"])
@pytest.mark.parametrize("operation", ["count", "select", "counts", "group", "aggregate"])
def test_reference_mixed_and_missing_classes_are_excluded(classification, operation):
    from tools.analytics_engine.models import FilterGroup, FilterLogic
    client = Client()
    client.datasets[f"job_postings_{classification}"] = [
        {"data_classification": "real", "posting_id": "a", "job_field": "x", "skill_count": 2},
        {"data_classification": "synthetic", "posting_id": "b", "job_field": "x", "skill_count": 3},
        {"posting_id": "c", "job_field": "x", "skill_count": 99},
    ]
    client.pending.append(_reference_mapping())
    nested = FilterGroup(FilterLogic.OR, (
        term("job_field", "x"), FilterCondition("data_classification", FilterOperator.NOT_EXISTS),
    ))
    options = {
        "select": {"fields": ("posting_id",)}, "counts": {"facets": (("x", term("job_field", "x")),)},
        "group": {"keys": ("job_field",)}, "aggregate": {"metrics": (MetricSpec(MetricFunction.SUM, "skill_count"),)},
    }.get(operation, {})
    result = read(client).execute(ReadRequest("job_postings", operation, scope="reference",
                                             classification=classification, filters=(nested,), **options))
    assert result.complete and result.data["total_documents"] == 1
    if operation == "select":
        assert result.data["records"] == [{"posting_id": {"real": "a", "synthetic": "b"}[classification]}]
    if operation == "counts":
        assert result.data["counts"] == {"x": 1}
    if operation == "group":
        assert result.data["buckets"][0]["documents"] == 1
    if operation == "aggregate":
        assert result.data["metrics"] == {"sum_skill_count": {"real": 2, "synthetic": 3}[classification]}


@pytest.mark.parametrize("mapping", [_reference_mapping(null_value="real"), _reference_mapping(index=False),
                                    {"backing": {"mappings": {"properties": {}}}}])
def test_unsafe_reference_mapping_rejected_before_data_search(mapping):
    client = Client()
    client.pending.append(mapping)
    result = read(client).execute(ReadRequest("job_postings", "count", scope="reference", classification="real"))
    assert result.error["code"] == "schema" and result.requests == 1 and not result.complete
    assert client.calls == [{"index": "job_postings_real"}]


def test_catalog_skill_validation_excludes_orphans_and_missing_keys(relationship_client):
    more = relationship_client.datasets[get_operational_alias(EVIDENCE)]
    more.extend([witness("B", "X", "python"), witness("A", "Z", "python"), witness(None, "X", "python")])
    result = RelationshipAccess(read(relationship_client)).execute(
        RelationshipRequest("witness_market_skill", skills=("python",)),
    )
    row, = result.data["rows"]
    assert row["documented_course_keys"] == [("A", "X"), ("B", "X")]
    assert row["matching_postings"] == 1
    assert result.diagnostics["orphan_course_keys"] == result.diagnostics["orphan_witnesses"] == 1
    assert result.diagnostics["missing_witness_keys"] == 1


def test_catalog_skill_validation_fails_closed_on_ambiguity_and_budget(monkeypatch, relationship_client):
    engine = RelationshipAccess(read(relationship_client))
    request = RelationshipRequest("witness_market_skill", skills=("python",))
    catalog_rows = relationship_client.datasets[get_operational_alias(CATALOG)]
    catalog_rows.append(catalog("A", "X"))
    assert engine.execute(request).error["code"] == "ambiguous_key"
    catalog_rows.pop()
    monkeypatch.setattr("tools.analytical_access.MAX_REQUESTS", 1)
    blocked = engine.execute(request)
    assert blocked.error["code"] == "budget" and blocked.requests == 1 and blocked.data == {}

def test_operational_classification_cannot_be_bypassed_by_nested_missing_match():
    from tools.analytics_engine.models import FilterGroup, FilterLogic
    client = Client({MARKET: [
        {"data_classification": "synthetic", "skills": ["python"]},
        {"data_classification": "real", "skills": ["python"]},
        {"skills": ["python"]},
    ]})
    nested = FilterGroup(FilterLogic.OR, (
        term("skills", "python"), FilterCondition("data_classification", FilterOperator.NOT_EXISTS),
    ))
    result = read(client).execute(ReadRequest(MARKET, "count", filters=(nested,)))
    assert result.complete and result.data["total_documents"] == 1


def test_reference_discovery_inspects_fields_even_without_classification_mapping():
    from tools.dataset_registry import get_dataset_profile, get_dataset_query_fields
    fields = get_dataset_query_fields(get_dataset_profile("job_postings"), "real")
    client = Client()
    client.pending.append({"backing": {"mappings": {"properties": {
        name: {"type": definition["type"]} for name, definition in fields.items()
    }}}})
    result = read(client).execute(ReadRequest("job_postings", "discover", scope="reference", classification="real"))
    assert result.complete and result.requests == 1
    assert "data_classification" not in result.data["properties"]
    assert client.calls == [{"index": "job_postings_real"}]
