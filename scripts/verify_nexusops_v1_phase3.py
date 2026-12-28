"""Read-only Phase 3 acceptance against the five existing operational aliases."""

import argparse
from base64 import b64encode
from contextlib import contextmanager
import json
from subprocess import PIPE, Popen, TimeoutExpired
from time import perf_counter
from types import SimpleNamespace

from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.analytical_access import AnalyticalAccess, ReadRequest
from tools.analytics_engine.models import FilterCondition, FilterOperator, MetricFunction, MetricSpec, SortSpec
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.relationship_access import RelationshipAccess, RelationshipRequest
from tools.semantic_relationships import CATALOG, EVIDENCE, OUTCOMES, RULES


# One stdin/stdout process in the existing MCP container, with the runtime's
# installed client, configured identity and TLS. No listener or files are created.
_WORKER = """
import json, sys
from config import get_serving_elasticsearch_client
with get_serving_elasticsearch_client() as es:
    for line in sys.stdin:
        entry, options, params = json.loads(line)
        client = es.options(**options) if options else es
        try:
            if entry == "mapping":
                reply = client.indices.get_mapping(**params)
            elif entry == "alias":
                reply = client.indices.get_alias(**params)
            elif entry == "search":
                reply = client.search(**params)
            elif entry == "scroll":
                reply = client.scroll(**params)
            elif entry == "clear_scroll":
                reply = client.clear_scroll(**params)
            else:
                raise ValueError("Read command required.")
            result = {"body": reply.body}
        except Exception as exc:
            result = {"error": getattr(exc, "status_code", None)}
        print(json.dumps(result, ensure_ascii=True), flush=True)
"""

# Transient exact-source mode executes the current checkout's serving wrapper
# in the existing reader container. It writes no files and starts no service.
_EXACT_SOURCE_WORKER = """
import base64, json, sys, types
sources = json.loads(base64.b64decode("__SOURCE_B64__"))
for name in ("tools.runtime.elasticsearch_hosts", "tools.retained_sources"):
    module = types.ModuleType(name)
    module.__package__ = name.rpartition(".")[0]
    sys.modules[name] = module
    exec(compile(sources[name], "<nexusops-exact-source>", "exec"), module.__dict__)
namespace = {"__name__": "nexusops_exact_runtime_config"}
exec(compile(sources["phase6f_config"], "<nexusops-exact-source>", "exec"), namespace)
with namespace["get_serving_elasticsearch_client"]() as es:
    for line in sys.stdin:
        entry, options, params = json.loads(line)
        client = es.options(**options) if options else es
        try:
            if entry == "alias":
                reply = client.indices.get_alias(**params)
            elif entry == "mapping":
                reply = client.indices.get_mapping(**params)
            elif entry == "search":
                reply = client.search(**params)
            elif entry == "scroll":
                reply = client.scroll(**params)
            elif entry == "clear_scroll":
                reply = client.clear_scroll(**params)
            else:
                raise ValueError("Read command required.")
            result = {"body": reply.body}
        except Exception as exc:
            result = {"error": getattr(exc, "status_code", None)}
        print(json.dumps(result), flush=True)
"""


class RemoteReadError(RuntimeError):
    def __init__(self, status_code):
        self.status_code = status_code


class ContainerReader:
    def __init__(self, process, options=None):
        self.process, self.transport_options = process, options or {}
        self.indices = SimpleNamespace(
            get_mapping=lambda **params: self._call("mapping", params),
            get_alias=lambda **params: self._call("alias", params),
        )

    def options(self, **options):
        return ContainerReader(self.process, options)

    def search(self, **params):
        return self._call("search", params)

    def scroll(self, **params):
        return self._call("scroll", params)

    def clear_scroll(self, **params):
        return self._call("clear_scroll", params)

    def _call(self, operation, params):
        self.process.stdin.write(json.dumps([operation, self.transport_options, params]) + "\n")
        self.process.stdin.flush()
        line = self.process.stdout.readline()
        if not line:
            raise RuntimeError("The existing reader did not return a response.")
        response = json.loads(line)
        if "error" in response:
            raise RemoteReadError(response["error"])
        return response["body"]


