"""Planner-facing semantics. Proposed values remain separate from authorized reads."""
from calendar import month_name, month_abbr
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re

from tools.conversation_calendar import civil_date, new_year, MONTHS
from tools.metric_registry import METRIC_REGISTRY

@dataclass(frozen=True)
class Period:
    start: date | None
    end_exclusive: date | None

def interpret_period(text: str, now: datetime) -> Period | None:
    if now.utcoffset() is None:
        raise ValueError("A timezone-aware reference is required.")
    value = text.strip().casefold()
    value = value.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك", "01234567890123456789یک"))
    if value in {"سال آینده", "سال بعد", "پارسال", "سال گذشته"}:
        year = now.year - 621
        if now.date() < new_year(year):
            year -= 1
        year += 1 if value in {"سال آینده", "سال بعد"} else -1
        return Period(new_year(year), new_year(year+1))
    if value == "next year":
        return Period(date(now.year+1, 1, 1), date(now.year+2, 1, 1))
    for prefix, before in (("after ", False), ("before ", True), ("پس از ", False), ("پیش از ", True)):
        if value.startswith(prefix):
            endpoint = interpret_period(value[len(prefix):], now)
            if endpoint and endpoint.start and endpoint.end_exclusive:
                return Period(None, endpoint.start) if before else Period(endpoint.end_exclusive, None)
            return None
    range_match = re.fullmatch(r"(?:from |از )?(.+?) (?:to|through|تا|–) (.+)", value)
    if range_match:
        left, right = range_match.groups()
        if not re.search(r"[0-9]{4}", left) and (year := re.search(r"[0-9]{4}$", right)):
            left += " " + year[0]
        start, end = interpret_period(left, now), interpret_period(right, now)
        if start and end and start.start and end.start and start.start <= end.start:
            return Period(start.start, end.end_exclusive)
        return None
    gregorian_fa = "ژانویه فوریه مارس آوریل مه ژوئن ژوئیه اوت سپتامبر اکتبر نوامبر دسامبر".split()
    parts = value.split()
    if len(parts) == 2 and parts[0] in gregorian_fa:
        return interpret_period(month_name[gregorian_fa.index(parts[0])+1] + " " + parts[1], now)
    if len(parts) == 2 and parts[0] in MONTHS and parts[1].isdigit():
        year, month = int(parts[1]), MONTHS.index(parts[0])+1
        return Period(civil_date(year, month), civil_date(year + (month==12), month % 12 + 1))
    persian = re.fullmatch(r"(1[345][0-9]{2})(?:[-/]([0-9]{1,2})[-/]([0-9]{1,2}))?", value)
    if persian:
        year = int(persian[1])
        if persian[2] is None:
            return Period(new_year(year), new_year(year+1))
        day = civil_date(year, int(persian[2]), int(persian[3]))
        return Period(day, day + timedelta(days=1))
    if value == "last year":
        return Period(date(now.year-1, 1, 1), date(now.year, 1, 1))
    if value in {"last three months", "last 3 months", "سه ماه گذشته"}:
        index = now.year * 12 + now.month - 1 - 3
        return Period(date(index // 12, index % 12 + 1, 1), date(now.year, now.month, 1))
    if re.fullmatch(r"[0-9]{4}", value) and 1583 <= int(value) < 9999:
        return Period(date(int(value), 1, 1), date(int(value)+1, 1, 1))
    if re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) and int(value[:4]) >= 1583:
        day = date.fromisoformat(value)
        return Period(day, day + timedelta(days=1))
    match = re.fullmatch(r"([a-z]+) ([0-9]{4})", value)
    if match and 1583 <= int(match[2]) < 9999:
        for i in range(1, 13):
            if match[1] in (month_name[i].lower(), month_abbr[i].lower()):
                year = int(match[2])
                return Period(date(year, i, 1), date(year + (i == 12), i % 12 + 1, 1))
    return None

def explicit_reference(text):
    """Recognize explicit reference requests; authorization remains in the Phase 2 scope resolver."""
    from tools.dataset_registry import DATASET_PROFILES, resolve_scope
    tokens = set(re.findall(r"[\w]+", text.casefold()))
    if not tokens & {"reference", "training", "مرجع", "آموزشی"}:
        return None
    ids = set(DATASET_PROFILES) & tokens
    classes = {cl for cl, words in (("real", {"real", "واقعی"}), ("synthetic", {"synthetic", "مصنوعی"}))
               if tokens & words}
    if len(ids) != 1 or len(classes) != 1:
        return ("reference", None, None)
    dataset, classification = ids.pop(), classes.pop()
    try:
        resolve_scope("reference", dataset_id=dataset, classification=classification)
    except ValueError:
        return ("reference", None, None)
    return ("reference", dataset, classification)


@dataclass(frozen=True)
class GroundedEntity:
    source: str
    canonical: str
    dataset: str
    field: str
    trace_id: str


def operational_entity_source(text):
    """Infer a source only when the explicitly requested subject identifies one."""
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
    from tools.semantic_relationships import CATALOG

    routes = (
        (IRAN_CE_POSTINGS_ID, "skills", r"\b(?:job ads?|job postings?|vacancies)\b|آگهی[‌ ]های? استخدام|آگهی استخدام"),
        (CATALOG, "course_id", r"\bcourse (?:id|code)\b|کد درس"),
        (CATALOG, "program_id", r"\b(?:national program id|program code)\b|کد برنامه ملی"),
        (CATALOG, "specialization", r"\b(?:msc|master.s) specialization\b|گرایش کارشناسی ارشد"),
        (CATALOG, "study_level", r"\bdegree level\b|مقطع تحصیلی"),
    )
    choices = [(dataset, field) for dataset, field, pattern in routes if re.search(pattern, text.casefold())]
    return choices[0] if len(choices) == 1 else None


def ground_entities(spans, dataset, access, *, field=None):
    from tools.analytical_access import ReadRequest
    from tools.analytics_engine.models import FilterCondition, FilterOperator
    from tools.dataset_registry import get_operational_contract
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
    from tools.semantic_relationships import CATALOG
    allowed = {IRAN_CE_POSTINGS_ID: ("skills", "job_field"),
               CATALOG: ("course_id", "program_id", "specialization", "study_level")}
    fields = allowed.get(dataset, ())
    if fields and field is None:
        field = fields[0]
    if field not in fields:
        return ()
    if not field or access is None:
        return ()
    if field not in get_operational_contract(dataset)["fields"]:
        return ()
    candidates = tuple((span, span.casefold() if field in {"skills", "job_field", "specialization", "study_level"} else span)
                       for span in dict.fromkeys(spans))
    if not candidates or len(candidates) > 8:
        return ()
    result = access.execute(ReadRequest(dataset, "counts", facets=tuple(
        (str(i), FilterCondition(field, FilterOperator.EQ, canonical))
        for i, (_, canonical) in enumerate(candidates))))
    if not result.complete or result.status != "success":
        return ()
    counts = result.data.get("counts", {})
    return tuple(GroundedEntity(span, canonical, dataset, field, result.trace_id)
                 for i, (span, canonical) in enumerate(candidates)
                 if counts.get(str(i), 0) > 0
                 and (field != "course_id" or counts[str(i)] == 1))



# Surface forms for established definitions with materially specific semantics.
_METRIC_TERMS = {
    "peak_year": ("peak publication year", "سال اوج انتشار"),
    "mean_satisfaction_1_to_5": ("average course satisfaction", "میانگین رضایت از درس"),
    "employment_rate_pct_among_observed": (
        "employment rate among observed follow-ups", "نرخ اشتغال در پیگیری های مشاهده شده"),
    "documented_content_alignment": ("documented content alignment", "همسویی مستند محتوا"),
}
_RELATION_TERMS = {
    "episode_prior_path": ("linked prior degree episode", "دوره تحصیلی قبلی پیوندخورده"),
    "course_witness": ("documented syllabus evidence for a course", "شواهد مستند سرفصل درس"),
}


def named_contracts(text, terms):
    for identifier, phrases in terms.items():
        if any(re.search(r"(?<!\w)" + re.escape(phrase) + r"(?!\w)", text) for phrase in (identifier, *phrases)):
            yield identifier


def posting_count_plan(message, model, entities, now):
    """Recognize a bounded, fully consumed posting-count request with one skill."""
    from tools.analytical_access import ReadRequest, validate_read_request
    from tools.analytics_engine.models import FilterCondition, FilterOperator as Op
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

    if not model or tuple(model.intents) != ("count",) or len(entities) != 1:
        return None
    entity, = entities
    if entity.dataset != IRAN_CE_POSTINGS_ID or entity.field != "skills":
        return None
    skill = re.escape(entity.source)
    text = message.strip().rstrip("?؟.").strip()
    match = re.fullmatch(
        r"(?:how many|count) (?:job postings|job ads) "
        r"(?P<operator>mention(?:ing)?|with|without|excluding) " + skill +
        r"(?: (?:in|during) (?P<period>.+))?", text, re.IGNORECASE)
    if not match:
        match = re.fullmatch(
            r"چند آگهی استخدام (?P<operator>با|بدون) " + skill +
            r"(?: در (?P<period>.+?))? (?:بود|وجود داشت|منتشر شد)", text, re.IGNORECASE)
    if not match:
        return None
    excluded = match["operator"].casefold() in {"without", "excluding", "بدون"}
    filters = [FilterCondition("skills", Op.NEQ if excluded else Op.EQ, entity.canonical)]
    if match["period"]:
        try:
            period = interpret_period(match["period"], now)
        except (ValueError, OverflowError):
            return None
        if not period:
            return None
        if period.start:
            filters.append(FilterCondition("published_at", Op.GTE, period.start.isoformat()))
        if period.end_exclusive:
            filters.append(FilterCondition("published_at", Op.LT, period.end_exclusive.isoformat()))
    request = ReadRequest(IRAN_CE_POSTINGS_ID, "count", filters=tuple(filters))
    validate_read_request(request)
    return request


@dataclass(frozen=True)
class GoalSlots:
    intent: str
    entity_spans: tuple[str, ...]
    constraint_spans: tuple[str, ...]
    status: str = "needs_clarification"
    dataset: str | None = None
    classification: str | None = None
    filters: tuple = ()


@dataclass(frozen=True)
class SemanticRequest:
    version: str
    conversation_id: str
    request_id: str
    language: str
    intents: tuple[str, ...]
    status: str
    scope: str
    dataset: str | None
    proposed_entities: tuple[str, ...]
    constraint_spans: tuple[str, ...]
    metric_versions: tuple[tuple[str, str], ...]
    relationships: tuple[str, ...]
    periods: tuple[Period, ...]
    unresolved_periods: tuple[str, ...]

    grounded_entities: tuple[GroundedEntity, ...] = ()
    classification: str | None = None
    filters: tuple = ()

    @property
    def unresolved_entities(self):
        resolved = {entity.source for entity in self.grounded_entities}
        return tuple(span for span in self.proposed_entities if span not in resolved)

    @property
    def goal_slots(self):
        goals = self.analytical_goals
        if len(goals) != 1:
            return tuple(GoalSlots(goal, (), ()) for goal in goals)
        return (GoalSlots(goals[0], self.proposed_entities, self.constraint_spans, self.status,
                          self.dataset, self.classification, self.filters),)

    @property
    def clarification_reasons(self):
        reasons = []
        if self.unresolved_entities:
            reasons.append("unresolved_entities")
        if self.unresolved_periods:
            reasons.append("unresolved_periods")
        if len(self.analytical_goals) > 1 and (self.proposed_entities or self.constraint_spans):
            reasons.append("ambiguous_goal_slots")
        if self.status == "needs_clarification" and not reasons:
            reasons.append("incomplete_analytical_request")
        return tuple(reasons)

    @property
    def dialogue_acts(self):
        return tuple(goal for category, goal in self.goal_hierarchy if category == "dialogue")

    @property
    def analytical_goals(self):
        return tuple(goal for category, goal in self.goal_hierarchy if category == "analytical")

    @property
    def goal_hierarchy(self):
        dialogue = {"greeting", "thanks", "cancel", "resume", "correction", "clarification"}
        general = {"general", "identity", "capabilities"}
        analytical = {"count", "analysis", "forecast", "compare", "rank"}
        return tuple(("dialogue" if goal in dialogue else "general" if goal in general else
                      "analytical" if goal in analytical else "unsupported", goal) for goal in self.intents)

    @classmethod
    def from_turn(cls, turn, now):
        model = turn.model_call
        periods, unresolved = [], []
        for span in model.periods if model else ():
            try:
                period = interpret_period(span, now)
            except (ValueError, OverflowError):
                period = None
            if period:
                periods.append(period)
            else:
                unresolved.append(span)
        text = turn.message.normalized.casefold()
        analytical = model and any(goal in {"analysis", "count", "rank", "compare"} for goal in model.intents)
        named_metrics = set(named_contracts(text, _METRIC_TERMS))
        named_metrics.update(re.findall(r"[a-z][a-z0-9_]*", text))
        metrics = tuple(pair for pair, contract in METRIC_REGISTRY.items()
                        if analytical and pair[0] in named_metrics and contract.scope == "operational"
                        and (pair[0] in model.metrics or pair[0] in _METRIC_TERMS))
        from tools.semantic_relationships import list_relationships
        named_relationships = set(named_contracts(text, _RELATION_TERMS))
        relationships = tuple(name for name in list_relationships() if analytical and
                              (name in named_relationships or (name in model.relationships and
                               name in text.split())))
        return cls("1.0", turn.conversation_id, turn.request_id, turn.message.language,
                   model.intents if model else (turn.intent,), turn.status, "operational",
                   turn.handoff.dataset if turn.handoff else None, model.entities if model else (),
                   model.constraints if model else (), metrics, relationships,
                   tuple(periods), tuple(unresolved))
