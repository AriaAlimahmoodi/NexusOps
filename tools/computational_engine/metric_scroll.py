"""Budgeted transport for existing aggregate-only scroll readers."""
from collections import Counter
import json
from typing import cast

from elasticsearch import Elasticsearch
from elasticsearch.helpers import scan

from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter, ElasticsearchAdapterError


def _wire_evidence(evidence):
    """Return plain JSON containers before crossing the dataclass boundary."""
    return json.loads(json.dumps(evidence))


class MetricScroll:
    def __init__(self, adapter, budget, aliases):
        self.adapter = adapter
        self.budget = budget
        self.aliases = aliases
        self.scroll_id = None
        self.remaining = 0

    def scan(self, **kwargs):
        # The helper is annotated with the concrete client type. It only uses
        # the options and scroll methods implemented by this bounded adapter.
        return scan(cast(Elasticsearch, self), **kwargs)

    def options(self, **kwargs):
        return self

    def search(self, **kwargs):
        if kwargs["index"] not in self.aliases or self.scroll_id is not None:
            raise ValueError("Invalid metric source.")
        kwargs.update(size=2500, track_total_hits=True, scroll="15s",
                      allow_partial_search_results=False)
        reply = self.adapter._v1_request(
            self.budget, lambda client, timeout: client.search(
                **kwargs, timeout=f"{max(1, int(timeout * 900))}ms"))
        self.scroll_id = reply.get("_scroll_id")
        total = reply["hits"]["total"]
        if total["relation"] != "eq" or total["value"] > 125000:
            raise ElasticsearchAdapterError("Metric scan exceeds the exact row bound.")
        self.remaining = total["value"]
        return self._page(reply)

    def scroll(self, *, scroll_id, **kwargs):
        if scroll_id != self.scroll_id:
            raise ValueError("Invalid metric continuation.")
        reply = self.adapter._v1_request(
            self.budget, lambda client, _: client.scroll(scroll_id=scroll_id, scroll="15s"))
        self.scroll_id = reply.get("_scroll_id") or scroll_id
        return self._page(reply)

    def _page(self, reply):
        rows = reply["hits"]["hits"]
        self.remaining -= len(rows)
        if (reply.get("timed_out") or reply.get("terminated_early") or reply["_shards"]["failed"]
                or self.remaining < 0 or (not rows and self.remaining)
                or (rows and not reply.get("_scroll_id"))):
            raise ElasticsearchAdapterError("Incomplete metric scroll.")
        return reply

    def clear_scroll(self, *, scroll_id):
        if self.scroll_id == scroll_id:
            self.close()

    def close(self):
        if self.scroll_id is None:
            return
        scroll_id, self.scroll_id = self.scroll_id, None
        try:
            self.adapter._v1_request(
                self.budget, lambda client, _: client.clear_scroll(scroll_id=scroll_id))
        except ElasticsearchAdapterError:
            # The search context expires after 15 seconds if cleanup exceeds the budget.
            pass


