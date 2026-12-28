"""Preserve explicit constraint evidence before handing a turn to execution.

Evidence cues do not select datasets or authorize reads. A narrow recovery
may fill a unique registered date slot from one literal absolute period;
unsupported or ambiguous language remains unresolved.
"""
from calendar import month_abbr, month_name, monthrange
from datetime import date, datetime, timezone
import json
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
    r"publication year|سال انتشار|سال میلادی|در(?:\s+سال)?|طی|از|پیش از|پس از)\s+"
)
_TIME = re.compile(
    rf"{_TEMPORAL_CUE}(?:(?:calendar\s+year\s+)|(?:سال\s+تقویمی\s*))?"
    rf"(?P<period>(?:{_DATE}|(?:{_MONTH})(?=\s+(?:to|through|تا)))"
    rf"(?:\s+(?:to|through|تا|and|و|or|یا)\s+{_DATE})?)", re.IGNORECASE,
)
_EXCLUSION = (r"exclud(?:e[sd]?|ing)|without(?:\s+mentioning)?|except(?:\s+for)?|"
              r"(?:(?:do|does|did)\s+not|don['’]t)\s+(?:include|mention|require|contain)|بدون|فاقد|به جز|به استثنای|"
              r"ندار(?:د|ند|ن|ید)|نداشته(?:اند|باشند)")
_INCLUSION = (r"mention(?:s|ed|ing)?|requir(?:e[sd]?|ing)|includ(?:e[sd]?|ing)|"
              r"(?:(?:that|which)\s+)?list(?:s|ed|ing)?|"
              r"with\s+skills?|related\s+to|"
              r"با مهارت|شامل|دارای|مربوط به|مرتبط با|استفاده(?:\s+از)?")
_FILTER_CUE = re.compile(
    rf"(?<!\w)(?:(?P<negative>{_EXCLUSION})|(?P<positive>{_INCLUSION}))(?!\w)", re.IGNORECASE,
)
_LIST = re.compile(r"\s*(,|،)\s*|\s+(and|or|و|یا)\s+", re.IGNORECASE)
_BOUNDARY = re.compile(
    r"[;؛?!؟]|\.(?:\s|$)|\s+را(?:\s|$)|"
    r"\s+(?:هستند|هست|بودند|بوده(?:‌|\s*)است|منتشر\s+شده(?:‌|\s*)است|"
    r"انتشار\s+یافته(?:‌|\s*)است|است|از\s+(?:کل|همه))(?=\s|[؟?!.,،؛;]|$)|"
    r"\s+(?:but|اما|ولی|and separately|و جداگانه)\s+|"
    r",\s*(?:keep(?:ing)?|leav(?:e|ing))\b|"
    r"\s+(?:in|within|under|across|during|در|روی|ضمن)\s+|"
    r"\s+(?:count|counting|are|were|is|شمارش کن|بشمار|را بشمار|رو بشمار)"
    r"(?:\s*[.,،:؛!?؟])*\s*$",
    re.IGNORECASE,
)
_QUESTION_TAIL = re.compile(
    r"\s+(?:how\s+many|how\s+much|what\s+(?:is|are|was|were)|count\s+(?:them|these|those)|"
    r"چند(?:تا|\s+مورد|\s+عدد)?|چه\s+تعداد|چقدر)(?=\s|[؟?!]|$)", re.I,
)
_QUOTED = re.compile(r'"[^"\n]*"|«[^»\n]*»|`[^`\n]*`')
_FORMAT = re.compile(
    r"(?:an?\s+|the\s+)?(?:(?:brief|short)\s+)?(?:tables?|charts?|bullets?|"
    r"explanations?|totals?|counts?|summar(?:y|ies)|guessing|"
    r"commentary|formatting|جدول|نمودار|توضیح)(?:\s|$)", re.IGNORECASE,
)
_FIELD_LABEL = re.compile(r"^(?:(?:job field|skills?|مهارت)\s+)", re.IGNORECASE)
_TITLE_EXPLICIT = re.compile(r"\b(?:job\s+)?(?:titles?|roles?|positions?)\b|عنوان(?:‌|\s*)(?:شغل|سمت)", re.I)
_JOB_FIELD_EXPLICIT = re.compile(r"\b(?:job\s+field|industry|sector|job\s+category)\b|حوزه(?:‌|\s*)شغلی", re.I)
_POSTING_NOUN = re.compile(
    r"(?<!\w)(?:job\s+)?(?:postings?|adverts?|advertisements?|ads?|jobs?|openings?|آگهی(?:‌های|های)?\s+شغلی)(?!\w)",
    re.I,
)
_EXTERNAL_ACTION_ONLY = re.compile(
    r"^\s*(?:please\s+)?(?:book|pay|purchase|buy|transfer|delete|change|update)\b"
    r".{0,160}(?:\bfor\s+me\b|\bon\s+my\s+behalf\b|[.!?]|$)|"
    r"^\s*(?:لطفاً\s*)?(?:یک\s+)?(?:خرید|تراکنش|پرداخت|رزرو|انتقال|حذف|تغییر)"
    r".{0,120}(?:برای من|از طرف من).{0,80}(?:انجام بده|انجام دهید|بکن|کن|بخر|پرداخت کن|رزرو کن)[.!؟.]*$",
    re.I,
)
_UNDERSPECIFIED_RECORD_ACTION = re.compile(
    r"^\s*(?:please\s+)?(?:process|handle|work\s+on|do\s+something\s+with)\s+"
    r"(?:the\s+)?(?:[0-9۰-۹٠-٩]+\s+)?(?:requested\s+)?(?:records?|rows?|items?)\s*[.!?؟]*\s*$|"
    r"^\s*(?:لطفاً\s*)?(?:پردازش|رسیدگی)\s+(?:به\s+)?"
    r"(?:[0-9۰-۹٠-٩]+\s+)?(?:رکورد|ردیف|مورد)(?:ها)?\s*[.!؟]*\s*$",
    re.I,
)
_NON_ENTITY_MODIFIERS = frozenset({"all", "any", "these", "those", "synthetic", "real", "from",
                                   "in", "on", "with", "by", "for", "to", "of", "at", "از", "در",
                                   "به", "با", "برای", "را", "که", "و", "یا", "count", "how",
                                   "many", "number", "total", "the", "group", "rank", "list", "show",
                                   "return", "select", "sort", "order", "retrieve", "find", "compare",
                                   "process", "analyze", "analyse", "summarize", "summarise"})


def _targets_response(text):
    """Whether a constraint cue modifies the generated response, not data."""
    return bool(re.search(
        r"\b(?:in|within)\s+(?:your|the)\s+(?:answer|response|reply|output)\b|"
        r"(?:در|برای)\s+(?:پاسخ|جواب|خروجی)", _unquoted(text), re.I,
    ))


def _recover_bare_posting_skill_filter(text, goal, filters):
    """Recover a literal skill modifier misclassified by the language model.

    Recovery requires an exact one-token modifier immediately before a generic
    posting noun, a matching model-proposed value (or invented alternatives
    sharing that exact prefix), no explicit title/field cue, and exactly one
    filterable skill field in the selected dataset. Canonical entity grounding
    still verifies the value against the authorized source before readiness.
    """
    if (not isinstance(filters, list) or _targets_response(text) or _TITLE_EXPLICIT.search(text)
            or _JOB_FIELD_EXPLICIT.search(text)):
        return False
    evidence = list(_filter_evidence(text))
    if any(operator == "neq" for operator, *_ in evidence):
        return False
    try:
        from tools.computational_engine.skill_ids import ALIASES, canonical
        aliases = {**ALIASES}
        for label in set(ALIASES.values()):
            aliases.setdefault(label, label)
    except (ImportError, AttributeError):
        return False
    source = _unquoted(text)
    # A skill is eligible only when the user relates it to the posting
    # population, or when it is the bare modifier immediately before the
    # generic posting noun. Registry aliases and canonical IDs constrain the
    # recovery; the existing entity resolver still verifies it against data.
    skill_cue = re.search(r"\bwith\b|\bmention(?:s|ed|ing)?\b|\bcontain(?:s|ing)?\b|"
                          r"\blist(?:s|ed|ing)?\b|"
                          r"با(?:\s+مهارت)?|دارای|مهارت|شامل|حاوی|دار(?:د|ند)|ذکر", source, re.I)
    matched = []
    for alias in sorted(aliases, key=len, reverse=True):
        pattern = (rf"(?<!\w){re.escape(alias)}(?!\w)" if re.fullmatch(r"[\w -]+", alias)
                   else re.escape(alias))
        for match in re.finditer(pattern, source, re.I):
            matched.append((match.start(), match.end(), match.group(0), canonical(alias)))
    # A literal skill name after the field label may be absent from the alias
    # table. The typed resolver must still ground it in the authorized dataset.
    if not matched and goal.get("operation") == "count" and re.search(
            r"\b(?:job\s+)?postings?\b|آگهی", source, re.I):
        labels = list(re.finditer(
            r"(?<!\w)(?:مهارت|skill)\s+([A-Za-z][A-Za-z0-9+#.-]{0,39})(?![\w+#.-])",
            source, re.I,
        ))
        if len(labels) == 1:
            match = labels[0]
            value = match.group(1)
            matched.append((match.start(1), match.end(1), value, canonical(value)))
    canonical_ids = {item[3] for item in matched}
    if len(canonical_ids) != 1 or not skill_cue:
        # Also accept a single registry skill used as a bare modifier directly
        # before a generic posting noun ("SQL postings").
        adjacent = []
        for match in _POSTING_NOUN.finditer(source):
            adjacent.extend(item for item in matched if item[1] <= match.start()
                            and not source[item[1]:match.start()].strip())
            prefix = source[:match.start()].rstrip()
            token = re.search(r"(?P<value>[\w+#.-]+)$", prefix, re.UNICODE)
            if (token and token["value"].casefold() not in _NON_ENTITY_MODIFIERS
                    and not token["value"].isdigit()):
                value = token["value"]
                adjacent.append((token.start("value"), token.end("value"), value, canonical(value)))
        if len({item[3] for item in adjacent}) != 1:
            return False
        matched = adjacent
        canonical_ids = {item[3] for item in matched}
    if len(canonical_ids) != 1:
        return False
    # More than one distinct literal skill is ambiguous, even if aliases
    # happen to resolve to the same canonical identifier.
    literals = {item[2].casefold() for item in matched if item[3] in canonical_ids}
    if len(literals) != 1:
        return False
    candidate = next(item[2] for item in matched if item[3] in canonical_ids)
    if _is_result_limit_number(text, candidate):
        return False
    if filters and not all(isinstance(item, dict) and item.get("operator") == "eq"
                           and item.get("field") not in {"skills", "skill_id"}
                           and isinstance(item.get("value"), str) for item in filters):
        return False
    if len(filters) == 1:
        if (filters[0]["value"].casefold() != candidate.casefold()
                and canonical(filters[0]["value"]) not in canonical_ids):
            return False
    elif len(filters) > 1:
        tokenized = [re.findall(r"[\w+#.-]+", item["value"], flags=re.UNICODE) for item in filters]
        if any(not tokens for tokens in tokenized):
            return False
        shared = []
        for column in zip(*tokenized):
            normalized = [item.casefold() for item in column]
            if len(set(normalized)) != 1:
                break
            shared.append(column[0])
        if not shared or " ".join(shared).casefold() != candidate.casefold():
            return False
    try:
        from tools.dataset_registry import get_operational_contract
        fields = get_operational_contract(goal["dataset"])["fields"]
    except (KeyError, TypeError, ValueError):
        return False
    skill_fields = [name for name in ("skills", "skill_id")
                    if name in fields and "filter" in fields[name].get("roles", ())]
    if len(skill_fields) != 1:
        return False
    filters[:] = [{"field": skill_fields[0], "operator": "eq",
                   "value": candidate, "evidence": candidate}]
    return True


def _has_posting_listing_predicate(text):
    """Match a listing verb attached to a posting noun, allowing a year modifier."""
    source = _unquoted(text)
    for posting in _POSTING_NOUN.finditer(source):
        match = re.search(r"\blist(?:s|ed|ing)?\b", source[posting.end():posting.end() + 72], re.I)
        if match and _posting_listing_gap(source[posting.end():posting.end() + match.start()]):
            return True
    return False


def _posting_listing_gap(gap):
    """Allow only a relative marker and/or a literal year modifier before ``list``."""
    return bool(re.fullmatch(
        r"\s+(?:(?:that|which)\s+)?(?:(?:published\s+)?(?:in|during)\s+\d{4}\s+)?",
        gap, re.I,
    ))


def _is_posting_listing_cue(source, cue_start):
    """Require this exact ``list`` cue to be attached to a posting noun."""
    for posting in _POSTING_NOUN.finditer(source):
        match = re.search(r"\blist(?:s|ed|ing)?\b", source[posting.end():posting.end() + 72], re.I)
        if (match and posting.end() + match.start() == cue_start
                and _posting_listing_gap(source[posting.end():cue_start])):
            return True
    return False


