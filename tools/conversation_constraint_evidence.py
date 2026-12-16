"""Preserve explicit constraint evidence before handing a turn to execution.

Evidence cues do not select datasets or authorize reads. A narrow recovery
may fill a unique registered date slot from one literal absolute period;
unsupported or ambiguous language remains unresolved.
"""
from calendar import month_abbr, month_name
from datetime import datetime, timezone
import re

from tools.conversation_calendar import MONTHS
from tools.conversation_gateway import source_span
from tools.conversation_semantics import interpret_period

_MONTH = "|".join(re.escape(month) for month in (
    *filter(None, month_name), *filter(None, month_abbr), *MONTHS,
    *"ژانویه فوریه مارس آوریل مه ژوئن ژوئیه اوت سپتامبر اکتبر نوامبر دسامبر".split(),
))
_YEAR = r"\d{4}(?:[-/]\d{1,2}[-/]\d{1,2})?"
_DATE = rf"(?:\b(?:{_MONTH})\s+)?{_YEAR}(?![\w-])"
_TEMPORAL_CUE = (
    r"(?<!\w)(?:published\s+)?(?:in|during|from|before|after|between|"
    r"publication year|سال انتشار|در(?:\s+سال)?|طی|از|پیش از|پس از)\s+"
)
_TIME = re.compile(
    rf"{_TEMPORAL_CUE}(?P<period>(?:{_DATE}|(?:{_MONTH})(?=\s+(?:to|through|تا)))"
    rf"(?:\s+(?:to|through|تا|and|و|or|یا)\s+{_DATE})?)", re.IGNORECASE,
)
_EXCLUSION = (r"exclud(?:e[sd]?|ing)|without(?:\s+mentioning)?|except(?:\s+for)?|"
              r"(?:do\s+not|don['’]t)\s+(?:include|mention|require)|بدون|فاقد|به جز|به استثنای")
_INCLUSION = (r"mention(?:s|ed|ing)?|requir(?:e[sd]?|ing)|includ(?:e[sd]?|ing)|"
              r"with\s+skills?|با مهارت|شامل|دارای")
_FILTER_CUE = re.compile(
    rf"(?<!\w)(?:(?P<negative>{_EXCLUSION})|(?P<positive>{_INCLUSION}))(?!\w)", re.IGNORECASE,
)
_LIST = re.compile(r"\s*(,|،)\s*|\s+(and|or|و|یا)\s+", re.IGNORECASE)
_BOUNDARY = re.compile(
    r"[;؛?!؟]|\.(?:\s|$)|\s+را(?:\s|$)|"
    r"\s+(?:but|اما|ولی|and separately|و جداگانه)\s+",
    re.IGNORECASE,
)
_QUOTED = re.compile(r'"[^"\n]*"|«[^»\n]*»|`[^`\n]*`')
_FORMAT = re.compile(
    r"(?:an?\s+|the\s+)?(?:(?:brief|short)\s+)?(?:tables?|charts?|bullets?|"
    r"explanations?|totals?|counts?|summar(?:y|ies)|guessing|"
    r"commentary|formatting|جدول|نمودار|توضیح)(?:\s|$)", re.IGNORECASE,
)
_FIELD_LABEL = re.compile(r"^(?:(?:job field|skills?|مهارت)\s+)", re.IGNORECASE)


def _contains(text, value):
    try:
        source_span(text, value)
        return True
    except ValueError:
        return False


def _unquoted(text):
    return _QUOTED.sub(lambda match: " " * len(match[0]), text).replace("\u200c", " ")


def _date_evidence(text, now):
    unquoted = _unquoted(text)
    for match in _TIME.finditer(unquoted):
        span = match["period"].strip()
        cue = match[0][:match.start("period") - match.start()].casefold().split()
        if cue[-1:] in (["before"], ["after"]):
            span = cue[-1] + " " + span
        elif cue[-2:] in (["پیش", "از"], ["پس", "از"]):
            span = " ".join(cue[-2:]) + " " + span
        try:
            period = interpret_period(span, now)
        except (ValueError, OverflowError):
            period = None
        # A plain calendar cue may refer to another registered time field.
        # An explicit publication cue cannot be satisfied by an observation date.
        prefix = unquoted[max(0, match.start() - 24):match.start("period")]
        suffix = unquoted[match.end():match.end() + 24]
        publication = bool(re.search(r"\bpublish(?:ed|ing|ation)?\b|انتشار|منتشر",
                                     prefix, re.I) or re.match(r"\s+منتشر", suffix))
        yield span, period, publication


