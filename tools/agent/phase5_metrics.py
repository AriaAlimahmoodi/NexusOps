"""Compile supported Phase 5 metrics from a validated operational anchor."""
from dataclasses import dataclass
from datetime import timedelta

from tools.analytics_engine.models import FilterCondition, FilterGroup, FilterLogic, FilterOperator as Op
from tools.computational_engine import service
from tools.computational_engine.metric_scroll import read_legacy_metric
from tools.computational_engine.reference_metrics import read_reference_metric, resolve_reference_sources
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.metric_registry import get_metric
from tools.semantic_relationships import CATALOG, EVIDENCE, OUTCOMES


@dataclass(frozen=True)
class MetricStep:
    key: tuple[str, str]
    dataset: str
    args: tuple
    filters: tuple = ()


# Dataset, parameter shape, existing reader, and reader dependency.
_DISPATCH = {
    **{(name, "1.0.0"): (None, "reference", read_reference_metric, "access")
       for name in ("total_frequency", "record_count")},
    **{(name, "1.0.0"): (OUTCOMES, shape, read_legacy_metric, "legacy")
       for name, shape in (("distinct_people", "as_of"), ("mean_satisfaction_1_to_5", "course"),
                           ("employment", "cohort"), ("employment_rate_pct_among_observed", "cohort"))},
    ("top_pair", "1.0.0"): (MARKET, "snapshot", read_legacy_metric, "legacy"),
    ("documented_content_alignment", "1.0.0"): (CATALOG, "course", read_legacy_metric, "legacy"),
    ("documented_content_alignment_ranking", "1.0.0"): (CATALOG, "alignment_ranking", read_legacy_metric, "legacy"),
    ("documented_market_curriculum_gap_ranking", "1.0.0"): (MARKET, "gap_ranking", service.read_documented_market_curriculum_gap_ranking, "both"),
    **{(name, "1.0.0"): (MARKET, "skill_filters", service.read_skill_metric, "access")
       for name in ("demand_count", "demand_share", "recorded_share")},
    ("publication_years", "1.0.0"): (MARKET, "window", service.read_publication_years, "access"),
    ("peak_year", "1.0.0"): (MARKET, "window", service.read_peak_year, "access"),
    ("skill_frequency_ranking", "1.0.0"): (MARKET, "ranking", service.read_skill_frequency_ranking, "access"),
    ("demand_growth", "1.0.0"): (MARKET, "comparison", service.read_demand_growth, "access"),
    **{(name, "2.0.0"): (MARKET, "monthly", service.read_monthly_demand, "access")
       for name in ("demand_score", "average_demand_score")},
    ("market_frequency_share", "1.0.0"): (MARKET, "skill", service.read_market_frequency_share, "access"),
    ("documented_course_coverage", "1.0.0"): (EVIDENCE, "witness", service.read_documented_course_coverage, "relationship"),
    ("documented_market_curriculum_gap", "1.0.0"): (MARKET, "skill", service.read_documented_market_curriculum_gap, "both"),
}


def _conjuncts(filters):
    for condition in filters:
        if isinstance(condition, FilterGroup) and condition.logic == FilterLogic.AND:
            yield from _conjuncts(condition.conditions)
        else:
            yield condition


def _fields(filters):
    for condition in filters:
        if isinstance(condition, FilterGroup):
            yield from _fields(condition.conditions)
        else:
            yield condition.field