def _recover_explicit_skill_filter_evidence(text, goal, filters):
    """Recover or repair skill filters only from literal inclusion/exclusion evidence."""
    if (_targets_response(text) or _TITLE_EXPLICIT.search(text) or _JOB_FIELD_EXPLICIT.search(text)
            or not isinstance(filters, list)):
        return False
    evidence = list(_filter_evidence(text))
    if not evidence or any(operator not in {"eq", "neq"} or not values or logic == "mixed"
                           for operator, values, logic, _join in evidence):
        return False
    if len(evidence) > 1:
        joins = {join for *_head, join in evidence if join is not None}
        if len(joins) > 1 or any(logic == "or" for _op, _values, logic, _join in evidence):
            return False
    try:
        from tools.dataset_registry import get_operational_contract
        fields = get_operational_contract(goal["dataset"])["fields"]
    except (KeyError, TypeError, ValueError):
        return False
    skill_fields = [name for name in ("skills", "skill_id")
                    if name in fields and "filter" in fields[name].get("roles", ())]
    if len(skill_fields) != 1:
        return False
    recovered = []
    for operator, values, logic, _join in evidence:
        for value in values:
            try:
                literal = source_span(text, value)
            except (TypeError, ValueError):
                return False
            recovered.append({"field": skill_fields[0], "operator": operator,
                              "value": literal, "evidence": literal})
    if filters:
        if all(isinstance(item, dict) and item.get("field") == skill_fields[0]
               and item.get("operator") in {"eq", "neq"}
               and isinstance(item.get("value"), str) and isinstance(item.get("evidence"), str)
               and _contains(text, item["value"]) and _contains(item["evidence"], item["value"])
               for item in filters):
            return False
        # Repair a malformed model skill predicate only when its complete
        # field/polarity set exactly matches explicit user evidence. This
        # cannot remove another field or reverse an exclusion.
        if (len(filters) != len(recovered)
                or any(not isinstance(item, dict) or item.get("field") != skill_fields[0]
                       for item in filters)
                or [item.get("operator") for item in filters] != [item["operator"] for item in recovered]):
            return False
        if all(item.get("value") == expected["value"] and item.get("evidence") == expected["evidence"]
               for item, expected in zip(filters, recovered)):
            return False
        filters[:] = recovered
        if len(recovered) > 1:
            goal["logic"] = "or" if len(evidence) == 1 and evidence[0][2] == "or" else "and"
        return True
    filters.extend(recovered)
    if len(recovered) > 1:
        goal["logic"] = "or" if len(evidence) == 1 and evidence[0][2] == "or" else "and"
    return bool(recovered)


def _repair_filter_evidence_to_literal(text, goal, filters):
    """Repair evidence labels from exact literal values on registered fields."""
    if not isinstance(filters, list) or not filters:
        return False
    try:
        from tools.dataset_registry import get_operational_contract
        from tools.conversation_semantics import PROTECTED_IDENTITY_FIELDS
        fields = get_operational_contract(goal["dataset"])["fields"]
    except (ImportError, KeyError, TypeError, ValueError):
        return False
    changed = False
    for item in filters:
        if (not isinstance(item, dict) or item.get("operator") not in {"eq", "neq"}
                or not isinstance(item.get("field"), str)
                or item["field"] in PROTECTED_IDENTITY_FIELDS
                or item["field"] not in fields
                or "filter" not in fields[item["field"]].get("roles", ())
                or not isinstance(item.get("value"), str)
                or not _contains(text, item["value"])):
            continue
        if not isinstance(item.get("evidence"), str) or item["evidence"].casefold() != item["value"].casefold():
            item["evidence"] = item["value"]
            changed = True
    return changed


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


def _filter_evidence(text, *, retrieval_query=False):
    """Recognize explicit membership cues and simple coordinated operands."""
    unquoted = _unquoted(text)
    cues = []
    for cue in _FILTER_CUE.finditer(unquoted):
        # The verb "list" is a population cue only when directly attached to
        # a posting noun phrase ("postings that list Python"). Elsewhere it
        # commonly requests output rows or formatting and must not become a
        # filter (for example, "List 2 posting identifiers").
        if (cue["positive"] is not None
                and re.search(r"\blist(?:s|ed|ing)?\b", cue["positive"], re.I)
                and not _is_posting_listing_cue(unquoted, cue.start("positive"))):
            continue
        # Negative language about the generated answer is a response
        # instruction, not an exclusion from the analytical population.
        # Detect the target before boundary splitting removes "in your answer".
        answer_target = bool(
            cue["negative"]
            and re.match(r"(?:(?:do|does|did)\s+not|don['’]t)\s+mention\b", cue[0], re.I)
            and re.search(r"\b(?:in|within)\s+(?:your|the)\s+(?:answer|response|reply|output)\s*$",
                          unquoted[cue.start():].rstrip(" .!?؟"), re.I)
        )
        if answer_target:
            continue
        # In a validated content-retrieval operation, "related to" introduces
        # the lexical topic to search, not a population membership predicate.
        # Keep all other inclusion/exclusion cues as typed constraints.
        if (retrieval_query and cue["positive"] is not None
                and re.fullmatch(r"related\s+to|مربوط به|مرتبط با", cue["positive"], re.I)):
            continue
        # ``mentions`` is also the plural noun in phrases such as
        # ``documented skill mentions, with source evidence``.  Treating the
        # words after that noun as filter values would reject a valid request
        # for evidence presentation. An active verb still has an operand
        # (``postings mention Python``), so ignore only a mention cue followed
        # immediately by punctuation or the end of its clause.
        mention_noun = (
            cue["positive"] is not None
            and cue[0].casefold().startswith("mention")
            and (following := re.match(r"\s*([,.;:!?؟؛]|$)", unquoted[cue.end():])) is not None
        )
        if not mention_noun:
            cues.append(cue)
    for index, cue in enumerate(cues):
        # Persian possessive negation commonly places the item before the
        # verb ("که Linux ندارند"), unlike prefix forms such as "بدون Linux".
        # Recover an operand only after an explicit relative-clause marker.
        if cue["negative"] and cue["negative"].startswith(("ندار", "نداشته")):
            prefix = unquoted[:cue.start()]
            reverse = re.search(r"(?:که|that|which)\s+(?P<value>.+?)(?:\s+را)?\s*$", prefix, re.I)
            if reverse:
                operand = text[reverse.start("value"):reverse.end("value")]
                chunks, cursor = [], 0
                for connector in _LIST.finditer(_unquoted(operand)):
                    chunks.append(operand[cursor:connector.start()])
                    cursor = connector.end()
                chunks.append(operand[cursor:])
                values = tuple(_FIELD_LABEL.sub("", part.strip(" \t\"«»`'"))
                               for part in chunks if part.strip())
                if values:
                    yield "neq", values, "and" if len(values) > 1 else None, None
                    continue
        end = cues[index + 1].start() if index + 1 < len(cues) else len(text)
        boundaries = (pattern.search(unquoted, cue.end(), end)
                      for pattern in (_BOUNDARY, _TIME, _QUESTION_TAIL))
        boundary = min((item for item in boundaries if item), key=lambda item: item.start(), default=None)
        if boundary:
            end = boundary.start()
        operand = text[cue.end():end].strip(" \t\r\n.,،:؛?")
        # A superlative over a measure describes ranking, not a population
        # predicate such as a skill name.
        if re.fullmatch(r"(?:بیشترین|کمترین|بالاترین|پایین‌ترین)\s+"
                        r"(?:فراوانی|تقاضا|تعداد|امتیاز)", operand, re.I):
            continue
        # Output requirements are not population filters. In particular,
        # "include limitations/citations from the evidence" is a response
        # instruction and must not be interpreted as a requested data value.
        if re.match(
            r"^(?:limitations?|citat(?:ion|ions)|sources?|references?|caveats?)\s+"
            r"(?:from|in|for)\s+(?:the\s+)?(?:evidence|answer|response|output)\b",
            operand, re.IGNORECASE,
        ):
            continue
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
    from tools.conversation_gateway import source_span

    if proposal.get("date_span") and proposal.get("date_field"):
        try:
            source_span(text, proposal["date_span"])
            existing_periods = list(_date_evidence(
                text, datetime(2000, 1, 1, tzinfo=timezone.utc)
            ))
            if (len(existing_periods) != 1 or existing_periods[0][1] is None
                    or not existing_periods[0][2] or proposal["date_field"] == "published_at"):
                return proposals, None
        except ValueError:
            # Continue only if the text itself has one unambiguous absolute
            # interval; later checks will require the proposed field to match
            # the sole registry candidate.
            pass
    try:
        from tools.conversation_gateway import OPERATION_CONTRACTS
        operation = proposal.get("operation")
        if operation not in OPERATION_CONTRACTS or "date_field" not in OPERATION_CONTRACTS[operation].slots:
            return proposals, None
        clause = source_span(text, proposal.get("goal_span", ""))
        # _TIME recognizes only explicit absolute calendar spans. A fixed
        # aware clock keeps this repair independent of wall-clock settings;
        # relative periods are deliberately not recoverable here.
        parse_clock = datetime(2000, 1, 1, tzinfo=timezone.utc)
        evidence = list(_date_evidence(clause, parse_clock))
        if not evidence:
            # A single-goal adapter can return a short goal_span which omits
            # the temporal phrase entirely. The whole turn is safe here only
            # when the turn contains exactly one parsed absolute period and
            # the proposal contains exactly one goal (checked above). Never
            # attach one of multiple periods or use relative time recovery.
            turn_spans = list(_date_evidence(text, parse_clock))
            if len(turn_spans) == 1:
                period_literal = turn_spans[0][0]
                period_position = text.casefold().find(period_literal.casefold())
                before_period = text[:period_position] if period_position >= 0 else ""
                explicitly_attached = bool(re.search(
                    r"\b(?:in|during|within|for)\s+(?:the\s+)?(?:calendar\s+)?year\s*$|"
                    r"(?:در|طی)\s+سال(?:\s+(?:تقویمی|میلادی))?\s*$",
                    before_period, re.I,
                ))
                # Do not associate an independent year discussion (for
                # example, "and separately review publication year 2025")
                # with a count goal whose span omits it. A literal calendar
                # attachment is required for this cross-span completion.
                if explicitly_attached:
                    evidence = turn_spans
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
            # An unqualified year on a dataset with a registered publication
            # year indicator may use that indicator's sole date input. Other
            # ambiguous date fields remain unresolved.
            if len(candidates) != 1:
                try:
                    from tools.metric_registry import get_metric
                    annual = get_metric("publication_years", "1.0.0")
                    annual_fields = [field for source, names in annual.required_fields
                                     if source == dataset for field in names if field in date_fields]
                    if len(annual_fields) == 1:
                        candidates = annual_fields
                except (KeyError, TypeError, ValueError):
                    pass
        if len(candidates) != 1:
            return proposals, None
        if proposal.get("date_span"):
            try:
                supplied_span = source_span(clause, proposal["date_span"])
            except ValueError:
                supplied_span = None
            # A model may translate an explicit calendar phrase into ISO
            # boundaries, or copy a wrapper such as "calendar year 2025".
            # Use the uniquely extracted literal period span from the user's
            # own text when it denotes this same interval.
            if supplied_span is not None and supplied_span != span:
                span = evidence[0][0]
            elif supplied_span is None:
                span = evidence[0][0]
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


def _remove_ungrounded_retrieval_filters(text, goal, filters):
    """Keep only explicit predicates and registered identity filters in retrieval.

    A literal topic or course title in a retrieval question is search text; it
    does not by itself mean exact equality on a keyword field. If the user did
    not express a membership/filter cue, keep only equality filters matched by
    registered identifier patterns and convert other positive equalities back
    into the bounded lexical retrieval query. Explicit predicates and all
    negative filters remain strict for normal validation.
    """
    if (not isinstance(goal, dict) or goal.get("operation") != "retrieve"
            or not isinstance(filters, list)
            or list(_filter_evidence(text, retrieval_query=True))):
        return False
    try:
        identifier_evidence = _registered_identifier_evidence(text, goal["dataset"])
        registered_id_fields = {field for field, _value in identifier_evidence}
        registered_ids = {(field, value.casefold()) for field, value in identifier_evidence}
    except (KeyError, TypeError, ValueError):
        return False
    before = len(filters)
    filters[:] = [item for item in filters if not (
        isinstance(item, dict) and item.get("operator") == "eq"
        and isinstance(item.get("field"), str)
        and isinstance(item.get("value"), str)
        # Preserve a contradictory predicate on an identity field mentioned
        # literally by the user. The resolver/constraint guard must reject it;
        # deleting it here and recovering the literal would silently rewrite
        # the model's incompatible proposal.
        and item["field"] not in registered_id_fields
        and (item["field"], item["value"].casefold()) not in registered_ids
    )]
    return len(filters) != before


