"""Project verified V1 skill rankings into the dedicated Kibana result schema."""

from datetime import datetime
import re


CHART_RESULTS_INDEX = "nexusops-v1-chart-results"


def top_skill_documents(request_id, read, *, keys, created_at: datetime):
    if (
        not isinstance(request_id, str)
        or not re.fullmatch(r"[0-9a-f]{32}", request_id)
        or tuple(keys) != ("skills",)
        or read.operation != "rank"
        or read.status != "success"
        or not read.complete
        or read.dataset != "job_postings_synthetic_iran_ce"
        or read.scope != "operational"
        or read.classification != "synthetic"
    ):
        return []

    ranking = read.data.get("ranking", {})
    buckets = read.data.get("buckets")
    if (
        ranking.get("limit") != 10
        or ranking.get("measure") != "document_count"
        or ranking.get("direction") != "desc"
        or not isinstance(buckets, list)
        or not 1 <= len(buckets) <= 10
    ):
        return []

    documents = []
    for rank, bucket in enumerate(buckets, 1):
        key = bucket.get("key")
        count = bucket.get("documents")
        if (
            not isinstance(key, (list, tuple))
            or len(key) != 1
            or not isinstance(key[0], str)
            or not key[0]
            or type(count) is not int
            or count < 1
        ):
            return []
        documents.append({
            "request_id": request_id,
            "dataset": read.dataset,
            "scope": read.scope,
            "classification": read.classification,
            "operation": "rank",
            "rank": rank,
            "label": key[0],
            "value": count,
            "unit": read.count_unit,
            "filters": {"applied": list(read.filters)},
            "created_at": created_at.isoformat(),
        })
    return documents