def _filter_evidence(text):
    """Recognize explicit membership cues and simple coordinated operands."""
    unquoted = _unquoted(text)
    cues = list(_FILTER_CUE.finditer(unquoted))
    for index, cue in enumerate(cues):
        end = cues[index + 1].start() if index + 1 < len(cues) else len(text)
        boundaries = (pattern.search(unquoted, cue.end(), end) for pattern in (_BOUNDARY, _TIME))
        boundary = min((item for item in boundaries if item), key=lambda item: item.start(), default=None)
        if boundary:
            end = boundary.start()
        operand = text[cue.end():end].strip(" \t\r\n.,،:؛?")
        join = re.search(r"\s+(and|or|but|و|یا|اما|ولی)$", operand, re.I)
        if boundary and boundary[0].strip().casefold() in {"but", "اما", "ولی"}:
            join_logic = "and"
        else:
            join_logic = ("or" if join[1].casefold() in {"or", "یا"} else "and") if join else None
        operand = re.sub(r"\s+(?:but|and|or|و|یا|اما|ولی|please)$", "", operand, flags=re.IGNORECASE)
        operand = re.sub(r"^(?:both|either|هر دو)\s+", "", _FIELD_LABEL.sub("", operand), flags=re.I)
        if re.search(r"\bin (?:your|the) (?:answer|response|output)$", operand, re.I):
            continue
        if _FORMAT.fullmatch(operand) or re.match(r"^(?:by|in|as)\s", operand, re.I):
            continue
        chunks = []
        cursor = 0
        separators = []
        for connector in _LIST.finditer(_unquoted(operand)):
            chunks.append(operand[cursor:connector.start()])
            cursor = connector.end()
            separators.append((connector[1] or connector[2]).casefold())
        chunks.append(operand[cursor:])
        values = tuple(_FIELD_LABEL.sub("", part.strip(" \t\"«»`'")) for part in chunks if part.strip())
        negative = bool(cue["negative"])
        # A single exclusion cue over a list excludes each member. For
        # inclusion, an explicit disjunction must remain a disjunction.
        disjunction = bool({"or", "یا"}.intersection(separators))
        conjunction = bool({"and", "و"}.intersection(separators))
        if disjunction and conjunction:
            # There is no unambiguous single Boolean operator for this list.
            logic = "mixed"
        elif len(values) > 1:
            logic = "or" if disjunction and not negative else "and"
        else:
            logic = None
        yield ("neq" if negative else "eq"), values, logic, join_logic


def _covered_period(required, proposal, goal):
    span, period, publication = required
    if publication and proposal.get("date_field") != "published_at":
        return False
    if period is None:
        # Comparison periods use the existing resolver's paired-month
        # contract rather than the single-interval normalizer.
        return (proposal.get("metric") == "demand_growth" and len(goal.periods) == 2
                and _contains(proposal.get("date_span", ""), span))
    if period in goal.periods:
        return True
    # The registered two-month comparison can describe the same contiguous
    # range as two distinct windows. Never fill gaps between unrelated dates.
    if proposal.get("metric") == "demand_growth" and len(goal.periods) == 2:
        first, last = goal.periods
        return (first.end_exclusive == last.start and period.start == first.start
                and period.end_exclusive == last.end_exclusive)
    return False