def normalize_external_proposal_evidence(text, proposals, *, previous_goal=None):
    """Apply bounded source-grounded recovery to an external model handoff.

    Preserve client-supplied slots for canonical validation. The only filter
    repair removes month buckets proven to be a model expansion of the exact
    date range and restores a uniquely grounded skill predicate that those
    buckets displaced. Unsupported or unrelated fields remain strict.
    """
    if _EXTERNAL_ACTION_ONLY.search(_unquoted(text)):
        return [], ["unrequested_analytical_goal_removed_for_external_action"]
    if _UNDERSPECIFIED_RECORD_ACTION.search(_unquoted(text)):
        return [], ["underspecified_record_action_removed"]
    from tools.conversation_gateway import OPERATION_CONTRACTS
    proposals, period_repair = _repair_external_publication_period(text, proposals)
    recovered, evidence = recover_unambiguous_period(text, proposals)
    repairs = ["unambiguous_period_recovered"] if evidence else []
    if isinstance(recovered, list) and len(recovered) == 1 and isinstance(recovered[0], dict):
        from copy import deepcopy
        recovered = deepcopy(recovered)
        if _recover_explicit_retrieval_scope(text, recovered[0]):
            repairs.append("explicit_retrieval_scope_recovered")
        if _recover_explicit_category_rank(text, recovered[0]):
            repairs.append("explicit_category_rank_recovered")
    if period_repair:
        repairs.append(period_repair)
    for goal in recovered if isinstance(recovered, list) else ():
        if not isinstance(goal, dict):
            continue
        repairs.extend(_remove_unrequested_rank_group_slots(text, goal))
        if _recover_registered_skill_comparison(text, goal):
            repairs.append("registered_skill_comparison_recovered")
        if _recover_exact_group_key(text, goal):
            repairs.append("exact_registered_group_key_recovered")
        if _recover_exact_projection_field(text, goal):
            repairs.append("projection_from_registered_field_alias")
        if goal.get("operation") == "count" and "fields" in goal and not goal.get("fields"):
            goal.pop("fields", None)
            repairs.append("unsupported_count_projection_removed")
        if _remove_unrequested_group_metric(text, goal):
            repairs.append("unrequested_group_metric_removed")
        if _remove_unrequested_count_group_metric(text, goal):
            repairs.append("unrequested_count_group_metric_removed")
        removed_forecast_slots = _normalize_deferred_forecast_slots(goal)
        if removed_forecast_slots:
            repairs.extend(["unsupported_forecast_parameter_removed"] * removed_forecast_slots)
        if _remove_unstated_operational_classification(text, goal):
            repairs.append("unsupported_classification_span_removed")
        filters = goal.get("filters")
        # The external n8n proposal may omit or empty its optional filter slot. Recover
        # only a literal registered skill linked to postings by an explicit
        # membership cue; canonical entity grounding still runs downstream.
        # This prevents an omitted model constraint from broadening the read.
        if not filters:
            recovered_filters = []
            if (_has_posting_listing_predicate(text)
                    and _recover_bare_posting_skill_filter(text, goal, recovered_filters)):
                filters = recovered_filters
                goal["filters"] = filters
                repairs.append("bare_posting_skill_recovered_from_model_field_error")
        if filters is None:
            # External model adapters may omit an optional filters array
            # entirely. Recover a sole registered identifier only from its
            # exact literal in the user's request and only when no exclusion
            # was stated. The resolver still grounds the equality against the
            # selected authorized dataset before marking the goal ready.
            operation_name = goal.get("operation")
            operation = OPERATION_CONTRACTS.get(operation_name) if isinstance(operation_name, str) else None
            has_filter_slot = bool(operation and "filters" in operation.slots)
            has_literal_identifier = len(_registered_identifier_evidence(
                text, goal.get("dataset")
            )) == 1
            has_exclusion = bool(re.search(_EXCLUSION, _unquoted(text), re.I))
            if has_filter_slot and has_literal_identifier and not has_exclusion:
                filters = []
                if _recover_literal_registered_identifier(text, goal, filters):
                    goal["filters"] = filters
                    repairs.append("registered_identifier_filter_recovered_from_literal")
            elif has_filter_slot and not has_literal_identifier and any(
                operator == "neq" and bool(values)
                for operator, values, _logic, _join in _filter_evidence(text)
            ):
                # Never lose a literal exclusion merely because an external
                # model omitted the optional filters array. Positive omission
                # continues to clarify under the existing handoff contract.
                # The shared evidence normalizer restores the exclusion and
                # the registry/entity resolver validate it before any read.
                filters = []
                goal["filters"] = filters
        if _remove_ungrounded_retrieval_filters(text, goal, filters):
            repairs.append("retrieval_topic_filter_reconciled_to_lexical_query")
        if _remove_reference_catalog_echo(text, goal, filters):
            repairs.append("reference_catalog_echo_removed_from_operational_filters")
        if _recover_explicit_skill_filter_evidence(text, goal, filters):
            repairs.append("explicit_skill_filter_recovered_from_user_evidence")
        if _repair_filter_evidence_to_literal(text, goal, filters):
            repairs.append("filter_evidence_reconciled_to_exact_literal")
        if _remove_result_limit_echo_skill_filter(text, goal, filters):
            repairs.append("result_limit_echo_removed_from_skill_filter")
        if _remove_model_expanded_month_filters(text, goal, filters):
            repairs.append("model_month_expansion_removed_in_favor_of_date_range")
            if not filters and _recover_bare_posting_skill_filter(text, goal, filters):
                repairs.append("bare_posting_skill_recovered_from_model_field_error")
            elif not filters and _recover_explicit_skill_filter_evidence(text, goal, filters):
                repairs.append("explicit_skill_filter_recovered_from_user_evidence")
        if _reconcile_unfilterable_skill_field(text, goal, filters):
            repairs.append("skill_filter_reconciled_to_registered_filter_field")
        if _canonicalize_localized_skill_filter(text, goal, filters):
            repairs.append("localized_skill_name_reconciled_to_canonical_skill_id")
        if _recover_literal_registered_identifier(text, goal, filters):
            repairs.append("registered_identifier_filter_recovered_from_literal")
        if _bind_anaphoric_count_continuation(text, goal, previous_goal):
            repairs.append("anaphoric_count_continuation_bound_to_owner_session")
        if len(recovered) == 1 and _recover_explicit_category_rank(text, goal):
            repairs.append("explicit_category_rank_recovered")
    return recovered, repairs


def _repair_external_publication_period(text, proposals):
    """Normalize one model-invented equality range from a literal publication year.

    Some providers serialize an annual range as ``published_at eq
    '2024-01-01 to 2024-12-31'`` and attach non-source evidence. That shape is
    not a valid typed filter. Replace it with the existing date-span contract
    only when the user supplied exactly one unambiguous publication period,
    the dataset has one registered publication-date field, and the proposed
    range independently parses to that same period. All other filters remain
    untouched and strict validation still applies.
    """
    if not isinstance(proposals, list) or len(proposals) != 1:
        return proposals, None
    proposal = proposals[0]
    if (not isinstance(proposal, dict) or proposal.get("scope") != "operational"
            or proposal.get("operation") != "count"):
        return proposals, None
    filters = proposal.get("filters")
    if (not isinstance(filters, list) or len(filters) != 1
            or not isinstance(filters[0], dict)):
        return proposals, None
    item = filters[0]
    if (item.get("operator") != "eq" or not isinstance(item.get("field"), str)
            or not isinstance(item.get("value"), str)):
        return proposals, None
    try:
        from tools.conversation_gateway import source_span
        evidence = source_span(text, item.get("evidence"))
        # This repair is only for a malformed model evidence slot. Valid
        # source-grounded filters follow their existing canonical path.
        if evidence:
            return proposals, None
    except (TypeError, ValueError):
        pass
    try:
        clock = datetime(2000, 1, 1, tzinfo=timezone.utc)
        periods = list(_date_evidence(text, clock))
        if len(periods) != 1 or periods[0][1] is None or not periods[0][2]:
            return proposals, None
        span, period, _publication = periods[0]
        from tools.dataset_registry import get_operational_contract, operational_dataset_ids
        dataset = proposal.get("dataset", "")
        if dataset not in operational_dataset_ids():
            return proposals, None
        fields = get_operational_contract(dataset)["fields"]
        publication_fields = [
            name for name, spec in fields.items()
            if spec.get("type") == "date" and "filter" in spec.get("roles", ())
            and re.search(r"publish|publication", name, re.I)
        ]
        if publication_fields != [item.get("field")]:
            return proposals, None
        if interpret_period(item["value"], clock) != period:
            return proposals, None
    except (KeyError, TypeError, ValueError, OverflowError):
        return proposals, None

    repaired = dict(proposal)
    repaired.pop("filters", None)
    repaired["date_field"] = publication_fields[0]
    repaired["date_span"] = span
    return [repaired], "publication_period_recovered_from_unambiguous_model_range"


_REFERENCE_SCOPE_CUE = re.compile(
    r"\b(?:reference|training|legacy|archived)\b|(?:مرجع|آموزش|آرشیو)", re.I,
)
_OUTPUT_SHAPE_CUE = re.compile(
    r"\b(?:tables?|tabular|bullet(?:s)?|charts?|graphs?|summary|summar(?:y|ize|ise))\b|"
    r"\b(?:give|provide|show|return)\s+(?:me\s+)?(?:a\s+)?list\b|"
    r"\b(?:as|in)\s+(?:a\s+)?list\b|"
    r"(?:جدول|نمودار|خلاصه|(?:فهرست|لیست)\s+(?:خروجی|نتیجه|موارد|از)|(?:در\s+قالب|به\s+صورت)\s+(?:فهرست|لیست))", re.I,
)
_RELATIVE_TIME_CUE = re.compile(
    r"\b(?:last|this|next|previous|past|current)\s+(?:year|month|week|day|quarter)\b|"
    r"(?:سال آینده|سال بعد|پارسال|سال گذشته|امسال|ماه گذشته|سه ماه گذشته|هفته گذشته|روز گذشته)", re.I,
)
_LIMIT_CUE = re.compile(
    r"\b(?:top|first|latest|limit|at most|up to|rank(?:ed)?|list|show|return|select)"
    r"\s+(?:the\s+)?(?:[0-9۰-۹٠-٩]+|five|ten)\b|"
    r"(?:حداکثر|اولین|بالاترین|تا|نمایش|فهرست|لیست)\s*[0-9۰-۹٠-٩]+|"
    r"(?<!\w)(?:سه|چهار|پنج|شش|هفت|هشت|نه|ده|[0-9۰-۹٠-٩]+)\s+"
    r"(?:مهارت|حوزه|درس)(?!\w)", re.I,
)
_PROJECTION_CUE = re.compile(
    r"\b(?:only|just|select|show|return|list)\b|(?:فقط|تنها|صرفاً|نمایش|انتخاب)", re.I,
)
_RESULT_SIZE_COMMAND = re.compile(
    r"\b(?:return|show|list|select)\s+(?:(?:at most|up to|only|the first)\s+)?"
    r"[0-9۰-۹٠-٩]+\s+(?:results?|records?|rows?)\b",
    re.I,
)
_ANSWER_SOURCE_ONLY_CUE = re.compile(
    r"\b(?:answer|respond|reply|state|summarize|summarise)\b.{0,40}"
    r"\b(?:only|solely|exclusively)\s+(?:from|using|based\s+on|according\s+to)\b|"
    r"(?:پاسخ|جواب|اظهار|خلاصه)\b.{0,40}(?:فقط|تنها|صرفاً)\s+(?:از|بر\s+اساس|با\s+استناد\s+به)",
    re.I,
)


def _has_explicit_projection_cue(text):
    """Separate evidence-source restrictions from requested row projections."""
    cleaned = _RESULT_SIZE_COMMAND.sub(" ", text)
    cleaned = _ANSWER_SOURCE_ONLY_CUE.sub(" ", cleaned)
    return bool(_PROJECTION_CUE.search(cleaned))


def _explicit_registered_relationship_name(text, relationship_id):
    """Match a registered relationship ID as an explicit whole phrase only."""
    if not isinstance(relationship_id, str) or not relationship_id:
        return False
    pieces = [part for part in re.split(r"[_\s-]+", relationship_id) if part]
    if not pieces:
        return False
    pattern = r"(?<!\w)" + r"[_\s-]+".join(re.escape(part) for part in pieces) + r"(?!\w)"
    return bool(re.search(pattern, text, re.I))


def _has_explicit_relationship_cue(text):
    """Recognize relation language without treating ``matching record`` as a join."""
    source = _unquoted(text)
    if re.search(r"\b(?:relationship|relate|join|link(?:ed|ing)?)\b|(?:رابطه|پیوند|اتصال)",
                 source, re.I):
        return True
    if re.search(r"\bmatch(?:ed|ing)?\b.{0,48}\b(?:to|with|against|between)\b", source, re.I):
        return True
    return bool(re.search(r"تطبیق.{0,48}(?:با|میان|بین)", source, re.I))

_RETRIEVE_CUE = re.compile(r"\b(?:retrieve|return|select)\b|(?:بازیابی|برگردان|انتخاب)", re.I)
_RANK_CUE = re.compile(r"\b(?:rank|ranking|ranked|order|top)\b|(?:رتبه.?بندی|رتبه.?بندی کن|مرتب کن)", re.I)
_GROUP_REQUEST_CUE = re.compile(
    r"\b(?:group(?:ed|ing)?\s+by|break\s+down|categorize(?:d)?\s+by|by\s+(?:job\s+)?(?:field|category|program|level|degree\s+level))\b|"
    r"گروه(?:بندی)?|دسته.?بندی|بر اساس",
    re.I,
)
_METRIC_REQUEST_CUE = re.compile(
    r"\b(?:metric|indicator|average|mean|share|rate|percentage|coverage|gap|score|growth|demand|frequency)\b|"
    r"میانگین|نرخ|درصد|پوشش|شکاف|شاخص|امتیاز|رشد|تقاضا|فراوانی",
    re.I,
)
_FREQUENCY_CUE = re.compile(r"\b(?:frequency|count|document count|posting count)\b|(?:فراوانی|تعداد)", re.I)
_COMPARE_CUE = re.compile(r"\b(?:compare|comparison|contrast)\b|(?:مقایسه(?:\s+کن|\s+کنید|\s+کردن)?)", re.I)


def _remove_result_limit_echo_skill_filter(text, goal, filters):
    """Drop a numeric skill filter that merely echoes an explicit result limit.

    A model can confuse ``top 2`` or ``list 2`` with ``skills=2``. Recover only
    for bounded result operations when the filter equals the sole literal size
    cue and no membership/exclusion cue is present. Explicit requests such as
    ``top 2 ... mentioning skill 2`` remain untouched.
    """
    if (not isinstance(goal, dict) or goal.get("operation") not in {"rank", "select", "retrieve"}
            or not isinstance(filters, list)):
        return False
    before = len(filters)
    filters[:] = [item for item in filters if not (
        isinstance(item, dict)
        and item.get("field") in {"skills", "skill_id"}
        and item.get("operator") == "eq"
        and isinstance(item.get("value"), str)
        and _is_result_limit_number(text, item["value"])
    )]
    return len(filters) != before


def _is_result_limit_number(text, value):
    """Whether a numeric token is only the explicit result-size cue."""
    if not isinstance(value, str):
        return False
    unquoted = _unquoted(text)
    limits = list(_LIMIT_CUE.finditer(unquoted))
    if len(limits) != 1:
        return False
    limit_match = limits[0]
    # "List 2" contains the same verb used by "postings that list Python".
    # Only the latter is a membership cue.
    remaining = unquoted[:limit_match.start()] + " " + unquoted[limit_match.end():]
    if _FILTER_CUE.search(remaining):
        return False
    digits = re.findall(r"[0-9۰-۹٠-٩]+", limit_match.group(0))
    candidate_digits = re.findall(r"[0-9۰-۹٠-٩]+", value)
    if len(digits) != 1 or len(candidate_digits) != 1:
        return False
    digit_map = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    expected = str(int(digits[0].translate(digit_map)))
    actual = str(int(candidate_digits[0].translate(digit_map)))
    return value.strip() == candidate_digits[0] and actual == expected


