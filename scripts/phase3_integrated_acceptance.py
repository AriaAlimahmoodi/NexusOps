"""Integrated Phase 3 acceptance scenarios using the existing live verifier transport."""

from collections import Counter
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path
from unittest.mock import patch

from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.analytical_access import AnalyticalAccess, ReadRequest
from tools.analytics_engine.models import FilterCondition, FilterGroup, FilterLogic, FilterOperator as Op
from tools.analytics_engine.models import MetricFunction, MetricSpec, SortOrder, SortSpec
from tools.dataset_registry import resolve_scope
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.relationship_access import RelationshipAccess, RelationshipRequest
from tools.semantic_relationships import CATALOG, EVIDENCE, OUTCOMES, RULES

SOURCES = {
    CATALOG: "curriculum_catalog_national_real", RULES: "curriculum_program_rules_national_real",
    EVIDENCE: "course_skill_evidence_real", OUTCOMES: OUTCOMES, MARKET: MARKET,
}
MINIMUM = dict(zip("ABCDEFG", (10, 15, 15, 35, 8, 10, 7)))
ID_FIELDS = {"person_id", "degree_episode_id", "linked_prior_episode_id", "record_id", "posting_id"}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def sanitize(value):
    if isinstance(value, dict):
        if value.get("field") in ID_FIELDS and "value" in value:
            return {key: digest(item) if key == "value" else sanitize(item) for key, item in value.items()}
        return {key: digest(item) if key in ID_FIELDS else sanitize(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [sanitize(item) for item in value]
    return value


def eq(key, value):
    return FilterCondition(key, Op.EQ, value)


def terms(key, values):
    return FilterCondition(key, Op.IN, list(values))


def dt(key, op, value):
    return FilterCondition(key, op, value)


def t(key, value):
    return {"term": {key: value}}


def ts(key, values):
    return {"terms": {key: list(values)}}


class Acceptance:
    def __init__(self, client):
        self.client = client
        self.access = AnalyticalAccess(ElasticsearchAdapter(client))
        self.rel = RelationshipAccess(self.access)
        self.cases = []
        self.independent_requests = 0

    def direct(self, dataset, filters=(), **kw):
        self.independent_requests += 1
        response = self.client.search(index=SOURCES.get(dataset, dataset), query={"bool": {"filter": list(filters)}},
                                      size=kw.pop("size", 0), track_total_hits=True,
                                      allow_partial_search_results=False, timeout="6s", **kw)
        assert not response["timed_out"] and not response["_shards"]["failed"]
        assert response["hits"]["total"]["relation"] == "eq"
        return response

    def rows(self, dataset, filters, fields, limit=500, sort=None):
        response = self.direct(dataset, filters, size=limit, source=list(fields), **({"sort": sort} if sort else {}))
        assert response["hits"]["total"]["value"] <= limit, "Independent result exceeds acceptance budget"
        return [hit["_source"] for hit in response["hits"]["hits"]]

    def count(self, dataset, filters=()):
        return self.direct(dataset, filters)["hits"]["total"]["value"]

    def case(self, group, title, req, expected, view, *, reject=False, run=None, mode=None):
        if run is not None:
            result = run(req)
        elif isinstance(req, RelationshipRequest):
            result = self.rel.execute(req)
        else:
            result = self.access.execute(req)
        try:
            observed = view(result)
        except (KeyError, IndexError, TypeError) as exc:
            observed = {"unexpected_shape": type(exc).__name__}
        ok = (observed == expected and (result.requests == 0 if reject else result.requests > 0)
              and (result.status == "success" if not reject and mode is None else True))
        params = sanitize(asdict(req))
        self.cases.append({
            "id": f"{group}{1 + sum(c['requirement'] == group for c in self.cases):02}",
            "requirement": group, "scenario": title, "inputs": params,
            "dataset": getattr(req, "dataset", result.dataset), "source": result.source,
            "scope": result.scope, "classification": result.classification, "status": result.status,
            "complete": result.complete, "expected": expected, "observed": observed,
            "result": "PASS" if ok else "FAIL", "execution": mode or ("pre_transport" if reject else "live"),
            "duration_ms": round(result.duration_ms, 3), "transport_requests": result.requests,
            "trace_id": result.trace_id, "diagnostics": result.diagnostics,
        })
        return result

    def filtered(self, group, title, dataset, filters, dsl, **options):
        record_type = options.get("record_type")
        direct_filters = list(dsl) + ([t("record_type", record_type)] if record_type else [])
        return self.case(group, title, ReadRequest(dataset, "count", filters=tuple(filters), **options),
                         ["success", self.count(dataset, direct_filters)],
                         lambda r: [r.status, r.data.get("total_documents")])

    def basic(self):
        for dataset, alias in SOURCES.items():
            reply = self.client.indices.get_mapping(index=alias)
            self.independent_requests += 1
            reply = getattr(reply, "body", reply)
            target, schema = next(iter(reply.items()))
            props = schema["mappings"]["properties"]
            self.case("A", "Physical mapping and logical discovery", ReadRequest(dataset, "discover"),
                      ["success", target, len(props), digest(props), True],
                      lambda r: [r.status, r.data.get("target"), len(r.data.get("properties", {})),
                                 digest({field: {key: value for key, value in spec.items() if key not in {"roles", "aggregations"}}
                                         for field, spec in r.data["contract"]["fields"].items()}), bool(r.grain)])
            self.filtered("A", "Exact source total", dataset, (), ())
        for skill in ("python", "linux", "java", "sql", "fpga"):
            self.filtered("B", f"Exact {skill} postings", MARKET, (eq("skills", skill),), (t("skills", skill),))
        for dataset, key, value in (
            (CATALOG, "course_id", "CSE-112"), (CATALOG, "study_level", "master"),
            (RULES, "degree_level", "doctoral"), (EVIDENCE, "specialization", "software"),
            (EVIDENCE, "review_status", "approved"), (OUTCOMES, "degree", "master"),
        ):
            self.filtered("B", f"Exact {key} filter", dataset, (eq(key, value),), (t(key, value),),
                          **({"record_type": "academic_path"} if dataset == OUTCOMES else {}))
        for start, end in (("2022-01-01", "2022-02-01"), ("2024-06-01", "2024-07-01")):
            self.filtered("B", "Bounded range and exact skill", MARKET,
                          (dt("published_at", Op.GTE, start), dt("published_at", Op.LT, end), eq("skills", "python")),
                          ({"range": {"published_at": {"gte": start, "lt": end}}}, t("skills", "python")))
        group = FilterGroup(FilterLogic.OR, (eq("course_id", "SCI-102"),
                FilterGroup(FilterLogic.AND, (eq("course_id", "CSE-112"), eq("record_type", "course_membership")))))
        self.filtered("B", "Nested OR/AND preserves filter semantics", CATALOG, (group,),
                      ({"bool": {"should": [t("course_id", "SCI-102"), {"bool": {"filter": [
                          t("course_id", "CSE-112"), t("record_type", "course_membership")]}}], "minimum_should_match": 1}},))
        fields = ("program_id", "course_id")
        self.catalog = self.rows(CATALOG, (), fields, sort=[{"program_id": "asc"}, {"course_id": "asc"}])
        self.catalog_keys = {(r["program_id"], r["course_id"]) for r in self.catalog}
        retrieved = []
        for offset in (0, 5):
            self.case("B", "Projected deterministic catalog page", ReadRequest(
                CATALOG, "select", fields=fields, sort=tuple(SortSpec(f, SortOrder.ASC) for f in fields), limit=5, offset=offset),
                [digest(self.catalog[offset:offset+5]), offset + 5], lambda r: [
                    digest(r.data.get("records")), r.data.get("next")])
            retrieved.extend(self.cases[-1]["observed"][:1])
        assert len(set(retrieved)) == 2

    def aggregations(self):
        values = [r["credits"] for r in self.rows(CATALOG, (), ("credits",))]
        for function, expected in ((MetricFunction.SUM, sum(values)), (MetricFunction.AVG, sum(values)/len(values)),
                                   (MetricFunction.MIN, min(values)), (MetricFunction.MAX, max(values))):
            self.case("C", f"Numeric curriculum credits {function.value}", ReadRequest(
                CATALOG, "aggregate", metrics=(MetricSpec(function, "credits", "measure"),)),
                ["documents", round(expected, 9)], lambda r: [r.count_unit, round(r.data["metrics"]["measure"], 9)])
        for interval, start, end in (("year", "2020-01-01", "2026-01-01"),
                                     ("month", "2023-01-01", "2023-07-01"),
                                     ("month", "2024-07-01", "2025-01-01")):
            reference = self.direct(MARKET, ({"range": {"published_at": {"gte": start, "lt": end}}},),
                                    aggs={"period": {"date_histogram": {"field": "published_at",
                                    "calendar_interval": interval, "format": "yyyy-MM-dd", "min_doc_count": 1}}})
            expected = [[r["key_as_string"], r["doc_count"]] for r in reference["aggregations"]["period"]["buckets"]]
            self.case("C", f"{interval} publication buckets", ReadRequest(
                MARKET, "calendar", calendar=("published_at", interval, start, end)),
                expected, lambda r: [[item["key"][0], item["documents"]] for item in r.data["buckets"]])
        for dataset, field in ((CATALOG, "program_id"), (RULES, "record_type"), (OUTCOMES, "record_type")):
            source = self.direct(dataset, aggs={"key": {"terms": {"field": field, "size": 64}}})["aggregations"]["key"]
            assert source["sum_other_doc_count"] == source["doc_count_error_upper_bound"] == 0
            self.case("C", f"Exact group by {field}", ReadRequest(dataset, "group", keys=(field,)),
                      {row["key"]: row["doc_count"] for row in source["buckets"]},
                      lambda r: {item["key"][0]: item["documents"] for item in r.data["buckets"]})
        for operation, keys in (("distinct", ("program_id",)), ("distinct", ("program_id", "course_id")),
                                ("group", ("program_id", "course_id"))):
            expected = Counter(tuple(row[k] for k in keys) for row in self.catalog)
            self.case("C", f"{operation} {keys}", ReadRequest(CATALOG, operation, keys=keys, limit=500),
                      [len(expected), digest(sorted(expected.items()))],
                      lambda r: [len(r.data["buckets"]), digest([(x["key"], x["documents"]) for x in r.data["buckets"]])])
        for labels in (("python", "linux"), ("java", "sql", "fpga")):
            self.case("C", "Independent named posting counts", ReadRequest(
                MARKET, "counts", facets=tuple((label, eq("skills", label)) for label in labels)),
                {label: self.count(MARKET, (t("skills", label),)) for label in labels}, lambda r: r.data["counts"])
        self.case("C", "Empty numeric sum is missing", ReadRequest(CATALOG, "aggregate",
                  filters=(eq("course_id", "__absent__"),), metrics=(MetricSpec(MetricFunction.SUM, "credits", "sum"),)),
                  [self.count(CATALOG, (t("course_id", "__absent__"),)), None],
                  lambda r: [r.data["total_documents"], r.data["metrics"]["sum"]])

    def relationships(self):
        def pair(row, left="program_id"):
            return row[left], row["course_id"]

        by_program = {}
        for row in self.catalog:
            by_program.setdefault(row["program_id"], row["course_id"])
        self.program_courses = list(by_program.items())[:5]
        for program, course in self.program_courses:
            raw = self.rows(EVIDENCE, (t("program_id", program), t("course_id", course), t("review_status", "approved")),
                            ("skill_id", "term_status"))
            self.case("D", "Exact program/course approved witnesses", RelationshipRequest(
                "course_witness", filters=(eq("program_id", program), eq("course_id", course))),
                [1, len(raw), int(not raw), digest(sorted(row["skill_id"] for row in raw))],
                lambda r: [len(r.data["rows"]), r.diagnostics["matched_records"], r.diagnostics["unmatched"],
                           digest(sorted(row["skill_id"] for row in r.data["rows"][0]["matches"]))])
        for label, witness, posting in (
            ("python", ("python", "پایتون", "python programming", "python programming language"),
             ("python", "پایتون", "python programming", "python programming language")),
            ("linux", ("linux", "لینوکس"), ("linux",)),
            ("fpga", ("fpga", "اف پی جی ای", "آرایه گیت برنامه پذیر میدانی", "fpgas",
                      "field programmable gate array", "field-programmable gate array", "field programmable gate arrays"),
             ("fpga", "اف پی جی ای", "آرایه گیت برنامه پذیر میدانی", "fpgas",
              "field programmable gate array", "field-programmable gate array", "field programmable gate arrays")),
            ("cybersecurity", ("cybersecurity",), ("cybersecurity",)),
            ("networking", ("networking",), ("networking",)),
            ("nlp", ("nlp", "natural_language_processing"), ("nlp",)),
            ("sql", ("sql",), ("sql",)),
        ):
            raw = self.rows(EVIDENCE, (ts("skill_id", witness), t("review_status", "approved"),
                                     t("term_status", "explicit_textual_mention")), ("program_id", "course_id"))
            known = {pair(row) for row in raw} & self.catalog_keys
            self.case("D", f"Independent exact curriculum and market scope for {label}",
                      RelationshipRequest("witness_market_skill", skills=(label,)),
                      [len(known), self.count(MARKET, (ts("skills", posting),)), digest(sorted(known))],
                      lambda r: [r.data["rows"][0]["documented_courses"], r.data["rows"][0]["matching_postings"],
                                 digest(r.data["rows"][0]["documented_course_keys"])])

        prior = self.rows(OUTCOMES, (t("record_type", "academic_path"), {"exists": {"field": "linked_prior_episode_id"}}),
                          ("person_id", "degree_episode_id", "linked_prior_episode_id"))
        assert len(prior) == 427
        self.prior_people = sorted({row["person_id"] for row in prior})[:5]
        target_ids = sorted({row["linked_prior_episode_id"] for row in prior})
        targets = self.rows(OUTCOMES, (t("record_type", "academic_path"), ts("degree_episode_id", target_ids)),
                            ("person_id", "degree_episode_id"))
        pairs = {(row["person_id"], row["degree_episode_id"]) for row in targets}
        for person in (None, *self.prior_people):
            selected = [r for r in prior if person is None or r["person_id"] == person]
            linked = sorted((r["person_id"], r["linked_prior_episode_id"]) for r in selected)
            assert all(key in pairs for key in linked)
            filters = (dt("linked_prior_episode_id", Op.EXISTS, None),) + ((eq("person_id", person),) if person else ())
            self.case("D", "Same-person explicit prior episodes", RelationshipRequest("episode_prior_path", filters=filters, limit=500),
                      [len(linked), digest(linked), 0], lambda r: [r.diagnostics["matched"], digest(sorted(
                          (row["matches"][0]["person_id"], row["matches"][0]["degree_episode_id"])
                          for row in r.data["rows"])), r.diagnostics["unmatched"]])
        for i, person in enumerate(self.prior_people):
            attempts = self.rows(OUTCOMES, (t("record_type", "academic_course_attempt"), t("person_id", person)),
                                 ("catalog_program_id", "course_id", "record_id"))
            expected = sorted((a["record_id"], [pair(a, "catalog_program_id")]
                               if pair(a, "catalog_program_id") in self.catalog_keys else []) for a in attempts)
            self.case("D", "Attempt catalog ownership and preserved records", RelationshipRequest(
                "attempt_catalog_course", filters=(eq("person_id", person),), fields=("record_id",), limit=500),
                [len(expected), digest(expected)], lambda r: [len(r.data["rows"]), digest(sorted(
                    (x["record"]["record_id"], [pair(m) for m in x["matches"]]) for x in r.data["rows"]))])
            components = self.rows(OUTCOMES, (t("record_type", "academic_component"), t("person_id", person)),
                                   ("person_id", "degree_episode_id", "record_id"))
            paths = self.rows(OUTCOMES, (t("record_type", "academic_path"), t("person_id", person)),
                              ("person_id", "degree_episode_id"))
            component_ids = {}
            for component in components:
                key = component["person_id"], component["degree_episode_id"]
                component_ids.setdefault(key, []).append(component["record_id"])
            keys = [(p["person_id"], p["degree_episode_id"]) for p in paths]
            expected = sorted((key, sorted(component_ids.get(key, ()))) for key in keys)
            self.case("D", "Degree-episode component isolation", RelationshipRequest(
                "episode_component", filters=(eq("person_id", person),), related_fields=("record_id",)),
                [len(expected), digest(expected)], lambda r: [len(r.data["rows"]), digest(sorted(
                    (x["key"], sorted(m["record_id"] for m in x["matches"])) for x in r.data["rows"]))])
            as_of = ("2022-12-31", "2023-12-31", "2024-06-30", "2025-01-01", "2025-12-31")[i]
            latest = self.direct(OUTCOMES, (t("record_type", "student_status"), t("person_id", person),
                {"range": {"observed_on": {"lte": as_of}}}), size=1, source=["record_id"],
                sort=[{"observed_on": "desc"}, {"record_id": "desc"}])["hits"]["hits"]
            self.case("D", "Person status with independent as-of selection", RelationshipRequest(
                "profile_status_person", filters=(eq("person_id", person),), as_of=as_of),
                [bool(latest), digest(latest[0]["_source"]["record_id"] if latest else None)],
                lambda r: [bool(r.data["rows"][0]["matches"]),
                           digest(next((m["record_id"] for m in r.data["rows"][0]["matches"]), None))])
        example = self.direct(OUTCOMES, (t("record_type", "course_feedback"),), size=80, source=["person_id"],
                              sort=[{"record_id": "asc"}])["hits"]["hits"]
        people = sorted({row["_source"]["person_id"] for row in example})[:5]
        assert len(people) == 5
        for person in people:
            feedback = self.rows(OUTCOMES, (t("record_type", "course_feedback"), t("person_id", person)),
                                 ("program_id", "course_id", "record_id", "observed_on"))
            latest = {pair(row): row["record_id"] for row in sorted(feedback, key=lambda x: (x["observed_on"], x["record_id"]))}
            expected = sorted((key, rid, [key] if key in self.catalog_keys else []) for key, rid in latest.items())
            self.case("D", "Latest feedback per person and exact course", RelationshipRequest(
                "feedback_catalog_course", filters=(eq("person_id", person),), limit=500),
                [len(expected), digest(expected)], lambda r: [len(r.data["rows"]), digest(sorted(
                    (x["key"], x["record"]["record_id"], [pair(m) for m in x["matches"]]) for x in r.data["rows"]))])

    def boundaries(self):
        assert set(resolve_scope()) == set(SOURCES.values())
        for classification, index in (("real", "job_postings_real"), ("synthetic", "job_postings_synthetic")):
            for select in ((), (eq("skills", "python"),)):
                filters = [t("data_classification", classification)] + ([t("skills", "python")] if select else [])
                self.case("E", "Explicit classified reference target", ReadRequest(
                    "job_postings", "count", scope="reference", classification=classification, filters=select),
                    ["success", index, classification, self.count(index, filters)],
                    lambda r: [r.status, r.source, r.classification, r.data.get("total_documents")])
        invalid_scope = [
            ReadRequest("job_postings", "count"),
            ReadRequest("job_postings", "count", scope="reference"),
            ReadRequest(MARKET, "count", classification="real"),
            ReadRequest("job_postings", "count", scope="reference", classification="real",
                        filters=(FilterGroup(FilterLogic.OR, (eq("skills", "python"), eq("data_classification", "synthetic"))),)),
        ]
        for req in invalid_scope:
            self.case("E", "Reject implicit or contradictory classification scope", req, "invalid",
                      lambda r: r.status, reject=True)
        for req in (
            ReadRequest("unknown", "count"), ReadRequest(MARKET, "count", filters=(eq("unknown", "x"),)),
            RelationshipRequest("undeclared_join"), ReadRequest(OUTCOMES, "count", record_type="unknown"),
            ReadRequest(MARKET, "calendar", calendar=("published_at", "month", "2024-02-01", "2024-01-01")),
            ReadRequest(CATALOG, "select", fields=("course_id",), offset=5000),
            ReadRequest(MARKET, "aggregate"), ReadRequest(MARKET, "update"), ReadRequest(MARKET, "delete"),
        ):
            self.case("F", "Reject invalid or unauthorized request", req, "invalid", lambda r: r.status, reject=True)
        self.filtered("F", "Valid empty exact lookup", CATALOG, (eq("course_id", "__missing__"),),
                      (t("course_id", "__missing__"),))

    def reliability(self):
        for dataset, filters, dsl in (
            (MARKET, (eq("skills", "docker"),), (t("skills", "docker"),)),
            (CATALOG, (eq("record_type", "course_membership"),), (t("record_type", "course_membership"),)),
            (OUTCOMES, (eq("record_type", "academic_path"),), (t("record_type", "academic_path"),)),
        ):
            req = ReadRequest(dataset, "count", filters=filters)
            first = self.access.execute(req)
            expected = self.count(dataset, dsl)
            self.case("G", "Repeated normalized exact count", req, [expected, True, 1],
                      lambda r: [r.data.get("total_documents"),
                                 r.status == first.status and r.data == first.data and r.version == first.version,
                                 r.requests])
        first_program, first_course = self.program_courses[0]
        program, course = next((row["program_id"], row["course_id"]) for row in self.catalog
                               if row["program_id"] == first_program and row["course_id"] != first_course)
        req = RelationshipRequest("course_witness", filters=(eq("program_id", program), eq("course_id", course)))
        first = self.rel.execute(req)
        expected = self.count(EVIDENCE, (t("program_id", program), t("course_id", course), t("review_status", "approved")))
        self.case("G", "Repeated relationship result and trace renewal", req, [expected, True, True],
                  lambda r: [r.diagnostics["matched_records"], first.data == r.data, first.trace_id != r.trace_id])
        self.case("G", "Read window bounds at final permitted offset", ReadRequest(
            MARKET, "select", fields=("posting_id",), offset=4999, limit=500),
            [self.count(MARKET), 1, False, True], lambda r: [
                 r.data.get("total_documents"), len(r.data["records"]), r.complete, r.data.get("window_exhausted")])
        with patch("tools.analytical_access.MAX_REQUESTS", 1):
            self.case("G", "Shared relationship budget prevents extra transport", req, ["budget", 1, False],
                      lambda r: [r.error["code"], r.requests, r.complete], mode="live_controlled")
        # A known broad course query fetches multiple catalog memberships in its initial batch.
        req = RelationshipRequest("course_witness", limit=3)
        with patch("tools.relationship_access.MAX_MATCHES", 1):
            self.case("G", "Bounded relationship expansion fails closed", req, ["expansion_limit", 2, {}],
                      lambda r: [r.error["code"], r.requests, r.data], mode="live_controlled")


def run(client, output):
    suite = Acceptance(client)
    suite.basic()
    suite.aggregations()
    suite.relationships()
    suite.boundaries()
    suite.reliability()
    summary = {group: dict(Counter(case["result"] for case in suite.cases if case["requirement"] == group))
               for group in MINIMUM}
    evidence = {"groups": summary, "execution": dict(Counter(case["execution"] for case in suite.cases)),
                "independent_requests": suite.independent_requests, "cases": suite.cases}
    compact = lambda value: json.dumps(value, ensure_ascii=True, separators=(",", ":"))
    header = {key: value for key, value in evidence.items() if key != "cases"}
    Path(output).write_text(compact(header)[:-1] + ', "cases":[\n'
                            + ",\n".join(map(compact, suite.cases)) + "\n]}\n", encoding="utf-8")
    print(summary, evidence["execution"], "independent requests", suite.independent_requests)
    assert all(summary[group].get("PASS", 0) >= minimum and not summary[group].get("FAIL")
               for group, minimum in MINIMUM.items()), "Acceptance evidence contains failures"