def compile_metric(goal, read):
    if (len(goal.metrics) != 1 or goal.relationship or goal.relationship_keys or goal.ranking
            or read.operation != "count"
            or read.record_type or read.facets or read.metrics):
        return None
    key, = goal.metrics
    entry = _DISPATCH.get(key)
    if entry is None:
        return None
    dataset, shape, _, _ = entry
    if shape == "reference":
        contract = get_metric(*key)
        if (read.scope != contract.scope or goal.periods or read.limit != 25
                or goal.metric_inputs != contract.required_fields or len(read.filters) != 1):
            return None
        sources = resolve_reference_sources(goal.reference_sources)
        anchor = next((source for source in sources if (source["dataset_id"], source["classification"])
                       == (read.dataset, read.classification)), None)
        condition, = read.filters
        if (anchor is None or not isinstance(condition, FilterCondition)
                or condition.operator != Op.EQ or condition.field !=
                ("skill" if anchor["grain"] == "skill_demand_observation" else "skills")
                or not any(entity.dataset == read.dataset and entity.field == condition.field
                           and entity.canonical == condition.value for entity in goal.entities)):
            return None
        return MetricStep(key, read.dataset, (key[0], condition.value, goal.reference_sources))
    if read.scope != "operational" or goal.reference_sources:
        return None
    if shape in {"ranking", "alignment_ranking", "gap_ranking"}:
        if not 1 <= read.limit <= 50:
            return None
    elif read.limit != 25:
        return None
    contract = get_metric(*key)
    if dataset != read.dataset or goal.metric_inputs != contract.required_fields:
        return None

    remaining = list(_conjuncts(read.filters))
    if shape in {"alignment_ranking", "gap_ranking"}:
        if goal.periods or remaining:
            return None
        return MetricStep(key, dataset, (read.limit,))
    if shape == "window" and not goal.periods and not remaining:
        # Full-population requests derive bounds from the source at execution.
        return MetricStep(key, dataset, (key[0],))
    if shape == "course":
        if goal.periods or len(remaining) != 2:
            return None
        values = {}
        for condition in remaining:
            if (not isinstance(condition, FilterCondition) or condition.operator != Op.EQ
                    or not any(entity.field == condition.field and entity.dataset == dataset
                               and entity.canonical == condition.value for entity in goal.entities)):
                return None
            values[condition.field] = condition.value
        if values.keys() != {"program_id", "course_id"}:
            return None
        return MetricStep(key, dataset, (values["program_id"], values["course_id"]))
    if shape in {"as_of", "cohort"}:
        if len(goal.periods) != 1:
            return None
        period, = goal.periods
        if period.end_exclusive is None:
            return None
        if shape == "as_of":
            end = period.end_exclusive
            if (period.start is not None or remaining != [
                    FilterCondition("observed_on", Op.LT, end.isoformat())]):
                return None
            return MetricStep(key, dataset, ((end - timedelta(days=1)).isoformat(),))
        start, end = period.start, period.end_exclusive
        if (start is None or start.month != 1 or start.day != 1
                or end != start.replace(year=start.year + 1)
                or remaining != [FilterCondition("graduated_on", Op.GTE, start.isoformat()),
                                  FilterCondition("graduated_on", Op.LT, end.isoformat())]):
            return None
        return MetricStep(key, dataset, (str(start.year),))
    args = (read.limit,) if shape == "ranking" else ()
    if shape in {"skill", "skill_filters", "monthly", "comparison", "witness"}:
        field = "skill_id" if shape == "witness" else "skills"
        candidates = [condition for condition in remaining if isinstance(condition, FilterCondition)
                      and condition.field == field and condition.operator == Op.EQ]
        if len(candidates) != 1:
            return None
        condition = candidates[0]
        if not any(entity.field == field and entity.dataset == dataset
                   and entity.canonical == condition.value for entity in goal.entities):
            return None
        remaining.remove(condition)
        args = (condition.value,)

    if shape in {"window", "monthly", "comparison"}:
        if len(goal.periods) != (2 if shape == "comparison" else 1):
            return None
        windows = []
        for period in goal.periods:
            if not period.start or not period.end_exclusive or period.start >= period.end_exclusive:
                return None
            windows.append(tuple(FilterCondition("published_at", op, day.isoformat())
                                 for day, op in ((period.start, Op.GTE), (period.end_exclusive, Op.LT))))
        if shape == "comparison":
            union = FilterGroup(FilterLogic.OR, tuple(FilterGroup(FilterLogic.AND, window)
                                                      for window in windows))
            if union in remaining:
                remaining.remove(union)
                windows = []
        for window in windows:
            for condition in window:
                if condition not in remaining:
                    return None
                remaining.remove(condition)
        first, last = goal.periods[0], goal.periods[-1]
        if not 0 < (last.end_exclusive - first.start).days <= 3660:
            return None
        if shape == "window":
            args += (first.start.isoformat(), first.end_exclusive.isoformat())
        else:
            if any(period.start.day != 1 or period.end_exclusive.day != 1 for period in goal.periods):
                return None
            if shape == "comparison":
                if first.end_exclusive > last.start or any(
                    (period.end_exclusive - timedelta(days=1)).month != period.start.month
                    or (period.end_exclusive - timedelta(days=1)).year != period.start.year
                    for period in goal.periods
                ):
                    return None
                args += (first.start.isoformat()[:7], last.start.isoformat()[:7])
            else:
                args += (first.start, (last.end_exclusive - timedelta(days=1)).replace(day=1))
    elif goal.periods and shape != "skill_filters":
        return None

    if shape != "skill_filters" and remaining:
        return None
    if shape == "skill_filters":
        if set(_fields(remaining)) & {"skills", "raw_skill_labels", "skill_count"}:
            return None
        args = (key[0], *args)
    return MetricStep(key, dataset, args, tuple(remaining))


def execute_metric(step, access, relationships, budget):
    _, shape, reader, dependency = _DISPATCH[step.key]
    if shape == "window" and step.args == (step.key[0],):
        return service.read_all_publication_years(access, step.key[0], budget=budget)
    inputs = {"access": (access,), "relationship": (relationships,), "both": (access, relationships)}
    options = {"filters": step.filters} if shape == "skill_filters" else {}
    if dependency == "legacy":
        return reader(access, step.key[0], step.args,
                      aliases=get_metric(*step.key).source_aliases, budget=budget)
    if shape == "gap_ranking":
        return reader(access, relationships, limit=step.args[0], budget=budget)
    if shape == "ranking":
        options["limit"] = step.args[0]
        return reader(access, budget=budget, **options)
    result = reader(*inputs[dependency], *step.args, budget=budget, **options)
    if shape == "monthly" and result["status"] != "unavailable":
        name = step.key[0]
        selected = result["months"] if name == "demand_score" else result["average_demand_score"]
        result = {**result, "result": selected,
                  "status": "computed" if result["computable_months"] else "not_computable"}
    return result