def _remove_unrequested_rank_group_slots(text, goal):
    """Remove empty or unsupported rank/group values only without user cues."""
    from tools.conversation_gateway import OPERATION_CONTRACTS

    contract = OPERATION_CONTRACTS.get(goal.get("operation"))
    allowed = set(contract.slots) if contract else set()
    repairs = []
    if "keys" in goal and "keys" not in allowed:
        value = goal.get("keys")
        if value in (None, []) or not _GROUP_REQUEST_CUE.search(text):
            goal.pop("keys", None)
            repairs.append("unrequested_group_keys_removed")
    if "rank_by" in goal and "rank_by" not in allowed:
        if goal.get("rank_by") is None or not _RANK_CUE.search(text):
            goal.pop("rank_by", None)
            repairs.append("unrequested_rank_parameter_removed")
    return repairs


def _registered_group_key_candidates(text, dataset):
    """Find registered group fields named by their exact canonical name or alias."""
    try:
        from tools.dataset_registry import get_operational_contract
        from tools.semantic_matching import _FIELD_ALIASES
        fields = get_operational_contract(dataset)["fields"]
    except (KeyError, TypeError, ValueError):
        return []
    candidates = []
    for name, spec in fields.items():
        if "group_by" not in spec.get("roles", ()):
            continue
        aliases = {name, name.replace("_", " "), *_FIELD_ALIASES.get(name, ())}
        if any(_contains(text, alias) for alias in aliases):
            candidates.append(name)
    return candidates


def _recover_exact_group_key(text, goal):
    """Recover one exact registered grouping field or dictionary alias."""
    if (goal.get("operation") != "group" or goal.get("keys") not in (None, [])
            or not _GROUP_REQUEST_CUE.search(text)):
        return False
    candidates = _registered_group_key_candidates(text, goal.get("dataset"))
    if len(candidates) != 1:
        return False
    goal["keys"] = candidates
    return True


def _recover_document_frequency_rank(text, goal):
    """Keep a category-frequency ranking on the standard document-count path.

    A model may confuse a natural-language frequency ranking with an indicator
    and propose a metric that is not requested or lacks its required input.
    Convert only when the text explicitly requests both ranking and frequency,
    and names exactly one registered group key. The missing result limit stays
    missing so the semantic resolver can request clarification.
    """
    if (goal.get("operation") != "metric" or not _RANK_CUE.search(text)
            or not _FREQUENCY_CUE.search(text)):
        return False
    metric = goal.get("metric")
    if not isinstance(metric, str):
        return False
    candidates = _registered_group_key_candidates(text, goal.get("dataset"))
    if len(candidates) != 1:
        return False
    from tools.conversation_gateway import OPERATION_CONTRACTS
    contract = OPERATION_CONTRACTS.get("rank")
    if not contract or not {"keys", "rank_by"} <= set(contract.slots):
        return False
    goal["operation"] = "rank"
    goal.pop("metric", None)
    goal["keys"] = candidates
    goal["rank_by"] = "document_count"
    return True


def _recover_explicit_category_rank(text, goal):
    """Recover a bounded category ranking mislabelled as a scalar count.

    Require a literal top-N cue and one registered group field. Keep all
    population filters and periods for the normal strict validation path.
    """
    if goal.get("operation") not in {"count", "group", "rank"}:
        return False
    visible = re.sub(r"(?<!\w)'[^'\n]+'(?!\w)", " ", _unquoted(text))
    numbers = {"سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "هفت": 7,
               "هشت": 8, "نه": 9, "ده": 10}
    for word, value in numbers.items():
        visible = re.sub(rf"(?<!\w){word}(?=\s+(?:مهارت|حوزه|درس|دسته))", str(value), visible)
    cue = re.search(r"\btop\s+([0-9]+)\b|(?:برتر|اول)\s*([۰-۹٠-٩0-9]+)|"
                    r"([۰-۹٠-٩0-9]+)\s+(?:مهارت|حوزه|درس|دسته)", visible, re.I)
    document_frequency = bool(re.search(r"پرتکرار|بر اساس تعداد (?:آگهی|سند|رکورد)", visible))
    metric_text = re.sub(r"بر اساس تعداد (?:آگهی|سند|رکورد)", "", visible) if document_frequency else visible
    if not cue or not (_RANK_CUE.search(visible) or re.search(r"برتر|برترین|پرتکرار", visible)) or _METRIC_REQUEST_CUE.search(metric_text):
        return False
    digits = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    limit = int(next(value for value in cue.groups() if value).translate(digits))
    keys = _registered_group_key_candidates(visible, goal.get("dataset"))
    if not keys and re.search(r"(?<!\w)مهارت(?:ها|های)?(?!\w)", visible):
        from tools.dataset_registry import get_operational_contract
        try:
            fields = get_operational_contract(goal.get("dataset"))["fields"]
            keys = [name for name in ("skills", "skill_id")
                    if name in fields and "group_by" in fields[name].get("roles", ())]
        except (KeyError, TypeError, ValueError):
            return False
    if not 1 <= limit <= 500 or len(keys) != 1:
        return False
    if goal.get("keys") not in (None, [], keys) or goal.get("limit") not in (None, limit):
        return False
    if goal.get("relationship") or goal.get("sort"):
        return False
    if goal.get("metric"):
        if not document_frequency or _contains(text, str(goal["metric"])):
            return False
        goal.pop("metric")
    if (goal.get("operation") == "rank" and goal.get("keys") == keys
            and goal.get("rank_by") == "document_count" and goal.get("limit") == limit):
        return False
    limit_span = next(value for value in cue.groups() if value)
    if limit_span not in text:
        limit_span = next((word for word, value in numbers.items()
                           if value == limit and re.search(
                               rf"(?<!\w){word}(?=\s+(?:مهارت|حوزه|درس|دسته))", text)), limit_span)
    goal.update(operation="rank", keys=keys, rank_by="document_count",
                limit=limit, limit_span=limit_span)
    return True


def explicit_posting_skill_rank_proposal(text):
    """Resolve a fully literal synthetic-posting frequency ranking.

    The full sentence must match. Extra filters or comparisons remain with the
    ordinary semantic validator rather than being silently discarded.
    """
    words = {"سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "هفت": 7,
             "هشت": 8, "نه": 9, "ده": 10}
    match = re.fullmatch(
        r"\s*(?P<n>سه|چهار|پنج|شش|هفت|هشت|نه|ده|[0-9۰-۹٠-٩]{1,2})\s+"
        r"مهارت\s+(?:پرتکرار|برتر)\s+در\s+آگهی(?:‌های|\s+های|ها|‌ها)?\s+مصنوعی"
        r"\s+(?:را\s+)?(?:بر اساس تعداد آگهی\s+)?رتبه[‌ -]?بندی\s+کن\s*[.!؟?]*\s*",
        text, re.I,
    )
    if not match:
        return None
    literal = match.group("n")
    digits = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    limit = words.get(literal)
    if limit is None:
        limit = int(literal.translate(digits))
    if not 1 <= limit <= 50:
        return None
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
    return {"operation": "rank", "dataset": IRAN_CE_POSTINGS_ID, "scope": "operational",
            "classification": "synthetic", "goal_span": text, "keys": ["skills"],
            "rank_by": "document_count", "limit": limit, "limit_span": literal}


def _recover_explicit_retrieval_scope(text, goal):
    """Normalize a fully specified quoted search and exact identifier scope.

    Only the complete bounded form is accepted. Additional clauses or a
    conflicting identifier remain subject to normal strict validation.
    """
    if goal.get("operation") not in {"retrieve", "select"} or goal.get("scope", "operational") != "operational":
        return False
    match = re.fullmatch(
        r'\s*retrieve\s+evidence\s+for\s+["«]([^"»\n]{1,120})["»]\s+in\s+'
        r'([A-Za-z][A-Za-z0-9_-]*\d[A-Za-z0-9_-]*)\s*,\s*limit\s+([0-9]{1,3})'
        r'(?:\s*,\s*and\s+cite\s+the\s+source)?\s*[.!?]?\s*', text, re.I,
    )
    if not match:
        return False
    query, identifier, number = match.groups()
    identifiers = _registered_identifier_evidence(text, goal.get("dataset"))
    if len(identifiers) != 1 or identifiers[0][1].casefold() != identifier.casefold() or not 1 <= int(number) <= 100:
        return False
    field, identifier = identifiers[0]
    for item in goal.get("filters") or []:
        if not isinstance(item, dict):
            return False
        value = item.get("value")
        if item.get("operator") in {"neq", "not_contains"}:
            return False
        if (item.get("field") == field and isinstance(value, str)
                and re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*\d[A-Za-z0-9_-]*", value)
                and value.casefold() != identifier.casefold()):
            return False
    replacement = {"operation": "retrieve", "dataset": goal["dataset"], "scope": "operational",
                   "goal_span": text, "query": query, "limit": int(number), "limit_span": number,
                   "filters": [{"field": field, "operator": "eq", "value": identifier, "evidence": identifier}]}
    if "intent" in goal:
        replacement["intent"] = "analysis"
    if goal == replacement:
        return False
    goal.clear()
    goal.update(replacement)
    return True


def _recover_registered_skill_comparison(text, goal):
    """Preserve an explicitly requested registered comparison as a deferred goal.

    This changes only the operation label when the language expressly asks to
    compare and the selected registered metric applies to the same dataset. It
    does not infer or rewrite endpoint filters, calculate, or execute anything;
    the canonical resolver still requires two compatible grounded endpoints.
    """
    if (goal.get("operation") != "metric" or not _COMPARE_CUE.search(text)
            or not isinstance(goal.get("metric"), str)):
        return False
    try:
        from tools.metric_registry import METRIC_REGISTRY
        from tools.conversation_gateway import OPERATION_CONTRACTS
        dataset = goal["dataset"]
        metric_contracts = [contract for (name, _version), contract in METRIC_REGISTRY.items()
                            if name == goal["metric"] and contract.scope == "operational"
                            and any(source == dataset for source, _required in contract.required_fields)]
        if (len(metric_contracts) != 1 or "metric" not in OPERATION_CONTRACTS["compare"].slots
                or "filters" not in OPERATION_CONTRACTS["compare"].slots):
            return False
        goal["operation"] = "compare"
        return True
    except (KeyError, TypeError, ValueError, ImportError):
        return False


def _remove_duplicated_group_key_projection(text, goal):
    """Drop a group key repeated as a row projection when no projection was asked.

    Some model responses put the same registered grouping field in both
    ``keys`` and ``fields``. Group output is bucket-based, so the duplicate
    projection is not a separate user request. Keep any explicit projection
    request, and keep mismatched fields strict for normal validation.
    """
    fields = goal.get("fields")
    keys = goal.get("keys")
    if (goal.get("operation") != "group" or not isinstance(fields, list)
            or not fields or not isinstance(keys, list) or not keys
            or _has_explicit_projection_cue(text) or fields != keys):
        return False
    goal.pop("fields", None)
    return True


def _recover_exact_projection_field(text, goal):
    """Resolve one explicit field projection from registered bilingual aliases.

    This is allowed only for a retrieve/select request with explicit projection
    wording, and only when exactly one non-protected field matches an exact
    alias from the existing semantic field dictionary. Ambiguous projections
    remain unresolved for normal validation/clarification.
    """
    if (goal.get("operation") not in {"retrieve", "select"} or goal.get("fields")
            or "query" in goal
            or not _has_explicit_projection_cue(text) or not _RETRIEVE_CUE.search(text)):
        return False
    try:
        from tools.dataset_registry import get_operational_contract
        from tools.conversation_semantics import PROTECTED_IDENTITY_FIELDS
        from tools.semantic_matching import _FIELD_ALIASES
        fields = get_operational_contract(goal["dataset"])["fields"]
    except (ImportError, KeyError, TypeError, ValueError):
        return False
    candidates = []
    for field in fields:
        if field in PROTECTED_IDENTITY_FIELDS:
            continue
        aliases = (field, *_FIELD_ALIASES.get(field, ()))
        if any(_contains(text, alias) for alias in aliases):
            candidates.append(field)
    if len(candidates) != 1:
        return False
    goal["operation"] = "select"
    goal["fields"] = candidates
    return True


def _normalize_deferred_forecast_slots(goal):
    """Keep forecast as a planner deferral; drop unsupported execution slots."""
    if goal.get("operation") != "forecast":
        return 0
    removed = 0
    for key in ("fields", "keys", "filters", "logic", "metric", "relationship", "limit",
                "limit_span", "sort", "order", "format", "rank_by"):
        if key in goal:
            goal.pop(key, None)
            removed += 1
    return removed


def _remove_unrequested_group_metric(text, goal):
    """Drop a metric slot added to grouping when no metric was requested.

    Grouping uses its registered bucket count. A metric is an independent
    contract and is retained whenever the user explicitly names a metric cue
    or the exact registered identifier.
    """
    metric = goal.get("metric")
    if (goal.get("operation") == "group" and metric is not None
            and metric not in {"row_count", "record_count"}
            and not _METRIC_REQUEST_CUE.search(text)
            and (not isinstance(metric, str) or not _contains(text, metric))):
        goal.pop("metric", None)
        return True
    return False


