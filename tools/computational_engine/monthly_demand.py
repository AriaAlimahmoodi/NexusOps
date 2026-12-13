"""Exact posting-level demand for the operational synthetic market."""
from datetime import date
from fractions import Fraction

from elasticsearch.helpers import scan

from tools.metric_registry import MONTHLY_VERSION as VERSION, get_metric
from tools.computational_engine.skill_ids import canonical
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

METRICS = {
    (name, VERSION): get_metric(name, VERSION).definition
    for name in ("demand_score", "average_demand_score")
}


def next_month(day):
    return date(day.year + (day.month == 12), day.month % 12 + 1, 1)


def prepare_monthly_demand(skill, start, end):
    """Validate the approved inclusive month window and create empty ID sets."""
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
    return skill, months, month


def summarize_monthly_demand(skill, start, end, month_memberships):
    """Apply the registered formula to exact per-month posting ID sets."""
    skill, expected, exclusive_end = prepare_monthly_demand(skill, start, end)
    if not isinstance(month_memberships, dict) or set(month_memberships) != set(expected):
        raise ValueError("Monthly evidence must cover the complete requested month range.")

    scores, frequency, rows = [], set(), []
    for name in expected:
        evidence = month_memberships[name]
        if (not isinstance(evidence, tuple) or len(evidence) != 2 or
                not all(isinstance(value, set) for value in evidence)):
            raise ValueError("Monthly evidence must contain recorded and matched posting ID sets.")
        recorded, matched = evidence
        if not matched <= recorded:
            raise ValueError("Matching postings must be a subset of postings with recorded skills.")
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
        start_date=start.isoformat(), end_date_exclusive=exclusive_end.isoformat(),
        months=rows, computable_months=len(scores), frequency=len(frequency),
        average_demand_score=float(sum(scores) / len(scores)) if scores else None,
    )


def monthly_demand(client, skill, start, end):
    """Read an inclusive range of publication months and count exact IDs."""
    skill, months, exclusive_end = prepare_monthly_demand(skill, start, end)
    filters = [
        {"term": {"data_classification": "synthetic"}},
        {"range": {"published_at": {"gte": start.isoformat(), "lt": exclusive_end.isoformat()}}},
    ]
    for hit in scan(client, index=IRAN_CE_POSTINGS_ID, allow_partial_search_results=False,
                    query={"query": {"bool": {"filter": filters}},
                           "_source": ["posting_id", "published_at", "skills"]}):
        row = hit["_source"]
        posting = row["posting_id"]
        if not isinstance(posting, str) or not posting.strip():
            raise ValueError("A scoped posting has no valid posting_id.")
        month = row["published_at"][:7]
        if month not in months:
            raise ValueError("A posting fell outside the requested publication-month range.")
        recorded, matched = months[month]
        skills = row.get("skills") or []
        if not isinstance(skills, list):
            raise ValueError("Expected a recorded skills array.")
        if skills:
            recorded.add(posting)
            if skill in skills:
                matched.add(posting)
    return summarize_monthly_demand(skill, start, end, months)
