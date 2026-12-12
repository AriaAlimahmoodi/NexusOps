"""Planner-facing semantics. Proposed values remain separate from authorized reads."""
from calendar import month_name, month_abbr
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re

from tools.metric_registry import METRIC_REGISTRY

@dataclass(frozen=True)
class Period:
    start: date | None
    end_exclusive: date | None

def interpret_period(text: str, now: datetime) -> Period | None:
    if now.utcoffset() is None:
        raise ValueError("A timezone-aware reference is required.")
    value = text.strip().casefold()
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
        metrics = tuple(pair for pair in METRIC_REGISTRY if model and pair[0] in model.metrics)
        return cls("1.0", turn.conversation_id, turn.request_id, turn.message.language,
                   model.intents if model else (turn.intent,), turn.status, "operational",
                   turn.handoff.dataset if turn.handoff else None, model.entities if model else (),
                   model.constraints if model else (), metrics, model.relationships if model else (),
                   tuple(periods), tuple(unresolved))