@contextmanager
def _reader(container, *, exact_source_root=None):
    if not container:
        from config import get_serving_elasticsearch_client
        with get_serving_elasticsearch_client() as client:
            yield client
        return
    worker = _WORKER
    if exact_source_root is not None:
        from pathlib import Path
        root = Path(exact_source_root)
        paths = {
            "tools.runtime.elasticsearch_hosts": root / "tools/runtime/elasticsearch_hosts.py",
            "tools.retained_sources": root / "tools/retained_sources.py",
            "phase6f_config": root / "tools/runtime/config.py",
        }
        sources = {name: path.read_text(encoding="utf-8") for name, path in paths.items()}
        encoded_sources = b64encode(json.dumps(sources).encode()).decode()
        worker = _EXACT_SOURCE_WORKER.replace("__SOURCE_B64__", encoded_sources)
    code = "exec(__import__('base64').b64decode('" + b64encode(worker.encode()).decode() + "'))"
    with Popen(["docker", "exec", "-i", container, "python", "-u", "-c", code],
               stdin=PIPE, stdout=PIPE, encoding="utf-8") as process:
        try:
            yield ContainerReader(process)
        finally:
            if process.stdin is not None:
                process.stdin.close()
            try:
                process.wait(timeout=10)
            except TimeoutExpired:
                process.kill()
                process.wait()


def _only(field, value):
    return FilterCondition(field, FilterOperator.EQ, value)


def _among(field, values):
    return FilterCondition(field, FilterOperator.IN, list(values))


def _term(field, value):
    return {"term": {field: value}}


def _terms(field, values):
    return {"terms": {field: list(values)}}