def read_legacy_metric(access, name, args, *, aliases, budget):
    from tools.analytical_access import ReadRequest
    from tools.analytics_engine.models import FilterCondition, FilterOperator
    from tools.operational_chat_metrics import operational_report
    from tools.persian_ui import student_outcomes_chat as outcomes
    from tools.persian_ui.market_chat import leading_skill_pair, posting_skill_pairs
    from tools.semantic_relationships import CATALOG

    if not isinstance(getattr(access, "adapter", None), ElasticsearchAdapter):
        return {"status": "unavailable", "result": None, "reason": "metric_scroll_unavailable"}
    reader = {"distinct_people": outcomes._status,
              "mean_satisfaction_1_to_5": outcomes._feedback,
              "employment": outcomes._employment,
              "employment_rate_pct_among_observed": outcomes._employment}.get(name)
    transport = MetricScroll(access.adapter, budget, aliases)
    try:
        if name == "documented_content_alignment_ranking":
            limit, = args
            if type(limit) is not int or not 1 <= limit <= 50:
                raise ValueError("Invalid alignment ranking limit.")
            report = operational_report(transport)
            budget.check()
            courses = report.get("courses", [])
            batches = {r.get("market_batch") for r in courses}
            if (report.get("market_classification") != "synthetic" or len(batches) != 1
                    or None in batches or not courses):
                return {"status": "unavailable", "result": None, "reason": "unresolved_market_batch"}
            identities = {(r["program_id"], r["course_id"]) for r in courses}
            if len(identities) != len(courses):
                return {"status": "unavailable", "result": None, "reason": "duplicate_course_membership"}
            rows = []
            for course in courses:
                score = course["content_alignment"]
                if score.get("status") != "computed":
                    continue
                rows.append({"program_id": course["program_id"], "course_id": course["course_id"],
                             "course_name": course["course_name"], "percent": score["result"],
                             "matched_skills": score["numerator"], "documented_skills": score["denominator"]})
            rows.sort(key=lambda row: (-row["percent"], row["program_id"], row["course_id"]))
            return {"status": "computed", "result": {"courses": rows[:limit]},
                    "assessable_courses": len(rows), "unassessable_courses": len(courses) - len(rows),
                    "market_batch": next(iter(batches)), "classifications": {"curriculum": "real", "market": "synthetic"},
                    "scope_limitation": "Documented skill overlap in computing courses and the synthetic market scenario; not teaching or employment outcomes."}
        if name == "top_pair":
            pairs = Counter()
            population = 0
            for hit in transport.scan(index=aliases[0], query={
                "query": {"term": {"data_classification": "synthetic"}}, "_source": ["skills"],
            }):
                labels = hit["_source"]["skills"]
                if (not isinstance(labels, list) or not labels or len(labels) > 32
                        or any(not isinstance(label, str) or not label.strip() for label in labels)):
                    raise ValueError("Invalid skill array.")
                pairs.update(posting_skill_pairs(labels))
                population += 1
            budget.check()
            value = leading_skill_pair(pairs)
            return {"status": "computed" if value else "not_computable", "result": value,
                    "evidence": {"population_documents": population, "classification": "synthetic"}}
        if name in {"documented_content_alignment", "mean_satisfaction_1_to_5"}:
            program, course = args
            membership = access.execute(ReadRequest(
                CATALOG, "count", record_type="course_membership",
                filters=tuple(FilterCondition(field, FilterOperator.EQ, value)
                              for field, value in zip(("program_id", "course_id"), args)),
            ), budget=budget)
            if not membership.complete or membership.data.get("total_documents") != 1:
                return {"status": "unavailable", "result": None, "reason": "unverified_course_membership"}
            if name == "documented_content_alignment":
                report = operational_report(transport, course_key=args)
                budget.check()
                rows = report.get("courses", ())
                if len(rows) != 1:
                    return {"status": "unavailable", "result": None, "reason": "unresolved_market_batch"}
                alignment = rows[0]["content_alignment"]
                return {"status": "computed" if alignment["result"] is not None else "not_computable",
                        "result": alignment["result"], "evidence": alignment,
                        "classifications": {"curriculum": "real", "market": "synthetic"},
                        "market_batch": rows[0]["market_batch"], "membership_trace_id": membership.trace_id}
            if reader is None:
                return {"status": "unavailable", "result": None, "reason": "unsupported_metric"}
            answer = reader(transport, course, program=program)
        else:
            if reader is None:
                return {"status": "unavailable", "result": None, "reason": "unsupported_metric"}
            answer = reader(transport, *args)
        budget.check()
        # Only the existing aggregate evidence crosses the execution boundary.
        # Counter is a dict subclass. Normalize before the dataclass/MCP
        # boundary, where asdict otherwise reconstructs it from pairs and
        # changes counts into counts of tuple keys.
        evidence = _wire_evidence(answer["evidence"])
        value = evidence[name]
        return {"status": "computed" if value is not None else "not_computable",
                "result": value, "evidence": evidence, "reader_trace_id": answer["trace_id"]}
    except ElasticsearchAdapterError as exc:
        return {"status": "unavailable", "result": None,
                "reason": exc.details.get("code", "incomplete_metric_evidence")}
    except (KeyError, TypeError, ValueError):
        return {"status": "unavailable", "result": None, "reason": "incomplete_metric_evidence"}
    finally:
        transport.close()
