"""Exact posting-level demand for the operational synthetic market."""
from datetime import date
from fractions import Fraction

from elasticsearch.helpers import scan

from tools.computational_engine.metric_definition import MetricDefinition
from tools.computational_engine.skill_ids import canonical
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

VERSION = "2.0.0"
METRICS = {
    ("demand_score", VERSION): MetricDefinition(
        VERSION, "percent", "100 × distinct matching postings / distinct postings with recorded skills"
    ),
    ("average_demand_score", VERSION): MetricDefinition(
        VERSION, "percent", "arithmetic mean of unrounded monthly demand scores with nonzero denominators"
    ),
}


def next_month(day):
    return date(day.year + (day.month == 12), day.month % 12 + 1, 1)


def monthly_demand(client, skill, start, end):
    """Read an inclusive range of publication months and count exact IDs."""
    skill = canonical(skill)
    if not skill or start.day != 1 or end.day != 1 or start > end:
        raise ValueError("A skill and an increasing range of publication months are required.")
    months = {}
    month = start
    while month <= end:
        months[month.isoformat()[:7]] = (set(), set())
        month = next_month(month)
        if len(months) > 120:
            raise ValueError("Select at most 120 publication months.")
    filters = [
        {"term": {"data_classification": "synthetic"}},
        {"range": {"published_at": {"gte": start.isoformat(), "lt": month.isoformat()}}},
    ]
    for hit in scan(client, index=IRAN_CE_POSTINGS_ID, allow_partial_search_results=False,
                    query={"query": {"bool": {"filter": filters}},
                           "_source": ["posting_id", "published_at", "skills"]}):
        row = hit["_source"]
        posting = row["posting_id"]
        if not isinstance(posting, str) or not posting.strip():
            raise ValueError("A scoped posting has no valid posting_id.")
        recorded, matched = months[row["published_at"][:7]]
        skills = row.get("skills") or []
        if not isinstance(skills, list):
            raise ValueError("Expected a recorded skills array.")
        if skills:
            recorded.add(posting)
            if skill in skills:
                matched.add(posting)

    scores, frequency, rows = [], set(), []
    for name, (recorded, matched) in months.items():
        score = Fraction(100 * len(matched), len(recorded)) if recorded else None
        if score is not None:
            scores.append(score)
        frequency.update(matched)
        rows.append(dict(month=name, numerator=len(matched), denominator=len(recorded),
                         demand_score=float(score) if score is not None else None))
    return dict(
        index=IRAN_CE_POSTINGS_ID, skill_id=skill, time_basis="published_at",
        data_classification="synthetic", metric_version=VERSION, unit="percent",
        start_month=start.isoformat()[:7], end_month=end.isoformat()[:7],
        start_date=start.isoformat(), end_date_exclusive=month.isoformat(),
        months=rows, computable_months=len(scores), frequency=len(frequency),
        average_demand_score=float(sum(scores) / len(scores)) if scores else None,
    )