def verify(client):
    start = perf_counter()
    access = AnalyticalAccess(ElasticsearchAdapter(client))
    relations = RelationshipAccess(access)
    aliases = {
        CATALOG: ("curriculum_catalog_national_real", 336), RULES: ("curriculum_program_rules_national_real", 2),
        EVIDENCE: ("course_skill_evidence_real", 854), MARKET: (MARKET, 100000), OUTCOMES: (OUTCOMES, 629272),
    }
    independent_calls = 0

    def direct(dataset, filters=(), **options):
        nonlocal independent_calls
        independent_calls += 1
        response = client.search(index=aliases[dataset][0], size=options.pop("size", 0), track_total_hits=True,
                                 allow_partial_search_results=False, timeout="6s",
                                 query={"bool": {"filter": list(filters)}}, **options)
        assert not response["timed_out"] and not response["_shards"]["failed"]
        assert response["hits"]["total"]["relation"] == "eq"
        return response

    def read(request, *, page=False):
        result = access.execute(request)
        assert result.status == "success" and (page or result.complete), (request, result.error, result.data)
        return result

    def relationship(request, expected):
        result = relations.execute(request)
        assert result.complete, (request.name, result.status, result.error, result.diagnostics)
        assert expected(result.data), (request.name, result.diagnostics)
        print(request.name, len(result.data["rows"]), result.diagnostics,
              f"{result.requests} requests, {result.duration_ms:.1f} ms, trace {result.trace_id}")
        return result

    for dataset, (alias, expected) in aliases.items():
        discovery = read(ReadRequest(dataset, "discover"))
        fields = discovery.data["contract"]["fields"]
        assert {k: {key: value for key, value in v.items() if key not in {"roles", "aggregations"}}
                for k, v in fields.items()} == discovery.data["properties"]
        count = read(ReadRequest(dataset, "count"))
        assert count.source == alias
        assert count.data["total_documents"] == direct(dataset)["hits"]["total"]["value"] == expected
        print(dataset, len(fields), expected, discovery.data["target"],
              f"{discovery.requests + count.requests} requests, {discovery.duration_ms + count.duration_ms:.1f} ms")

    for dataset, expected_types in (
        (CATALOG, {"course_membership": 336}),
        (RULES, {"program_rules": 1, "program_structure": 1}),
    ):
        buckets = read(ReadRequest(dataset, "group", keys=("record_type",))).data["buckets"]
        assert {item["key"][0]: item["documents"] for item in buckets} == expected_types
        for record_type, expected in expected_types.items():
            direct_count = direct(dataset, [_term("record_type", record_type)])["hits"]["total"]["value"]
            assert direct_count == expected
        print("record types", dataset, expected_types)

    selected = read(ReadRequest(MARKET, "select", fields=("posting_id", "published_at"), limit=3,
                                sort=(SortSpec("published_at"),)), page=True)
    assert selected.data["next"] == 3 and len(selected.data["records"]) == 3
    assert all(set(row) == {"posting_id", "published_at"} for row in selected.data["records"])
    next_page = read(ReadRequest(MARKET, "select", fields=("posting_id",), limit=3, offset=3,
                                 sort=(SortSpec("published_at"),)), page=True)
    assert {row["posting_id"] for row in selected.data["records"]}.isdisjoint(
        row["posting_id"] for row in next_page.data["records"])

    recorded = read(ReadRequest(MARKET, "count", filters=(_only("skills", "python"),)))
    assert recorded.data["total_documents"] == direct(MARKET, [_term("skills", "python")])["hits"]["total"]["value"] == 22029
    grouping = read(ReadRequest(OUTCOMES, "group", keys=("record_type",)))
    by_type = {bucket["key"][0]: bucket["documents"] for bucket in grouping.data["buckets"]}
    independent = direct(OUTCOMES, aggs={"types": {"terms": {"field": "record_type", "size": 20}}})
    terms = independent["aggregations"]["types"]
    assert terms["sum_other_doc_count"] == terms["doc_count_error_upper_bound"] == 0
    assert by_type == {row["key"]: row["doc_count"] for row in terms["buckets"]}
    assert sum(by_type.values()) == 629272

    calendar = read(ReadRequest(MARKET, "calendar", calendar=("published_at", "year", "2020-01-01", "2026-01-01")))
    years = {row["key"][0][:4]: row["documents"] for row in calendar.data["buckets"]}
    independently_counted = direct(MARKET, aggs={"years": {"date_histogram": {
        "field": "published_at", "calendar_interval": "year", "format": "yyyy", "min_doc_count": 1,
    }}})
    assert years == {row["key_as_string"]: row["doc_count"]
                     for row in independently_counted["aggregations"]["years"]["buckets"]}
    assert years == dict(zip(map(str, range(2020, 2026)), (12000, 14500, 17000, 20000, 18500, 18000)))
    numeric = read(ReadRequest(CATALOG, "aggregate", metrics=(MetricSpec(MetricFunction.SUM, "credits"),)))
    credit_rows = direct(CATALOG, size=400, source=["credits"])["hits"]["hits"]
    assert numeric.data["metrics"]["sum_credits"] == sum(hit["_source"]["credits"] for hit in credit_rows)
    print("filtered, grouped, calendar, numeric", recorded.data["total_documents"], len(by_type),
          years, numeric.data["metrics"]["sum_credits"],
          f"{sum(x.requests for x in (recorded, grouping, calendar, numeric))} requests, "
          f"{sum(x.duration_ms for x in (recorded, grouping, calendar, numeric)):.1f} ms")

    codes = ("CSE-112", "SCI-102", "CSE-101")
    direct_witnesses = direct(EVIDENCE, [_terms("course_id", codes), _term("review_status", "approved")],
                              size=500, source=["program_id", "course_id", "skill_id"])
    witness_expected = {(x["_source"]["program_id"], x["_source"]["course_id"], x["_source"]["skill_id"])
                        for x in direct_witnesses["hits"]["hits"]}
    relationship(RelationshipRequest("course_witness", filters=(_among("course_id", codes),)),
                 lambda d: bool(witness_expected) and witness_expected == {
                     (*row["key"], w["skill_id"]) for row in d["rows"] for w in row["matches"]
                 })

    skills = ("python", "linux", "power bi")
    expected = {}
    for skill, witness_ids, market_ids in (
        ("python", ("python", "پایتون", "python programming", "python programming language"),
         ("python", "پایتون", "python programming", "python programming language")),
        ("linux", ("linux", "لینوکس"), ("linux",)),
        ("power bi", ("powerbi", "power bi"), ("power bi",)),
    ):
        witnesses = direct(EVIDENCE, [_terms("skill_id", witness_ids), _term("review_status", "approved"),
                                     _term("term_status", "explicit_textual_mention")], size=500,
                           source=["program_id", "course_id"])["hits"]["hits"]
        posting_count = direct(MARKET, [_terms("skills", market_ids)])["hits"]["total"]["value"]
        expected[skill] = (len({(r["_source"]["program_id"], r["_source"]["course_id"]) for r in witnesses}), posting_count)
    relationship(RelationshipRequest("witness_market_skill", skills=skills),
                 lambda d: {r["skill_id"]: (r["documented_courses"], r["matching_postings"])
                            for r in d["rows"]} == expected)

    paths = direct(OUTCOMES, [_term("record_type", "academic_path"), {"exists": {"field": "linked_prior_episode_id"}}],
                   size=500, source=["person_id", "degree_episode_id", "linked_prior_episode_id"])
    requested = {(r["_source"]["person_id"], r["_source"]["linked_prior_episode_id"]) for r in paths["hits"]["hits"]}
    assert paths["hits"]["total"]["value"] == len(paths["hits"]["hits"]) == 427
    targets = direct(OUTCOMES, [_term("record_type", "academic_path"), _terms("degree_episode_id", sorted({k[1] for k in requested}))],
                     size=500, source=["person_id", "degree_episode_id"])
    assert requested == {(r["_source"]["person_id"], r["_source"]["degree_episode_id"]) for r in targets["hits"]["hits"]}
    relationship(RelationshipRequest("episode_prior_path", filters=(FilterCondition(
        "linked_prior_episode_id", FilterOperator.EXISTS),), limit=500, related_fields=("degree_episode_id",)),
        lambda d: len(d["rows"]) == 427 and {(r["matches"][0]["person_id"], r["matches"][0]["degree_episode_id"])
                                             for r in d["rows"]} == requested)

    people = sorted({key[0] for key in requested})[:3]
    latest = {}
    for person in people:
        hits = direct(OUTCOMES, [_term("record_type", "student_status"), _term("person_id", person),
                                 {"range": {"observed_on": {"lte": "2025-12-31"}}}], size=1, source=["record_id"],
                      sort=[{"observed_on": "desc"}, {"record_id": "desc"}])["hits"]["hits"]
        latest[person] = hits[0]["_source"]["record_id"] if hits else None
    relationship(RelationshipRequest("profile_status_person", filters=(_among("person_id", people),), as_of="2025-12-31"),
                 lambda d: len(d["rows"]) == 3 and {
                     r["record"]["person_id"]: r["matches"][0]["record_id"] if r["matches"] else None
                     for r in d["rows"]} == latest)

    def endpoint_keys(kind, keys):
        rows = direct(OUTCOMES, [_term("record_type", kind), _terms("person_id", people)], size=500,
                      source=list(keys))["hits"]
        assert rows["total"]["value"] == len(rows["hits"])
        counts = {}
        for hit in rows["hits"]:
            key = tuple(hit["_source"][name] for name in keys)
            counts[key] = counts.get(key, 0) + 1
        return counts

    component_counts = endpoint_keys("academic_component", ("person_id", "degree_episode_id"))
    relationship(RelationshipRequest("episode_component", filters=(_among("person_id", people),)),
                 lambda d: bool(component_counts) and {r["key"]: len(r["matches"]) for r in d["rows"]} == component_counts)
    relationship(RelationshipRequest("episode_component", filters=(_among("person_id", people),), anchor="right"),
                 lambda d: len(d["rows"]) == sum(component_counts.values())
                 and all(len(r["matches"]) == 1 and (r["matches"][0]["person_id"], r["matches"][0]["degree_episode_id"])
                         == r["key"] for r in d["rows"]))
    attempt_counts = endpoint_keys("academic_course_attempt", ("catalog_program_id", "course_id"))
    relationship(RelationshipRequest("attempt_catalog_course", filters=(_among("person_id", people),), limit=500),
                 lambda d: bool(attempt_counts) and len(d["rows"]) == sum(attempt_counts.values())
                 and all(r["matches"] and (r["matches"][0]["program_id"], r["matches"][0]["course_id"]) == r["key"]
                         for r in d["rows"]))

    feedback = direct(OUTCOMES, [_term("record_type", "course_feedback"), _terms("person_id", people)], size=500,
                      source=["person_id", "program_id", "course_id", "observed_on", "record_id"])["hits"]
    assert feedback["total"]["value"] == len(feedback["hits"])
    # These three doctoral-path people may have no feedback. Pick a bounded verified course/person sample if needed.
    if not feedback["hits"]:
        sample = direct(OUTCOMES, [_term("record_type", "course_feedback"), _terms("course_id", codes)],
                        size=8, source=["person_id"])["hits"]["hits"]
        people = sorted({row["_source"]["person_id"] for row in sample})
        feedback = direct(OUTCOMES, [_term("record_type", "course_feedback"), _terms("person_id", people)], size=500,
                          source=["person_id", "program_id", "course_id", "observed_on", "record_id"])["hits"]
    expected_feedback = {}
    for row in sorted((hit["_source"] for hit in feedback["hits"]), key=lambda item: (item["observed_on"], item["record_id"])):
        expected_feedback[row["person_id"], row["program_id"], row["course_id"]] = row["record_id"]
    relationship(RelationshipRequest("feedback_catalog_course", filters=(_among("person_id", people),), limit=500),
                 lambda d: bool(expected_feedback) and {(
                     r["record"]["person_id"], *r["key"]): r["record"]["record_id"] for r in d["rows"] if r["matches"]
                 } == expected_feedback)
    print(f"PASS, {independent_calls} independent requests, {(perf_counter() - start) * 1000:.1f} ms total")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docker-reader", help="Existing NexusOps MCP container whose reader can reach Elasticsearch")
    parser.add_argument("--acceptance-output", help="Run integrated acceptance and write sanitized JSON here")
    options = parser.parse_args()
    with _reader(options.docker_reader) as reader:
        if options.acceptance_output:
            from scripts.phase3_integrated_acceptance import run
            run(reader, options.acceptance_output)
        else:
            verify(reader)