def _remove_unrequested_count_group_metric(text, goal):
    """Remove a registered metric slot the user did not request on count/group.

    The count/group operation provides its own record or bucket count. A model
    may attach a registered metric ID from the shared schema even though the
    user did not ask for an indicator. Remove only a recognized registry ID,
    and only when there is neither a metric cue nor a literal metric mention.
    Explicit metric requests remain strict so an incompatible operation is
    surfaced for clarification instead of being silently rewritten.
    """
    if goal.get("operation") not in {"count", "group"}:
        return False
    metric = goal.get("metric")
    if (not isinstance(metric, str) or _contains(text, metric)
            or _METRIC_REQUEST_CUE.search(text)):
        return False
    try:
        from tools.metric_registry import METRIC_ALIASES, METRIC_REGISTRY
        key = METRIC_ALIASES.get((metric, "1.0.0"), (metric, "1.0.0"))
        contract = METRIC_REGISTRY.get(key)
    except (ImportError, AttributeError, TypeError, ValueError):
        return False
    if contract is None:
        return False
    goal.pop("metric", None)
    return True


def _remove_unstated_operational_classification(text, goal):
    """Discard an external operational class label that has no user evidence."""
    if goal.get("scope", "operational") != "operational":
        return False
    classification = goal.get("classification")
    if isinstance(classification, str) and not _contains(text, classification):
        goal.pop("classification", None)
        goal.pop("classification_span", None)
        return True
    return False


def _remove_model_expanded_month_filters(text, goal, filters):
    """Remove invented month buckets when one literal period is already typed.

    Some model responses expand a calendar period into guessed month equality
    filters, often on a different month field than the registered date field.
    Drop a nonliteral month value when its evidence only repeats the date range,
    or when the value is within the range but its evidence is invalid. Preserve
    literal values and evidence that names a particular month.
    """
    if not isinstance(filters, list) or not filters or not goal.get("date_span") or not goal.get("date_field"):
        return False
    periods = list(_date_evidence(text, datetime(2000, 1, 1, tzinfo=timezone.utc)))
    if len(periods) != 1:
        return False
    date_text, period, publication = periods[0]
    if period is None or period.start is None or period.end_exclusive is None:
        return False
    start, end = period.start, period.end_exclusive
    try:
        proposed_span = source_span(text, goal["date_span"])
        if not (_contains(date_text, proposed_span) or _contains(proposed_span, date_text)):
            return False
        from tools.dataset_registry import get_operational_contract
        fields = get_operational_contract(goal["dataset"])["fields"]
        registered_date = fields.get(goal["date_field"], {})
    except (KeyError, TypeError, ValueError):
        return False
    if registered_date.get("type") != "date":
        return False

    # Some model proposals encode the edges of one annual interval as two
    # invented `neq` month buckets. Recognize that shape only when the user
    # supplied one unambiguous interval, neither value is literal user text,
    # and the two values are exactly the month before the start and the
    # exclusive end month. A user-authored month exclusion stays untouched.
    start_month = date(start.year, start.month, 1)
    end_month = date(end.year, end.month, 1)
    previous_month = date(start_month.year - (start_month.month == 1),
                          12 if start_month.month == 1 else start_month.month - 1, 1)
    boundary_by_field = {}
    for index, item in enumerate(filters):
        if (not isinstance(item, dict) or item.get("operator") != "neq"
                or not isinstance(item.get("field"), str)
                or not re.search(r"(?:^|_)month(?:$|_)", item["field"], re.I)
                or not isinstance(item.get("value"), str)
                or not isinstance(item.get("evidence"), str)):
            continue
        match = re.fullmatch(r"(\d{4})-(\d{2})", item["value"])
        if not match:
            continue
        try:
            value_month = date(int(match[1]), int(match[2]), 1)
        except ValueError:
            continue
        try:
            source_span(text, item["value"])
            value_is_literal = True
        except ValueError:
            value_is_literal = False
        try:
            evidence_text = source_span(text, item["evidence"])
        except ValueError:
            evidence_text = ""
        if (not value_is_literal and not evidence_text
                and value_month in {previous_month, end_month}):
            boundary_by_field.setdefault(item["field"], []).append((index, value_month))
    boundary_indices = set()
    for items in boundary_by_field.values():
        if (len(items) == 2 and {month for _, month in items} == {previous_month, end_month}):
            boundary_indices.update(index for index, _ in items)

    kept = []
    removed = False
    explicit_null_cue = bool(re.search(
        r"\b(?:null|missing|without\s+(?:a\s+)?(?:date|publication\s+date)|non[- ]?null)\b|"
        r"(?:تهی|خالی|بدون\s+تاریخ)", text, re.I,
    ))
    for index, item in enumerate(filters):
        if not isinstance(item, dict):
            kept.append(item)
            continue
        field = item.get("field")
        spec = fields.get(field, {}) if isinstance(field, str) else {}
        value = item.get("value")
        evidence = item.get("evidence")
        candidate = None
        # A date range already excludes missing date values. Remove a model
        # manufactured null predicate only when neither its value nor its
        # evidence appears in the request; a literal user constraint remains
        # preserved and is checked by the normal resolver.
        if (field == goal.get("date_field") and item.get("operator") in {"eq", "neq"}
                and isinstance(value, str) and value.strip().casefold() in {"null", "none"}
                and isinstance(evidence, str) and not explicit_null_cue):
            try:
                source_span(text, value)
                literal_null = True
            except ValueError:
                literal_null = False
            try:
                source_span(text, evidence)
                literal_evidence = True
            except ValueError:
                literal_evidence = False
            if not literal_null and not literal_evidence:
                candidate = item
        if index in boundary_indices:
            candidate = item
        if (isinstance(field, str) and re.search(r"(?:^|_)month(?:$|_)", field, re.I)
                and "filter" in spec.get("roles", ()) and item.get("operator") in {"eq", "neq"}
                and isinstance(value, str) and isinstance(evidence, str)):
            month_match = re.fullmatch(r"(\d{4})-(\d{2})", value)
            year_match = re.fullmatch(r"(\d{4})", value)
            if month_match or year_match:
                try:
                    evidence_text = source_span(text, evidence)
                except ValueError:
                    evidence_text = ""
                try:
                    source_span(text, value)
                    value_is_literal = True
                except ValueError:
                    value_is_literal = False
                explicit_month = re.search(
                    r"\b(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|"
                    r"jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b|"
                    r"فروردین|اردیبهشت|خرداد|تیر|مرداد|شهریور|مهر|آبان|آذر|دی|بهمن|اسفند|"
                    r"\b\d{4}-\d{2}\b",
                    evidence_text, re.I,
                ) if evidence_text else None
                repeats_range = bool(evidence_text and _contains(evidence_text, proposed_span)
                                      and not explicit_month)
                month_in_range = False
                if month_match:
                    year, month = map(int, month_match.groups())
                    if 1 <= month <= 12:
                        month_start = date(year, month, 1)
                        next_month = date(year + (month == 12), month % 12 + 1, 1)
                        month_in_range = start <= month_start and next_month <= end
                same_published_year = False
                if (publication and field != goal.get("date_field")
                        and item.get("operator") == "eq" and year_match):
                    year = int(year_match[1])
                    if 1 <= year < 9999:
                        year_start = date(year, 1, 1)
                        next_year = date(year + 1, 1, 1)
                        same_published_year = (
                            start == year_start and end == next_year
                            and repeats_range
                        )
                if not value_is_literal and (repeats_range or (not evidence_text and month_in_range)):
                    candidate = item
                elif same_published_year:
                    candidate = item
        if candidate is None:
            kept.append(item)
        else:
            removed = True
    if removed:
        filters[:] = kept
    return removed


def _canonicalize_localized_skill_filter(text, goal, filters):
    """Use the registered canonical skill ID for localized skill-name filters.

    This applies only when the selected dataset exposes ``skill_id`` as a
    filter and the proposed localized label resolves to one skill alias that
    appears in the source turn. Unrecognized or ambiguous labels stay strict.
    """
    if not isinstance(filters, list):
        return False
    try:
        from tools.dataset_registry import get_operational_contract
        from tools.computational_engine.skill_ids import ALIASES, canonical
        fields = get_operational_contract(goal["dataset"])["fields"]
        skill_spec = fields.get("skill_id", {})
        if "filter" not in skill_spec.get("roles", ()):
            return False
    except (AttributeError, ImportError, KeyError, TypeError, ValueError):
        return False

    aliases = {**ALIASES, **{value: value for value in ALIASES.values()}}
    changed = False
    source = _unquoted(text)
    for item in filters:
        if (not isinstance(item, dict) or item.get("field") != "skill_name_fa"
                or item.get("operator") not in {"eq", "neq"}
                or not isinstance(item.get("value"), str)):
            continue
        target = canonical(item["value"])
        literals = set()
        for alias, identifier in sorted(aliases.items(), key=lambda pair: -len(pair[0])):
            if identifier != target:
                continue
            pattern = (rf"(?<!\w){re.escape(alias)}(?!\w)" if re.fullmatch(r"[\w -]+", alias)
                       else re.escape(alias))
            literals.update(match.group(0) for match in re.finditer(pattern, source, re.I))
        if len(literals) != 1:
            continue
        literal = next(iter(literals))
        item["field"] = "skill_id"
        # Keep the user's literal span through validation; resolve_goal then
        # converts it to the canonical identifier via the shared skill map.
        item["value"] = literal
        item["evidence"] = literal
        changed = True
    return changed


def _remove_reference_catalog_echo(text, goal, filters):
    """Remove a synthetic prompt-catalog echo mistaken for a source filter."""
    if goal.get("scope") != "operational" or not isinstance(filters, list):
        return False
    before = len(filters)
    filters[:] = [item for item in filters if not (
        isinstance(item, dict) and item.get("field") == "source" and item.get("operator") == "eq"
        and isinstance(item.get("value"), str) and not _contains(text, item["value"])
        and isinstance(item.get("evidence"), str)
        and re.match(r"^\s*Reference datasets/classifications\s*:", item["evidence"], re.I)
        and not _contains(text, item["evidence"])
    )]
    return len(filters) != before


def _reconcile_unfilterable_skill_field(text, goal, filters):
    """Map a misselected skill-count field to the unique registered skill filter.

    The operation is allowed only when the user explicitly supplied the same
    skill and polarity, and the chosen field is non-filterable. Negative
    constraints are retained verbatim; unsupported or ambiguous values fail
    closed.
    """
    if not isinstance(filters, list):
        return False
    try:
        from tools.dataset_registry import get_operational_contract
        from tools.computational_engine.skill_ids import canonical
        fields = get_operational_contract(goal["dataset"])["fields"]
        candidates = [name for name in ("skills", "skill_id")
                      if name in fields and "filter" in fields[name].get("roles", ())]
    except (AttributeError, ImportError, KeyError, TypeError, ValueError):
        return False
    if len(candidates) != 1:
        return False
    required = list(_filter_evidence(text))
    if not required:
        return False
    changed = False
    for item in filters:
        if (not isinstance(item, dict) or not isinstance(item.get("field"), str)
                or not item["field"].casefold().startswith("skill")
                or item["field"] in {"skills", "skill_id", "skill_name_fa"}
                or ("filter" in fields.get(item["field"], {}).get("roles", ())
                    and fields.get(item["field"], {}).get("type") == "keyword")
                or item.get("operator") not in {"eq", "neq"}
                or not isinstance(item.get("value"), str) or not isinstance(item.get("evidence"), str)):
            continue
        try:
            evidence = source_span(text, item["evidence"])
            value = source_span(text, item["value"])
        except (TypeError, ValueError):
            continue
        if canonical(value) != canonical(evidence):
            continue
        grounded = any(operator == item["operator"] and
                       any(canonical(candidate) == canonical(value) for candidate in values)
                       for operator, values, _logic, _join in required)
        if not grounded:
            continue
        item["field"] = candidates[0]
        item["value"] = value
        item["evidence"] = evidence
        changed = True
    return changed


