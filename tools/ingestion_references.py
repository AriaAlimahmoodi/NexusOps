"""Bounded read-only reference checks for the national curriculum intake scope."""
from collections.abc import Mapping
from itertools import islice
from typing import Any

from tools.dataset_registry import get_dataset_index


def audit_national_course_references(client: Any, records, *, max_issue_samples=100):
    """Count all unresolved course references, retaining only bounded diagnostics.

    Exact keyed filter buckets avoid search-hit truncation when historical
    catalog batches contain multiple memberships for the same pair.
    """
    if type(max_issue_samples) is not int or max_issue_samples < 0:
        raise ValueError("max_issue_samples must be a nonnegative integer.")
    alias = get_dataset_index("national_curriculum_catalog", "real")
    iterator = iter(records)
    total = missing = 0
    issues = []
    while batch := list(islice(iterator, 200)):
        pairs = {}
        row_keys = []
        for row in batch:
            if not isinstance(row, Mapping):
                raise ValueError("Reference validation requires canonical records.")
            pair = (row.get("program_id"), row.get("course_id"))
            if any(not isinstance(value, str) or not value.strip() for value in pair):
                raise ValueError("Reference validation requires scalar program_id and course_id.")
            key = pairs.setdefault(pair, str(len(pairs)))
            row_keys.append(key)
        filters = {
            key: {"bool": {"filter": [
                {"term": {"program_id": program}},
                {"term": {"course_id": course}},
            ]}}
            for (program, course), key in pairs.items()
        }
        response = client.search(
            index=alias, size=0, allow_partial_search_results=False,
            aggregations={"course_refs": {"filters": {"filters": filters}}},
        )
        body = getattr(response, "body", response)
        if not isinstance(body, Mapping) or body.get("timed_out"):
            raise ValueError("National catalog reference lookup was incomplete.")
        shards = body.get("_shards", {})
        if not isinstance(shards, Mapping) or shards.get("failed"):
            raise ValueError("National catalog reference lookup was incomplete.")
        aggregations = body.get("aggregations")
        refs = aggregations.get("course_refs") if isinstance(aggregations, Mapping) else None
        buckets = refs.get("buckets") if isinstance(refs, Mapping) else None
        if not isinstance(buckets, Mapping) or set(buckets) != set(filters):
            raise ValueError("National catalog reference lookup returned incomplete buckets.")
        for bucket in buckets.values():
            if not isinstance(bucket, Mapping) or type(bucket.get("doc_count")) is not int or bucket["doc_count"] < 0:
                raise ValueError("National catalog reference lookup returned an invalid count.")
        for key in row_keys:
            total += 1
            if buckets[key]["doc_count"] == 0:
                missing += 1
                if len(issues) < max_issue_samples:
                    issues.append({
                        "code": "UNRESOLVED_REFERENCE_KEY", "field": "program_id,course_id",
                        "record_id": str(total),
                        "message": "Course reference is absent from the national curriculum catalog.",
                    })
    return {"checked_records": total, "error_count": missing, "errors": issues,
            "errors_truncated": missing > len(issues)}