def recover_unambiguous_period(text, proposals):
    """Restore one explicit period only when its registry date field is unique.

    This is a narrow completion step for a model omission, not a sentence
    planner: it reuses the same literal temporal evidence and period parser
    used by the preservation guard. Ambiguous dates, scopes, fields, and
    multi-goal turns remain untouched and therefore fail closed downstream.
    """
    if not isinstance(proposals, list) or len(proposals) != 1:
        return proposals, None
    proposal = proposals[0]
    if not isinstance(proposal, dict) or proposal.get("scope") != "operational":
        return proposals, None
    if proposal.get("date_span") or proposal.get("date_field"):
        return proposals, None
    try:
        from tools.conversation_gateway import OPERATION_CONTRACTS, source_span
        operation = proposal.get("operation")
        if operation not in OPERATION_CONTRACTS or "date_field" not in OPERATION_CONTRACTS[operation].slots:
            return proposals, None
        clause = source_span(text, proposal.get("goal_span", ""))
        # _TIME recognizes only explicit absolute calendar spans. A fixed
        # aware clock keeps this repair independent of wall-clock settings;
        # relative periods are deliberately not recoverable here.
        parse_clock = datetime(2000, 1, 1, tzinfo=timezone.utc)
        evidence = list(_date_evidence(clause, parse_clock))
        if len(evidence) != 1 or evidence[0][1] is None:
            return proposals, None
        span, period, publication = evidence[0]
        # A period recognized inside a goal must also be unique at turn level;
        # otherwise its association with this single goal is ambiguous.
        turn_evidence = list(_date_evidence(text, parse_clock))
        if len(turn_evidence) != 1 or turn_evidence[0] != evidence[0]:
            return proposals, None
        from tools.dataset_registry import get_operational_contract, operational_dataset_ids
        dataset = proposal.get("dataset", "")
        # Do not consult dynamic registry storage as part of this bounded repair.
        if dataset not in operational_dataset_ids():
            return proposals, None
        fields = get_operational_contract(dataset)["fields"]
        date_fields = [name for name, spec in fields.items()
                       if spec.get("type") == "date" and "filter" in spec.get("roles", ())]
        if publication:
            candidates = [name for name in date_fields
                          if re.search(r"publish|publication", name, re.I)]
        else:
            candidates = date_fields
        if len(candidates) != 1:
            return proposals, None
        recovered = dict(proposal)
        filters = proposal.get("filters")
        # A count sometimes expresses a date window as one equality filter.
        # Translate it only when the literal evidence and both boundaries
        # agree with the publication period independently found in the turn.
        if (operation == "count" and publication and isinstance(filters, list)
                and len(filters) == 1 and isinstance(filters[0], dict)
                and set(filters[0]) == {"field", "operator", "value", "evidence"}):
            item = filters[0]
            if (item["field"] == candidates[0] and item["operator"] == "eq"
                    and isinstance(item["value"], str)
                    and source_span(clause, item["evidence"]) == source_span(clause, span)
                    and interpret_period(item["value"], parse_clock) == period):
                recovered.pop("filters")
        recovered["date_field"] = candidates[0]
        recovered["date_span"] = span
        return [recovered], {"field": candidates[0], "span": span}
    except (KeyError, TypeError, ValueError, OverflowError):
        return proposals, None


def _matches_operand(item, operator, value):
    actual = {"contains": "eq", "not_contains": "neq"}.get(item["operator"], item["operator"])
    candidate = item["value"]
    return actual == operator and _contains(value, candidate) and _contains(candidate, value)


def _covered_filter(required, proposal):
    operator, values, logic, _ = required
    if not values or logic and proposal.get("logic", "and") != logic:
        return False
    return all(any(_matches_operand(item, operator, value)
                   for item in proposal.get("filters", [])) for value in values)


def _consistent_filter_logic(evidence, proposal):
    """Check contradictions and unrequested ways for a document to match."""
    items = proposal.get("filters", [])
    if len(items) < 2:
        return True
    if proposal.get("logic", "and") != "or":
        return not any(
            item["field"] == other["field"] and _matches_operand(item, "eq", other["value"])
            and _matches_operand(other, "neq", item["value"])
            for item in items for other in items
        )
    requested_or = any(req[2] == "or" or (req[3] == "or" and index + 1 < len(evidence))
                       for index, req in enumerate(evidence))
    return requested_or and all(
        any(_matches_operand(item, operator, value)
            for operator, values, _, _ in evidence for value in values)
        for item in items
    )


def preserves_material_constraints(text, proposals, goals, now):
    """Require explicit evidence to survive in its own validated goal."""
    ready = [(proposal, goal) for proposal, goal in zip(proposals, goals) if goal.planner_ready]
    if not ready:
        return True

    def covered(clause, candidates, *, check_joins=True):
        for period in _date_evidence(clause, now):
            if not any(_covered_period(period, proposal, goal) for proposal, goal in candidates):
                return False
        filters = list(_filter_evidence(clause))
        if check_joins and filters:
            if not all(_consistent_filter_logic(filters, proposal) for proposal, _ in candidates):
                return False
            for current, following in zip(filters, filters[1:]):
                join = current[3]
                if join and not any(
                    proposal.get("logic", "and") == join
                    and _covered_filter(current, proposal) and _covered_filter(following, proposal)
                    for proposal, _ in candidates
                ):
                    return False
        for required in filters:
            if not any(_covered_filter(required, proposal) for proposal, _ in candidates):
                return False
        return True

    if len(proposals) == 1:
        return covered(text, ready)
    # Check individual clauses as well as orphan evidence outside model spans.
    return (all(covered(proposal["goal_span"], [(proposal, goal)]) for proposal, goal in ready)
            and covered(text, ready, check_joins=False))