def normalize_proposal_evidence(text, proposals, *, now=None):
    """Repair only proposal metadata that can be recovered from literal contracts.

    This is deliberately not a sentence parser. It can restore the full user
    message as the evidence span for a single goal, discard unsupported model
    defaults, recover an unambiguous absolute period, and ground exact output
    field names against the selected operational contract. Material filters
    with nonliteral values remain strict unless they are fully ungrounded and
    no user population condition exists; negative filters are never dropped.
    """
    if not isinstance(proposals, list) or not proposals or any(not isinstance(item, dict) for item in proposals):
        return proposals, []
    if _EXTERNAL_ACTION_ONLY.search(_unquoted(text)):
        return [], ["unrequested_analytical_goal_removed_for_external_action"]
    if _UNDERSPECIFIED_RECORD_ACTION.search(_unquoted(text)):
        return [], ["underspecified_record_action_removed"]

    from copy import deepcopy
    from tools.conversation_gateway import OPERATION_CONTRACTS

    repaired = deepcopy(proposals)
    retrieval_recovered = (len(repaired) == 1 and _recover_explicit_retrieval_scope(text, repaired[0]))
    rank_recovered = (len(repaired) == 1 and _recover_explicit_category_rank(text, repaired[0]))
    if len(repaired) > 1:
        if len(repaired) > 4:
            return repaired, []
        repairs = []
        for goal in repaired:
            repairs.extend(_remove_unrequested_rank_group_slots(text, goal))
            if _recover_exact_group_key(text, goal):
                repairs.append("exact_registered_group_key_recovered")
            if _remove_duplicated_group_key_projection(text, goal):
                repairs.append("duplicate_group_key_projection_removed")
            if _recover_document_frequency_rank(text, goal):
                repairs.append("frequency_metric_recovered_as_document_count_rank")
            if _recover_exact_projection_field(text, goal):
                repairs.append("projection_from_registered_field_alias")
            if _remove_unrequested_group_metric(text, goal):
                repairs.append("unrequested_group_metric_removed")
            removed_forecast_slots = _normalize_deferred_forecast_slots(goal)
            if removed_forecast_slots:
                repairs.extend(["unsupported_forecast_parameter_removed"] * removed_forecast_slots)
            try:
                source_span(text, goal.get("goal_span"))
            except ValueError:
                goal["goal_span"] = text
                repairs.append("goal_span_from_single_request")
            # Apply the same operation contract to count goals in a
            # multi-goal proposal. Without this, a harmless model-added
            # output projection survives the multi-goal fast path and the
            # canonical validator rejects the entire turn.
            if (goal.get("operation") == "count" and "fields" in goal
                    and (not goal.get("fields") or not _has_explicit_projection_cue(text))):
                goal.pop("fields", None)
                repairs.append("unsupported_count_projection_removed")
            # Evidence retrieval has its own fixed, bounded source projection.
            # A model-added row projection is not part of that contract. Drop
            # it only when the user did not request output columns; explicit
            # projection requests continue through the select/rejection path.
            if (goal.get("operation") == "retrieve" and "fields" in goal
                    and not _has_explicit_projection_cue(text)):
                goal.pop("fields", None)
                repairs.append("unrequested_retrieval_projection_removed")
            if (goal.get("operation") in {"count", "group"}
                    and _remove_unrequested_count_group_metric(text, goal)):
                repairs.append("unrequested_count_group_metric_removed")
            if (not list(_date_evidence(text, now or datetime(2000, 1, 1, tzinfo=timezone.utc)))
                    and not _RELATIVE_TIME_CUE.search(_unquoted(text))
                    and (goal.get("date_span") or goal.get("date_field"))):
                goal.pop("date_span", None)
                goal.pop("date_field", None)
                repairs.append("unsupported_time_slots_removed")
            if goal.get("format") and not _OUTPUT_SHAPE_CUE.search(text):
                goal.pop("format", None)
                repairs.append("unsupported_output_format_removed")
            if (("limit" in goal or "limit_span" in goal)
                    and not _LIMIT_CUE.search(text)):
                goal.pop("limit", None)
                goal.pop("limit_span", None)
                repairs.append("unsupported_result_limit_removed")
            for key in ("source", "scope_span", "classification_span"):
                value = goal.get(key)
                if isinstance(value, str) and not _contains(text, value):
                    goal.pop(key, None)
                    if key == "classification_span":
                        goal.pop("classification", None)
                    repairs.append("unsupported_" + key + "_removed")
            if goal.get("relationship") and goal.get("operation") not in {"relationship", "compare"}:
                relation_cue = _has_explicit_relationship_cue(text)
                try:
                    from tools.semantic_relationships import list_relationships
                    named = any(_explicit_registered_relationship_name(text, name)
                                for name in list_relationships())
                except (ImportError, TypeError, ValueError):
                    named = False
                if not relation_cue and not named:
                    goal.pop("relationship", None)
                    repairs.append("unrequested_relationship_slot_removed")
            filters = goal.get("filters")
            if _remove_ungrounded_retrieval_filters(text, goal, filters):
                repairs.append("retrieval_topic_filter_reconciled_to_lexical_query")
            elif isinstance(filters, list) and not list(_filter_evidence(text)):
                before = len(filters)
                filters[:] = [item for item in filters if not (
                    isinstance(item, dict) and item.get("operator") == "eq"
                    and all(isinstance(item.get(key), str) and not _contains(text, item[key])
                            for key in ("field", "value", "evidence"))
                    and not _has_literal_skill_alias(text, item.get("value"))
                    and not _has_bare_posting_skill_modifier(text, item.get("value")))]
                if len(filters) != before:
                    repairs.append("ungrounded_unrequested_filter_removed")
        # A registered supporting metric is redundant when a count goal in
        # the same proposal already covers the exact same population. Keep
        # independent metrics and any mismatched population untouched.
        count_goals = [goal for goal in repaired if goal.get("operation") == "count"]
        if count_goals:
            from tools.metric_registry import METRIC_REGISTRY
            retained = []
            for goal in repaired:
                metric_id = goal.get("metric")
                if goal.get("operation") != "metric" or not isinstance(metric_id, str):
                    retained.append(goal)
                    continue
                contracts = [contract for (name, _version), contract in METRIC_REGISTRY.items()
                             if name == metric_id]
                if len(contracts) != 1:
                    retained.append(goal)
                    continue
                contract = contracts[0]
                population_keys = ("dataset", "scope", "classification", "source",
                                   "filters", "date_field", "date_span")
                signature = tuple((key, goal.get(key)) for key in population_keys)
                redundant = (contract.kind == "supporting" and any(
                    signature == tuple((key, count.get(key)) for key in population_keys)
                    for count in count_goals
                ))
                if redundant:
                    repairs.append("redundant_supporting_metric_goal_removed")
                else:
                    retained.append(goal)
            repaired = retained

        # Identical goals after evidence-only cleanup do not represent distinct
        # user intent. Collapse only exact duplicates; all differing goals and
        # explicit constraints remain in their original order.
        unique, seen = [], set()
        for goal in repaired:
            identity = json.dumps(goal, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            if identity in seen:
                repairs.append("duplicate_grounded_goal_collapsed")
                continue
            seen.add(identity)
            unique.append(goal)
        return unique, list(dict.fromkeys(repairs))

    goal = repaired[0]
    repairs = ["explicit_retrieval_scope_recovered"] if retrieval_recovered else []
    if rank_recovered:
        repairs.append("explicit_category_rank_recovered")
    repairs.extend(_remove_unrequested_rank_group_slots(text, goal))
    if _recover_exact_group_key(text, goal):
        repairs.append("exact_registered_group_key_recovered")
    if _remove_duplicated_group_key_projection(text, goal):
        repairs.append("duplicate_group_key_projection_removed")
    if _recover_document_frequency_rank(text, goal):
        repairs.append("frequency_metric_recovered_as_document_count_rank")
    if _recover_registered_skill_comparison(text, goal):
        repairs.append("registered_skill_comparison_recovered")
    if _remove_unrequested_group_metric(text, goal):
        repairs.append("unrequested_group_metric_removed")

    # Forecast is deferred. Retain a declared period while removing model-added
    # execution parameters the registered forecast contract cannot accept.
    removed_forecast_slots = _normalize_deferred_forecast_slots(goal)
    if removed_forecast_slots:
        repairs.extend(["unsupported_forecast_parameter_removed"] * removed_forecast_slots)

    # row_count and record_count are supporting labels for a raw document
    # count. The semantic resolver already treats them this way, so normalize
    # them before the operation-slot gate instead of rejecting the whole turn.
    if _remove_unrequested_count_group_metric(text, goal):
        repairs.append("unrequested_count_group_metric_removed")

    # Ranking a category by the frequency of documents uses the registered
    # rank_by=document_count contract. A model may incorrectly put a metric
    # ID in the unsupported rank.metric slot; normalize it only when the user
    # explicitly asks for frequency ranking and did not name that metric.
    if (goal.get("operation") == "rank" and isinstance(goal.get("metric"), str)
            and not _contains(text, goal["metric"])
            and _RANK_CUE.search(text) and _FREQUENCY_CUE.search(text)):
        try:
            from tools.metric_registry import get_metric
            from tools.conversation_gateway import OPERATION_CONTRACTS
            get_metric(goal["metric"], "1.0.0")
            if "rank_by" in OPERATION_CONTRACTS["rank"].slots:
                if goal.get("rank_by") in (None, "document_count"):
                    goal.pop("metric", None)
                    goal["rank_by"] = "document_count"
                    repairs.append("frequency_metric_moved_to_registered_document_rank")
        except (KeyError, TypeError, ValueError):
            pass

    # A count has no output projection. Remove only a model-added projection
    # when the user did not ask to display/select columns; preserve explicit
    # projection requests for canonical rejection/clarification.
    if goal.get("operation") == "count" and "fields" in goal:
        requested_projection = _has_explicit_projection_cue(text)
        if not goal.get("fields") or not requested_projection:
            goal.pop("fields", None)
            repairs.append("unsupported_count_projection_removed")

    # Retrieval returns evidence through its registered retrieval contract,
    # not an arbitrary row projection. Ignore only a model-added projection
    # that the user did not ask for; never discard an explicit column request.
    if (goal.get("operation") == "retrieve" and "fields" in goal
            and not _has_explicit_projection_cue(text)):
        goal.pop("fields", None)
        repairs.append("unrequested_retrieval_projection_removed")

    try:
        source_span(text, goal.get("goal_span"))
        if len((goal.get("goal_span") or "").split()) < 2:
            raise ValueError("Insufficient source clause.")
    except ValueError:
        goal["goal_span"] = text
        repairs.append("goal_span_from_single_request")

    # Operational is the contract default. Do not accept a model-invented
    # reference scope unless the user supplied a literal reference source and
    # scope/classification evidence. Explicit reference wording remains a
    # clarification if the proposal does not ground all required slots.
    if goal.get("scope") == "reference":
        explicit = all(isinstance(goal.get(key), str) and _contains(text, goal[key])
                       for key in ("source", "scope_span", "classification_span"))
        if not explicit and not _REFERENCE_SCOPE_CUE.search(text):
            goal["scope"] = "operational"
            for key in ("source", "scope_span", "classification_span", "classification"):
                goal.pop(key, None)
            repairs.append("unsupported_reference_scope_defaulted")

    # Optional source/scope/classification spans are evidence, not authority.
    # Drop only model-added metadata whose span is absent from the user turn;
    # dataset registry defaults then supply the operational classification.
    for key in ("source", "scope_span", "classification_span"):
        value = goal.get(key)
        if isinstance(value, str) and not _contains(text, value):
            goal.pop(key, None)
            if key == "classification_span" and "classification" in goal:
                goal.pop("classification", None)
            repairs.append("unsupported_" + key + "_removed")

    # A relationship slot is meaningful only for a relationship/compare
    # operation. Remove a stray model label on ordinary reads only when the
    # user supplied no relationship cue or registered relationship name.
    if goal.get("relationship") and goal.get("operation") not in {"relationship", "compare"}:
        relation_cue = _has_explicit_relationship_cue(text)
        try:
            from tools.semantic_relationships import list_relationships
            named = any(_explicit_registered_relationship_name(text, name)
                        for name in list_relationships())
        except (ImportError, TypeError, ValueError):
            named = False
        if not relation_cue and not named:
            goal.pop("relationship", None)
            repairs.append("unrequested_relationship_slot_removed")

    # A format is a presentation preference, not a default table instruction.
    if goal.get("format") and not _OUTPUT_SHAPE_CUE.search(text):
        goal.pop("format", None)
        repairs.append("unsupported_output_format_removed")

    # A filter's evidence slot may repeat its exact literal value. Never
    # rewrite an unsupported value, operator, or field.
    filters = goal.get("filters")
    operation_contract = OPERATION_CONTRACTS.get(goal.get("operation"))
    if not isinstance(filters, list) and operation_contract and "filters" in operation_contract.slots:
        # A missing optional list differs from an explicit exclusion. Start
        # empty only when the operation contract accepts filter input, then
        # recover solely from a literal, registry-grounded skill modifier.
        filters = []
        if _recover_bare_posting_skill_filter(text, goal, filters):
            goal["filters"] = filters
            repairs.append("bare_posting_skill_recovered_from_model_field_error")
    if isinstance(filters, list):
        # Use the dataset contract to reconcile the two registered skill
        # field spellings. This is allowed only when exactly one of the pair
        # is supported by that dataset.
        try:
            from tools.dataset_registry import get_operational_contract
            available_fields = set(get_operational_contract(goal["dataset"])["fields"])
        except (KeyError, TypeError, ValueError):
            available_fields = set()
        supported_skill_fields = available_fields & {"skills", "skill_id"}
        if len(supported_skill_fields) == 1:
            supported_skill_field = next(iter(supported_skill_fields))
            for item in filters:
                if isinstance(item, dict) and item.get("field") in {"skills", "skill_id"} \
                        and item["field"] != supported_skill_field:
                    item["field"] = supported_skill_field
                    repairs.append("skill_field_reconciled_to_dataset_contract")

        if _remove_result_limit_echo_skill_filter(text, goal, filters):
            repairs.append("result_limit_echo_removed_from_skill_filter")
        if _remove_model_expanded_month_filters(text, goal, filters):
            repairs.append("model_month_expansion_removed_in_favor_of_date_range")
        if _recover_bare_posting_skill_filter(text, goal, filters):
            repairs.append("bare_posting_skill_recovered_from_model_field_error")
        elif not filters and _recover_explicit_skill_filter_evidence(text, goal, filters):
            goal["filters"] = filters
            repairs.append("explicit_skill_filter_recovered_from_user_evidence")
        if _recover_literal_registered_identifier(text, goal, filters):
            repairs.append("registered_identifier_filter_recovered_from_literal")
        if _remove_reference_catalog_echo(text, goal, filters):
            repairs.append("reference_catalog_echo_removed_from_operational_filters")
        if _reconcile_unfilterable_skill_field(text, goal, filters):
            repairs.append("skill_filter_reconciled_to_registered_filter_field")

        for item in filters:
            if not isinstance(item, dict) or not isinstance(item.get("value"), str):
                continue
            try:
                source_span(text, item.get("evidence"))
            except ValueError:
                try:
                    literal = source_span(text, item["value"])
                except (KeyError, ValueError):
                    continue
                item["evidence"] = literal
                repairs.append("filter_evidence_from_literal_value")
            try:
                source_span(item["evidence"], item["value"])
            except (KeyError, ValueError):
                try:
                    from tools.dataset_registry import get_operational_contract
                    spec = get_operational_contract(goal["dataset"])["fields"].get(item.get("field"), {})
                    if ("filter" in spec.get("roles", ()) and _contains(text, item.get("field", ""))
                            and _contains(text, item["value"])):
                        item["evidence"] = item["value"]
                        repairs.append("filter_evidence_from_literal_value")
                except (KeyError, TypeError, ValueError):
                    pass

        # Dataset classification is a registry scope property, not an
        # analytical field predicate. A literal match to the contract can be
        # normalized to that classification; a contradictory literal remains
        # untouched and the canonical resolver rejects it.
        try:
            from tools.dataset_registry import get_operational_contract
            classification = get_operational_contract(goal["dataset"]).get("classification")
        except (KeyError, TypeError, ValueError):
            classification = None
        if classification:
            before = len(filters)
            kept = []
            for item in filters:
                if (isinstance(item, dict) and item.get("field") == "data_classification"
                        and item.get("operator") == "eq" and item.get("value") == classification
                        and _contains(text, str(item.get("value", "")))):
                    goal["classification"] = classification
                    goal["classification_span"] = item["value"]
                    repairs.append("registered_classification_filter_normalized")
                else:
                    kept.append(item)
            if len(kept) != before:
                filters[:] = kept

        # A projected field echoed as a filter value is a common model slot
        # collision (for example, select `posting_title` plus record_type =
        # `posting_title`). Remove it only when the user explicitly requested
        # projection/retrieval, supplied no filter cue, the proposed field
        # name is absent from the text, and the value exactly equals one of
        # the requested output fields.
        requested_fields = goal.get("fields")
        if (isinstance(requested_fields, list) and requested_fields
                and _has_explicit_projection_cue(text) and _RETRIEVE_CUE.search(text)
                and not list(_filter_evidence(text))):
            before = len(filters)
            filters[:] = [item for item in filters if not (
                isinstance(item, dict) and item.get("operator") == "eq"
                and item.get("value") in requested_fields
                and isinstance(item.get("field"), str) and not _contains(text, item["field"]))]
            if len(filters) != before:
                repairs.append("projection_value_removed_from_unrequested_filter")

        # Remove a wholly ungrounded model filter only when the user expressed
        # no population condition and neither its field, value, nor evidence is
        # literal. Explicit/partly grounded filters remain strict and fail
        # closed; negative filters are never removed by this rule.
        if not list(_filter_evidence(text)):
            # If the user supplied a literal registered identifier, preserve
            # any model predicate on that same identity field, even when its
            # value conflicts. Removing it and recovering the user's value
            # would silently rewrite a contradictory proposal instead of
            # letting the constraint guard reject it.
            literal_identifier_fields = {
                field for field, _value in _registered_identifier_evidence(
                    text, goal.get("dataset")
                )
            }
            before = len(filters)
            filters[:] = [item for item in filters if not (
                isinstance(item, dict) and item.get("operator") == "eq"
                and item.get("field") not in literal_identifier_fields
                and all(isinstance(item.get(key), str) and not _contains(text, item[key])
                        for key in ("field", "value", "evidence"))
                and not _has_literal_skill_alias(text, item.get("value"))
                and not _has_bare_posting_skill_modifier(text, item.get("value"))
                or (isinstance(item, dict) and item.get("operator") == "eq"
                    and item.get("field") not in literal_identifier_fields
                    and str(item.get("value", "")).casefold() in _NON_ENTITY_MODIFIERS
                    and not _has_literal_skill_alias(text, item.get("value"))
                    and not _has_bare_posting_skill_modifier(text, item.get("value")))
            )]
            if len(filters) != before:
                repairs.append("ungrounded_unrequested_filter_removed")
            if _recover_literal_registered_identifier(text, goal, filters):
                repairs.append("registered_identifier_filter_recovered_from_literal")

    # Skill labels are canonicalized by the shared skill registry. When a
    # provider translates a user's exact alias (for example Persian into
    # English), restore the source spelling only if exactly one literal alias
    # maps to that same canonical identifier. Ambiguous labels remain strict.
    if isinstance(filters, list):
        try:
            from tools.computational_engine.skill_ids import ALIASES, canonical
            aliases = {**ALIASES}
            for label in set(ALIASES.values()):
                aliases.setdefault(label, label)
        except (ImportError, AttributeError):
            aliases = {}
            canonical = lambda value: value
        for item in filters:
            if (not isinstance(item, dict) or item.get("field") not in {"skills", "skill_id"}
                    or not isinstance(item.get("value"), str) or _contains(text, item["value"])):
                continue
            target = canonical(item["value"])
            found = {}
            for alias, identifier in sorted(aliases.items(), key=lambda pair: -len(pair[0])):
                if identifier != target:
                    continue
                pattern = (rf"(?<!\w){re.escape(alias)}(?!\w)" if re.fullmatch(r"[\w -]+", alias)
                           else re.escape(alias))
                for match in re.finditer(pattern, text, re.IGNORECASE):
                    literal = match.group(0)
                    found.setdefault(literal.casefold(), literal)
            if len(found) == 1:
                item["value"] = next(iter(found.values()))
                item["evidence"] = item["value"]
                repairs.append("skill_alias_from_literal_source")

        if _canonicalize_localized_skill_filter(text, goal, filters):
            repairs.append("localized_skill_name_reconciled_to_canonical_skill_id")

    # Remove a date field/date value hallucinated into a request with no time
    # expression. If time language exists, preserve it for strict resolution.
    if not list(_date_evidence(text, now or datetime(2000, 1, 1, tzinfo=timezone.utc))) \
            and not _RELATIVE_TIME_CUE.search(_unquoted(text)):
        if goal.get("date_span") or goal.get("date_field"):
            goal.pop("date_span", None)
            goal.pop("date_field", None)
            repairs.append("unsupported_time_slots_removed")

    # Do not let a dangling limit evidence key make a valid Ollama JSON object
    # fail the provider-neutral envelope. Recover only one explicit bounded
    # result-size number; otherwise retain explicit limit language for resolver
    # rejection and remove only unsupported evidence metadata.
    if ("limit" in goal or "limit_span" in goal) and not _LIMIT_CUE.search(text) and not rank_recovered:
        goal.pop("limit", None)
        goal.pop("limit_span", None)
        repairs.append("unsupported_result_limit_removed")
    elif "limit_span" in goal and "limit" not in goal:
        span = goal.get("limit_span")
        numbers = re.findall(r"(?<!\d)[0-9۰-۹٠-٩]+(?!\d)", span) if isinstance(span, str) else []
        if _LIMIT_CUE.search(text) and len(numbers) == 1 and _contains(text, span):
            digits = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
            value = int(numbers[0].translate(digits))
            contract = OPERATION_CONTRACTS.get(goal.get("operation"))
            if 1 <= value <= 500 and contract and "limit" in contract.slots:
                goal["limit"] = value
                repairs.append("limit_from_literal_size_cue")
        if "limit" not in goal:
            goal.pop("limit_span", None)
            repairs.append("unsupported_limit_evidence_removed")

    # For an explicit field-retrieval request, the selected model field IDs
    # must be registered on the selected dataset and non-protected. A user
    # may name a field in natural language (rather than type its storage key),
    # so requiring the canonical identifier to appear verbatim would reject a
    # valid projection before the backend's typed field authorization.
    if _recover_exact_projection_field(text, goal):
        repairs.append("projection_from_registered_field_alias")

    if (goal.get("operation") == "retrieve" and "query" not in goal
            and isinstance(goal.get("fields"), list)
            and goal.get("fields") and _has_explicit_projection_cue(text) and _RETRIEVE_CUE.search(text)):
        try:
            from tools.dataset_registry import get_operational_contract
            from tools.conversation_semantics import PROTECTED_IDENTITY_FIELDS
            registered = get_operational_contract(goal["dataset"])["fields"]
            if all(isinstance(name, str) and name in registered
                   and name not in PROTECTED_IDENTITY_FIELDS
                   for name in goal["fields"]):
                goal["operation"] = "select"
                repairs.append("retrieve_projection_routed_to_select")
        except (KeyError, TypeError, ValueError):
            pass

    # Pair the only explicit period with its only applicable date field. The
    # helper also protects already-populated and multi-goal proposals.
    period_now = now or datetime(2000, 1, 1, tzinfo=timezone.utc)
    repaired, period_recovery = recover_unambiguous_period(text, repaired)
    if period_recovery:
        repairs.append("unambiguous_period_recovered")
        # Temporal recovery runs after ordinary slot cleanup so the date
        # normalizer can use the recovered interval to remove only synthetic
        # model boundary artifacts. Any user-literal exclusion remains intact.
        goal = repaired[0]
        filters = goal.get("filters")
        if _remove_model_expanded_month_filters(text, goal, filters):
            repairs.append("model_month_expansion_removed_in_favor_of_date_range")
            if _recover_bare_posting_skill_filter(text, goal, filters):
                repairs.append("bare_posting_skill_recovered_from_model_field_error")
    if len(repaired) == 1 and _recover_explicit_category_rank(text, repaired[0]):
        repairs.append("explicit_category_rank_recovered")
    return repaired, repairs


_DIALOGUE_ACT_CUES = {
    "greeting": re.compile(r"\b(?:hi|hello|hey|good\s+(?:morning|afternoon|evening))\b|(?:سلام|درود|صبح بخیر|عصر بخیر)", re.I),
    "thanks": re.compile(r"\b(?:thanks?|thank\s+you|much\s+appreciated)\b|(?:ممنون|متشکرم|سپاسگزارم)", re.I),
    "identity": re.compile(r"\b(?:who\s+are\s+you|what\s+are\s+you)\b|(?:تو کی هستی|شما کی هستید)", re.I),
    "capabilities": re.compile(r"\b(?:what\s+can\s+you\s+do|your\s+capabilities)\b|(?:چه کار(?:هایی)? می(?:توانی|تون(?:ی|ید))|قابلیت(?:ها|های) تو)", re.I),
    "cancel": re.compile(r"\b(?:cancel|stop|drop|set\s+aside)\b|(?:لغو کن|متوقف کن|بیخیال|کنار بگذار)", re.I),
    "resume": re.compile(r"\b(?:resume|continue|return\s+to|repeat\s+that)\b|(?:ادامه بده|برگرد به|دوباره بگو)", re.I),
    "correction": re.compile(r"\b(?:correction|i meant|that is wrong|you are wrong)\b|(?:منظورم|اصلاح می کنم|اشتباه است)", re.I),
    "clarification": re.compile(r"\b(?:what did you mean|what do you mean|explain what you said)\b|(?:منظورت چه بود|منظورت چیست|چه منظوری داشتی)", re.I),
    "unsupported": re.compile(r"\b(?:book|pay|purchase|transfer|delete|change|update)\b|(?:رزرو کن|پرداخت کن|بخر|انتقال بده|حذف کن|تغییر بده)", re.I),
}


def normalize_dialogue_acts(text, acts, *, has_analytical_goals=False):
    """Keep only dialogue acts whose known cue appears in the user turn."""
    if not isinstance(acts, list):
        return acts, []
    # `unknown` is a classifier fallback intent, not a dialogue act. If kept
    # beside a valid goal it contaminates the canonical intent set.
    kept = [act for act in acts if act != "unknown" and (act not in _DIALOGUE_ACT_CUES or
            _DIALOGUE_ACT_CUES[act].search(text))]
    repairs = []
    # `general` is a catch-all for direct conversation, not an independent act
    # that can accompany a registered analytical operation. In particular,
    # model-generated filler replies must not turn a count/metric/relationship
    # into a mixed intent. Specific, user-grounded acts (greeting, thanks, etc.)
    # remain eligible below.
    if has_analytical_goals and "general" in kept:
        kept = [act for act in kept if act != "general"]
        repairs.append("generic_dialogue_act_removed_for_analytical_goal")
    # A salutation at the start of a mixed conversational/analytical request
    # is an independent act even when the model omits it. Do not infer greetings
    # from quoted or embedded words later in the request.
    if (has_analytical_goals and "greeting" not in kept
            and re.match(r"^\s*(?:hi|hello|hey|good\s+(?:morning|afternoon|evening)|سلام|درود)(?=\b|[,،!])",
                         text, re.I)):
        kept.append("greeting")
        repairs.append("leading_greeting_recovered")

    # Refuse clear user-directed side effects without depending on a model
    # choosing the unsupported label. Keep the detector deliberately anchored
    # to imperative requests and require no analytical goal in the same turn.
    if not has_analytical_goals and _EXTERNAL_ACTION_ONLY.search(_unquoted(text)):
        kept = [act for act in kept if act not in {"general", "unknown"}]
        if "unsupported" not in kept:
            kept.append("unsupported")
            repairs.append("explicit_external_action_refused")
    if has_analytical_goals and "unsupported" in kept and not _DIALOGUE_ACT_CUES["unsupported"].search(text):
        kept = [act for act in kept if act != "unsupported"]
    if "unknown" in acts:
        repairs.append("unknown_dialogue_act_removed")
    if kept != acts:
        repairs.append("unsupported_dialogue_acts_removed")
    return kept, repairs


_FOLLOWUP_CHANGE_CUE = re.compile(
    r"\b(?:instead|now|only|this\s+time|keep(?:ing)?|leave(?:ing)?|unchanged)\b|"
    r"(?:حالا|اکنون|فقط|این بار|به جای|جایگزین|در نظر بگیر|همان تاریخ|تاریخ را تغییر نده)",
    re.I,
)
_ANAPHORIC_COUNT_FOLLOWUP = re.compile(
    r"\bhow\s+many\s+of\s+(?:those|these|them)\b|"
    r"\b(?:count|how\s+many)\s+(?:of\s+)?(?:those|these|them)\b|"
    r"(?:چند(?:تا| مورد)?|تعداد(?:شان|شون)?)\s+(?:از\s+)?(?:آنها|آن‌ها|اینها|این‌ها|همانها|همان‌ها)\b",
    re.I,
)
_ELLIPTICAL_YEAR_FOLLOWUP = re.compile(
    r"\s*(?:and\s+(?:in|for|during)\s+|و\s+(?:در\s+)?(?:سال\s+)?)[0-9۰-۹٠-٩]{4}\s*[?؟.]?\s*",
    re.I,
)
_PERSIAN_POPULATION_FOLLOWUP = re.compile(
    r"^\s*(?:و\s+)?(?:از\s+)?(?:همان[‌ ]?ها|آن[‌ ]?ها|این[‌ ]?ها|"
    r"(?:همان|آن|این)\s+(?:آگهی|سند|رکورد|مورد)(?:[‌ ]?های?)?)\s+"
    r"(?:در|برای|طی)\s+(?:سال\s+)?[0-9۰-۹٠-٩]{4}\s+"
    r"(?:چند(?:\s*تا)?|چه\s+تعداد)\s+(?:آگهی|سند|رکورد|مورد)"
    r"(?:\s+(?:منتشر\s+شده|انتشار\s+یافته|وجود\s+دارد|بوده(?:‌|\s*)است|بودند|هستند))?"
    r"(?:\s+(?:است|اند|داریم))?\s*[؟?!.,،]*\s*$",
    re.I,
)


def is_elliptical_year_followup(text):
    return _ELLIPTICAL_YEAR_FOLLOWUP.fullmatch(text) is not None


def is_anaphoric_count_followup(text):
    """Whether a count explicitly depends on a prior population in this turn."""
    return bool(isinstance(text, str) and _ANAPHORIC_COUNT_FOLLOWUP.search(_unquoted(text)))


def _bind_anaphoric_count_continuation(text, goal, previous_goal):
    """Bind a literal count refinement to the owner's verified count context.

    The existing resolver performs the merge and validation. This marker is
    added only when the authenticated session has one prior operational count,
    the proposal names that same source and count operation, the user uses an
    explicit population anaphor, and the proposal contains a new explicit
    temporal or filter constraint. Otherwise normal validation remains strict.
    """
    prior = getattr(previous_goal, "read", None)
    if (prior is None or prior.scope != "operational" or prior.operation != "count"
            or not is_anaphoric_count_followup(text)
            or not isinstance(goal, dict)
            or goal.get("scope") != "operational"
            or goal.get("operation") != "count"
            or goal.get("dataset") != prior.dataset
            or goal.get("continuation") is not None
            or any(goal.get(key) for key in ("metric", "relationship", "keys", "fields", "output_fields"))):
        return False
    filters = goal.get("filters")
    has_filters = isinstance(filters, list) and bool(filters)
    has_period = bool(goal.get("date_field") and goal.get("date_span"))
    if not (has_filters or has_period):
        return False
    if isinstance(filters, list) and filters:
        try:
            for item in filters:
                if (not isinstance(item, dict) or item.get("operator") not in {"eq", "neq"}
                        or not isinstance(item.get("value"), str)
                        or not isinstance(item.get("evidence"), str)):
                    return False
                literal = source_span(text, item["evidence"])
                source_span(literal, item["value"])
        except (KeyError, TypeError, ValueError):
            return False
    goal["continuation"] = "refine"
    return True


def recover_explicit_followup_proposal(text, previous_goal):
    """Recover one literal date/skill refinement from a verified count context.

    This is intentionally limited to one registered operational count and one
    unambiguous changed field. The resolver still validates the resulting
    continuation and carries unchanged constraints from the prior goal.
    """
    read = getattr(previous_goal, "read", None)
    if (read is None or read.scope != "operational" or read.operation != "count"
            or not (_FOLLOWUP_CHANGE_CUE.search(text) or is_elliptical_year_followup(text)
                    or _ANAPHORIC_COUNT_FOLLOWUP.search(text)
                    or _PERSIAN_POPULATION_FOLLOWUP.fullmatch(text))):
        return None
    from tools.dataset_registry import get_operational_contract, operational_dataset_ids
    if read.dataset not in operational_dataset_ids():
        return None
    base = {"operation": "count", "dataset": read.dataset, "scope": "operational",
            "goal_span": text, "continuation": "refine", "filters": []}

    # First use the existing period parser and dataset date contract. A single
    # absolute period is required; relative or ambiguous dates remain unresolved.
    period_evidence = list(_date_evidence(text, datetime(2000, 1, 1, tzinfo=timezone.utc)))
    if len(period_evidence) == 1 and period_evidence[0][1] is not None:
        normalized, _ = normalize_proposal_evidence(text, [base])
        proposal = normalized[0]
        if proposal.get("date_field") and proposal.get("date_span"):
            proposal["continuation"] = "refine"
            return proposal

    # A skill replacement is accepted only when the message supplies exactly
    # one positive registered skill alias. Negative or mixed filters are never
    # converted into a replacement.
    try:
        from tools.computational_engine.skill_ids import ALIASES, canonical
        skill_aliases = {**ALIASES, **{value: value for value in ALIASES.values()}}
        contract = get_operational_contract(read.dataset)["fields"]
        skill_fields = [name for name in ("skills", "skill_id")
                        if name in contract and "filter" in contract[name].get("roles", ())]
        if len(skill_fields) != 1:
            return None
    except (AttributeError, ImportError, KeyError, TypeError, ValueError):
        return None

    # A replacement cue is not a population-filter cue in ordinary prose, so
    # match only exact aliases in its bounded operand and never scan a whole
    # sentence for a convenient skill token.
    replacement = re.search(
        r"\b(?:instead\s+use|use|switch\s+to|replace\s+with)\s+|"
        r"(?:به جای\s+[^،,]+\s+از\s+)|(?:از\s+)(?=[\w+#.-]+\s+استفاده(?:\s+کن)?)",
        text, re.I,
    )
    if not replacement:
        return None
    operand = text[replacement.end():]
    boundary = re.search(
        r",\s*(?:keep(?:ing)?|leav(?:e|ing))\b|[.!؟?؛;]|"
        r"\s+and\s+(?=(?:keep(?:ing)?|leav(?:e|ing))\b)|\s+but\s+",
        operand, re.I,
    )
    if boundary:
        operand = operand[:boundary.start()]
    # A replacement operand must identify exactly one value. Do not accept
    # the first recognized alias while ignoring another coordinated value.
    if re.search(r"\b(?:and|or)\b|\s+و\s+", operand, re.I):
        return None
    matches = []
    for alias in sorted(skill_aliases, key=len, reverse=True):
        pattern = (rf"(?<!\w){re.escape(alias)}(?!\w)" if re.fullmatch(r"[\w -]+", alias)
                   else re.escape(alias))
        matches.extend((match.group(0), skill_aliases[alias])
                       for match in re.finditer(pattern, operand, re.I))
    canonical_ids = {identifier for _, identifier in matches}
    literals = {literal.casefold(): literal for literal, _ in matches}
    if len(canonical_ids) == 1 and len(literals) == 1:
        candidate = next(iter(literals.values()))
    elif not matches:
        # A new skill may be present in the operational dataset before it is
        # added to the alias dictionary. Accept one literal token only; the
        # canonical resolver must still ground it against authorized data.
        token = re.fullmatch(r"\s*([\w+#.-]+)\s*", operand, re.UNICODE)
        if not token or token[1].casefold() in _NON_ENTITY_MODIFIERS:
            return None
        candidate = token[1]
    else:
        return None
    proposal = {**base, "filters": [{"field": skill_fields[0], "operator": "eq",
                                     "value": candidate, "evidence": candidate}]}
    return proposal


def _has_literal_skill_alias(text, value):
    if not isinstance(value, str):
        return False
    try:
        from tools.computational_engine.skill_ids import ALIASES, canonical
    except (ImportError, AttributeError):
        return False
    target = canonical(value)
    for alias, identifier in ALIASES.items():
        if identifier != target:
            continue
        pattern = (rf"(?<!\w){re.escape(alias)}(?!\w)" if re.fullmatch(r"[\w -]+", alias)
                   else re.escape(alias))
        if re.search(pattern, _unquoted(text), re.I):
            return True
    return False


def _registered_identifier_evidence(text, dataset):
    """Return literal identifiers whose exact fields are filterable here.

    Reuse the existing identifier recognizer and dataset field contract. This
    does not resolve an entity or authorize a read; the semantic resolver still
    grounds each recovered equality against the selected operational source.
    """
    try:
        from tools.dataset_registry import DATASET_PROFILES
        from tools.conversation_semantics import PROTECTED_IDENTITY_FIELDS
        from tools.search import ENTITY_PATTERNS
        profile = DATASET_PROFILES.get(dataset)
        if profile is None:
            return ()
        fields = profile["fields"]
    except (ImportError, KeyError, TypeError, ValueError):
        return ()
    found = []
    source = _unquoted(text)
    for field, pattern in ENTITY_PATTERNS.items():
        spec = fields.get(field)
        if (not spec or "filter" not in spec.get("roles", ())
                or field in PROTECTED_IDENTITY_FIELDS):
            continue
        found.extend((field, match.group(0)) for match in pattern.finditer(source))
    return tuple(dict.fromkeys(found))


def _recover_literal_registered_identifier(text, goal, filters):
    """Preserve one exact registered identifier omitted by the model."""
    if not isinstance(filters, list) or goal.get("logic", "and") != "and":
        return False
    identifiers = _registered_identifier_evidence(text, goal.get("dataset"))
    if len(identifiers) != 1:
        return False
    field, value = identifiers[0]
    # A quoted retrieval topic is sometimes mislabeled as the identifier.
    # Only replace that exact topic when the user separately supplied one
    # registered identifier. Contradictory identifiers remain strict.
    if goal.get("operation") == "retrieve" and not list(_filter_evidence(text, retrieval_query=True)):
        quoted = {match[0][1:-1].casefold() for match in _QUOTED.finditer(text)}
        for item in filters:
            if (isinstance(item, dict) and item.get("operator") in {"eq", "contains"}
                    and isinstance(item.get("value"), str) and item["value"].casefold() == value.casefold()
                    and (item.get("field") != field or item.get("operator") != "eq")
                    and not any(isinstance(other, dict) and other is not item and other.get("field") == field
                                for other in filters)):
                item.update(field=field, operator="eq", value=value, evidence=value)
                return True
            if (isinstance(item, dict) and item.get("field") == field and item.get("operator") == "eq"
                    and isinstance(item.get("value"), str) and item["value"].casefold() in quoted
                    and item["value"].casefold() != value.casefold()):
                item.update(value=value, evidence=value)
                return True
    # A proposed predicate on this same identity field is authoritative for
    # later validation. Never overwrite or reverse it during recovery.
    if any(isinstance(item, dict) and item.get("field") == field for item in filters):
        return False
    filters.append({"field": field, "operator": "eq", "value": value, "evidence": value})
    return True


def _has_bare_posting_skill_modifier(text, value):
    """Keep a possibly misclassified bare skill for strict downstream resolution."""
    if not isinstance(value, str):
        return False
    if value.casefold().strip() in _NON_ENTITY_MODIFIERS:
        return False
    source = _unquoted(text)
    tokens = set(re.findall(r"[\w+#.-]+", value, re.UNICODE))
    for match in _POSTING_NOUN.finditer(source):
        prefix = source[:match.start()].rstrip()
        token = re.search(r"(?P<value>[\w+#.-]+)$", prefix, re.UNICODE)
        if token and token["value"].casefold() in {part.casefold() for part in tokens}:
            return True
    return False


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
    # A total count cannot answer an explicit breakdown or a documented
    # course-coverage request. Reject incomplete proposals before any read.
    if (re.search(r"به\s+تفکیک|بر\s+اساس\s+وضعیت\s+تحصیلی|\bby\s+(?:year|status)\b", text, re.I)
            and not any(goal.operation in {"group", "rank", "metric"} for _, goal in ready)):
        return False
    if (re.search(r"چند\s+درس.{0,60}شاهد\s+مستند", text, re.I)
            and not any("documented_course_coverage" == proposal.get("metric")
                        for proposal, _ in ready)):
        return False
    # A scalar count cannot satisfy an explicit category ranking, even when
    # other model-supplied slots prevent safe normalization.
    for proposal, goal in ready:
        if goal.operation == "count" and _recover_explicit_category_rank(text, dict(proposal)):
            return False

    def covered(clause, candidates, *, check_joins=True):
        for period in _date_evidence(clause, now):
            if not any(_covered_period(period, proposal, goal) for proposal, goal in candidates):
                return False
        for proposal, goal in candidates:
            for field, value in _registered_identifier_evidence(clause, goal.dataset):
                if not any(
                    isinstance(item, dict) and item.get("field") == field
                    and item.get("operator") == "eq"
                    and isinstance(item.get("value"), str)
                    and item["value"].casefold() == value.casefold()
                    for item in proposal.get("filters", [])
                ):
                    return False
        retrieval_query = any(
            goal.operation == "retrieve" and goal.retrieval_request is not None
            and goal.retrieval_request.query is not None
            for _proposal, goal in candidates
        )
        filter_clause = clause
        if any(proposal.get("metric") == "documented_content_alignment_ranking" for proposal, _ in candidates):
            # This names the alignment measure, not a skill membership filter.
            filter_clause = re.sub(r"با\s+مهارت[‌\s]*های\s+بازار", "", filter_clause)
        if any(goal.operation == "metric" and ("documented_course_coverage", "1.0.0") in goal.metrics
               for _, goal in candidates):
            # Here the phrase names the registered measure, not a population filter.
            filter_clause = re.sub(r"دارای\s+شاهد\s+مستند", "", filter_clause, flags=re.I)
        if any(goal.operation == "select" and goal.dataset == "national_curriculum_catalog"
               and goal.read and "source_document" in goal.read.fields for _, goal in candidates):
            # A request for the source of a claim is a projection instruction.
            filter_clause = re.sub(r"منبع\s+ادعای\s+مربوط\s+به\s+", "", filter_clause, flags=re.I)
        if retrieval_query:
            # A separate request to explain whether evidence supports a
            # claim is an answer instruction, not a population predicate.
            filter_clause = re.sub(
                r"(?im)(^|(?<=[.!?])\s+)explain\s+whether\s+[^.!?]+",
                r"\1", clause,
            )
        filters = list(_filter_evidence(filter_clause, retrieval_query=retrieval_query))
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
