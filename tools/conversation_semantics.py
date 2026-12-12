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
    parts = value.split()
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


def ground_entities(spans, dataset, access):
    from tools.analytical_access import ReadRequest
    from tools.analytics_engine.models import FilterCondition, FilterOperator
    from tools.dataset_registry import get_operational_contract
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
    from tools.semantic_relationships import CATALOG
    field = {IRAN_CE_POSTINGS_ID: "skills", CATALOG: "course_id"}.get(dataset)
    if not field or access is None:
        return ()
    if field not in get_operational_contract(dataset)["fields"]:
        return ()
    grounded = []
    for span in dict.fromkeys(spans):
        canonical = span.casefold() if field == "skills" else span
        result = access.execute(ReadRequest(dataset, "count", filters=(
            FilterCondition(field, FilterOperator.EQ, canonical),)))
        if result.complete and result.status == "success" and result.data.get("total_documents", 0) > 0:
            grounded.append(GroundedEntity(span, canonical, dataset, field, result.trace_id))
    return tuple(grounded)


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
        # A model-proposed metric may denote a different grain or even a reference-only pool.
        # Promote only explicitly named contracts until their natural-language grounding is verified.
        named_ids = set(re.findall(r"[a-z][a-z0-9_]*", turn.message.original.casefold()))
        metrics = tuple(pair for pair, contract in METRIC_REGISTRY.items()
                        if model and pair[0] in model.metrics and pair[0] in named_ids
                        and contract.scope == "operational")
        return cls("1.0", turn.conversation_id, turn.request_id, turn.message.language,
                   model.intents if model else (turn.intent,), turn.status, "operational",
                   turn.handoff.dataset if turn.handoff else None, model.entities if model else (),
                   model.constraints if model else (), metrics, tuple(r for r in model.relationships if r in named_ids) if model else (),
                   tuple(periods), tuple(unresolved))
