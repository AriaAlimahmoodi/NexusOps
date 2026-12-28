"""Planner-facing semantics. Proposed values remain separate from authorized reads."""
from __future__ import annotations
from calendar import month_name, month_abbr
from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re
from typing import TYPE_CHECKING

from tools.conversation_calendar import civil_date, new_year, MONTHS
from tools.metric_registry import METRIC_REGISTRY

if TYPE_CHECKING:
    from tools.analytical_access import ReadRequest
    from tools.analytics_engine.models import FilterCondition, FilterGroup
    from tools.retrieval_contract import RetrievalRequest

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
    # Adjacent full years joined by 'and' describe a contiguous interval;
    # non-adjacent years require disjunction, not invented intermediate years.
    adjacent = re.fullmatch(r"([0-9]{4}) (?:and|و) ([0-9]{4})(?: combined| با هم)?", value)
    if adjacent:
        left, right = adjacent.groups()
        if int(right) != int(left) + 1:
            return None
        start, end = interpret_period(left, now), interpret_period(right, now)
        return Period(start.start, end.end_exclusive) if start and end and start.end_exclusive == end.start else None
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
    explicit_year = re.fullmatch(
        r"(?:calendar\s+year|year|سال(?:\s+(?:تقویمی|میلادی))?)\s+([0-9]{4})",
        value,
    )
    if explicit_year:
        # Accept a literal named-year span exactly as written by the user or
        # proposal model. The existing bare-year resolver still decides
        # whether it is a supported Gregorian or Solar Hijri year.
        return interpret_period(explicit_year.group(1), now)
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



def resolved_schema_mentions(entities, proposal, goal):
    """Only accept source and field labels covered by a validated goal."""
    from tools.conversation_gateway import source_span

    if not goal.planner_ready:
        return set()

    source = proposal.get("source") or proposal.get("goal_span")
    if not isinstance(source, str):
        return set()

    def normalized(value):
        return re.sub(
            r"[\s_\-\u200c]+", " ", value.strip().casefold()
        )

    allowed = {normalized(goal.dataset)}
    from tools.dataset_registry import get_dataset_profile, get_operational_contract
    try:
        description = get_dataset_profile(goal.dataset)["description"]
    except ValueError:
        description = get_operational_contract(goal.dataset)["description"]
    allowed.add(normalized(description))

    if goal.read:
        allowed.update(
            normalized(field)
            for field in (*goal.read.fields, *goal.read.keys)
        )

    covered = set()

    for entity in entities:
        if normalized(entity) not in allowed:
            continue
        try:
            source_span(source, entity)
        except ValueError:
            continue
        covered.add(entity)

    return covered


@dataclass(frozen=True)
class GroundedEntity:
    source: str
    canonical: str
    dataset: str
    field: str
    trace_id: str


def ground_entities(spans, dataset, access, *, field=None, scope="operational", classification=None):
    from tools.analytical_access import ReadRequest, validate_read_request
    from tools.analytics_engine.models import FilterCondition, FilterOperator
    from tools.dataset_registry import get_operational_contract
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
    from tools.semantic_relationships import CATALOG, EVIDENCE, OUTCOMES, RULES
    from tools.computational_engine.skill_ids import canonical as canonical_skill
    allowed = {IRAN_CE_POSTINGS_ID: ("skills", "job_field"),
               CATALOG: ("course_id", "program_id", "specialization", "study_level", "course_name", "course_name_en",
                         "course_name_fa", "program_name_fa", "specialization_fa"),
               RULES: ("program_id", "program_name_fa", "degree_level"),
               EVIDENCE: ("skill_id", "program_id", "course_id", "specialization", "study_level"),
               OUTCOMES: ("degree", "program_id", "job_field")}
    fields = allowed.get(dataset, ())
    if scope == "reference":
        if not isinstance(classification, str):
            raise ValueError("Reference scope requires an explicit classification.")
        from tools.dataset_registry import get_dataset_profile, get_dataset_query_fields
        query_fields = get_dataset_query_fields(get_dataset_profile(dataset), classification)
        fields = tuple(name for name, spec in query_fields.items()
                       if name in {"skills", "skill_id", "job_field", "course_id", "program_id",
                                   "specialization", "study_level", "degree", "degree_level"}
                       and spec.get("type") == "keyword" and "filter" in spec.get("roles", ()))
    if fields and field is None:
        field = fields[0]
    if field not in fields:
        return ()
    if not field or access is None:
        return ()
    if scope == "operational" and field not in get_operational_contract(dataset)["fields"]:
        return ()
    candidates = tuple((span, canonical_skill(span) if field in {"skills", "skill_id"} else
                        span.casefold() if field in {"job_field", "specialization", "study_level", "degree", "degree_level"}
                        else span)
                       for span in dict.fromkeys(spans))
    if not candidates or len(candidates) > 8:
        return ()
    request = ReadRequest(dataset, "counts", scope=scope, classification=classification, facets=tuple(
        (str(i), FilterCondition(field, FilterOperator.EQ, canonical))
        for i, (_, canonical) in enumerate(candidates)))
    validate_read_request(request)
    result = access.execute(request)
    if not result.complete or result.status != "success":
        return ()
    counts = result.data.get("counts", {})
    return tuple(GroundedEntity(span, canonical, dataset, field, result.trace_id)
                 for i, (span, canonical) in enumerate(candidates)
                 if counts.get(str(i), 0) > 0
                 and (field not in {"course_id", "course_name", "course_name_en", "course_name_fa"} or counts[str(i)] == 1))



# Surface forms for established definitions with materially specific semantics.
def ground_course_pair(program, course, access):
    from tools.analytical_access import ReadRequest
    from tools.analytics_engine.models import FilterCondition, FilterOperator
    from tools.semantic_relationships import CATALOG, PROGRAM_COURSE_KEY

    if access is None:
        return ()
    values = (program, course)
    result = access.execute(ReadRequest(CATALOG, "count", filters=tuple(
        FilterCondition(field, FilterOperator.EQ, value)
        for field, value in zip(PROGRAM_COURSE_KEY, values, strict=True))))
    if result.status != "success" or not result.complete or result.data.get("total_documents") != 1:
        return ()
    return tuple(GroundedEntity(span, span, CATALOG, field, result.trace_id)
                 for field, span in zip(PROGRAM_COURSE_KEY, values, strict=True))


# Shared access boundary for conversational analytics (not language rules).
PROTECTED_IDENTITY_FIELDS = frozenset({
    "person_id", "degree_episode_id", "linked_prior_episode_id", "student_id",
    "record_id", "status_record_id", "completion_record_id", "feedback_term_id",
})


@dataclass(frozen=True)
class Ranking:
    measure: str
    direction: str
    limit: int


@dataclass(frozen=True)
class ValidatedGoal:
    intent: str
    operation: str
    dataset: str | None = None
    classification: str | None = None
    scope: str = "operational"
    read: ReadRequest | None = None
    entities: tuple[GroundedEntity, ...] = ()
    metrics: tuple[tuple[str, str], ...] = ()
    relationship: str | None = None
    periods: tuple[Period, ...] = ()
    output_format: str | None = None
    status: str = "needs_clarification"
    issue: str | None = None
    metric_inputs: tuple[tuple[str, tuple[str, ...]], ...] = ()
    relationship_keys: tuple[tuple[str, tuple[str, ...]], ...] = ()
    ranking: Ranking | None = None
    reference_sources: tuple[tuple[str, str], ...] = ()
    retrieval_request: RetrievalRequest | None = None


    @property
    def planner_ready(self) -> bool:
        has_plan = self.read is not None or (
            self.operation == "retrieve" and self.retrieval_request is not None
        )
        return has_plan and self.issue is None and self.status in {"ready", "deferred"}

    @property
    def runtime_capability(self) -> str:
        if self.status == "deferred":
            return "deferred"
        if self.planner_ready:
            if self.operation == "retrieve" and self.retrieval_request is not None:
                return "phase6_retrieval"
            return "phase3_read"
        return "unavailable"


def _literal_limit_value(literal):
    """Interpret an explicitly quoted numeral or Persian number word."""
    words = {"سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "هفت": 7,
             "هشت": 8, "نه": 9, "ده": 10, "five": 5, "ten": 10}
    if literal.strip() in words:
        return words[literal.strip()]
    digits = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    numbers = re.findall(r"(?<!\d)[0-9۰-۹٠-٩]+(?!\d)", literal)
    return int(numbers[0].translate(digits)) if len(numbers) == 1 else None


def _verified_limit(proposal, message, goal_clause, explicit_query_matches,
                    operation, dataset, scope, keys, raw_filters):
    from tools.conversation_gateway import OPERATION_CONTRACTS, source_span
    from tools.literal_market_intent import is_all_skill_ranking
    limit = proposal.get("limit", 25)
    if explicit_query_matches and isinstance(goal_clause, str):
        explicit = re.findall(
            r"(?i)(?:\bat\s+most\s+|\bup\s+to\s+|حداکثر\s+)"
            r"([0-9۰-۹٠-٩]+)\s*(?:results?\b|نتیجه)", goal_clause)
        if explicit:
            digits = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
            if len(explicit) != 1:
                raise ValueError("unverified_limit")
            bound = int(explicit[0].translate(digits))
            maximum = OPERATION_CONTRACTS["retrieve"].max_limit
            if maximum is None or not 1 <= bound <= maximum or ("limit" in proposal and limit != bound):
                raise ValueError("unverified_limit")
            limit = bound
    if "limit" not in proposal:
        return limit
    if type(limit) is not int:
        raise ValueError("unverified_limit")
    if (operation == "rank" and dataset == "job_postings_synthetic_iran_ce"
            and scope == "operational" and keys == ("skills",) and not raw_filters
            and not proposal.get("date_span") and proposal.get("rank_by") == "document_count"
            and limit == 500 and not proposal.get("limit_span") and is_all_skill_ranking(message)):
        return limit
    literal_span = proposal.get("limit_span")
    if literal_span:
        try:
            literal = source_span(message, literal_span)
        except ValueError:
            raise ValueError("unverified_limit") from None
        if _literal_limit_value(literal) != limit:
            raise ValueError("unverified_limit")
    else:
        clause = source_span(message, proposal.get("goal_span", ""))
        digits = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
        numbers = re.findall(r"(?<!\d)[0-9۰-۹٠-٩]+(?!\d)", clause)
        if sum(int(n.translate(digits)) == limit for n in numbers) != 1:
            raise ValueError("unverified_limit")
    return limit


def resolve_goal(proposal, message, now, access, *, require_goal_span=False, previous_goal=None):
    from dataclasses import replace
    from tools.analytical_access import ReadRequest, validate_read_request
    from tools.analytics_engine.models import FilterCondition, FilterGroup, FilterLogic, FilterOperator as Op
    from tools.analytics_engine.models import SortSpec, SortOrder
    from tools.conversation_gateway import ANALYTICAL_INTENTS, OPERATION_CONTRACTS, source_span
    from tools.dataset_registry import get_operational_contract
    from tools.semantic_relationships import CATALOG, get_relationship

    intent = proposal.get("intent")
    operation = proposal.get("operation")
    if not isinstance(intent, str) or intent not in ANALYTICAL_INTENTS or not isinstance(operation, str):
        return ValidatedGoal("analysis", "", issue="invalid_goal")
    goal = ValidatedGoal(intent, operation)
    stage = "operation"
    try:
        contract = OPERATION_CONTRACTS.get(operation)
        if contract is None:
            raise ValueError("unsupported_operation")
        if not contract.accepts_intent(intent):
            raise ValueError("incompatible_intent_operation")
        if operation == "forecast":
            return replace(goal, status="deferred")
        stage = "source_scope"
        if require_goal_span and not proposal.get("goal_span"):
            raise ValueError("missing_goal_span")
        if require_goal_span:
            message = source_span(message, proposal["goal_span"])
        # A single goal owns the entire request. An optional clause boundary
        # can be narrower than the literal source without changing that scope.
        dataset = proposal["dataset"]
        from tools.dataset_registry import resolve_scope
        scope = proposal.get("scope", "operational")
        source = proposal.get("source")
        if scope == "reference":
            source_span(message, source)
            classification = proposal.get("classification")
            if not classification or not proposal.get("scope_span") or not proposal.get("classification_span"):
                raise ValueError("incomplete_reference_scope")
            source_span(message, proposal["scope_span"])
            source_span(message, proposal["classification_span"])
            resolve_scope(scope, dataset_id=dataset, classification=classification)
        elif scope == "operational":
            classification = get_operational_contract(dataset)["classification"]
            # Registry identifiers and user quotations are different types of
            # evidence. An inferred source requires an explicit model scope
            # and a literal goal clause; it is not a literal source mention.
            if source is None or source == dataset:
                if proposal.get("scope") != "operational":
                    # Legacy proposals may still carry a genuinely quoted ID.
                    source_span(message, source)
                else:
                    source_span(message, proposal.get("goal_span"))
            else:
                source_span(message, source)
            if proposal.get("classification") not in (None, classification):
                raise ValueError("invalid_source_scope")
        else:
            raise ValueError("invalid_source_scope")

        goal = replace(goal, operation=operation, dataset=dataset,
                       classification=classification, scope=scope)
        stage = "relationship"
        relationship = proposal.get("relationship")
        if operation == "relationship" and not relationship:
            raise ValueError("missing_relationship")
        if relationship:
            definition = get_relationship(relationship)
            if scope != "operational" or dataset not in {definition.left.dataset, definition.right.dataset}:
                raise ValueError("relationship_not_applicable")
            # The public course_witness compiler is catalog-anchored. A proposal
            # anchored on course_skill_evidence cannot be reinterpreted safely:
            # right-side filters such as review_status are not catalog filters.
            # Fail before entity grounding or any read.
            if relationship == "course_witness" and dataset != definition.left.dataset:
                raise ValueError("relationship_not_applicable")
        blocked = PROTECTED_IDENTITY_FIELDS
        stage = "projection"
        explicit_fields = tuple(proposal.get("output_fields", ()))
        legacy_fields = tuple(proposal.get("fields", ()))
        if (set(explicit_fields) | set(legacy_fields)) & PROTECTED_IDENTITY_FIELDS:
            return replace(goal, status="unauthorized", issue="protected_identity")
        # Two nonempty projections may not silently contradict one another.
        if explicit_fields and legacy_fields and explicit_fields != legacy_fields:
            raise ValueError("conflicting_projection")
        fields = explicit_fields or legacy_fields
        goal_clause = None
        explicit_query_matches = ()
        if operation in {"retrieve", "select"}:
            # Legacy internal callers may omit goal_span when the source and
            # request are already unambiguous. Public model handoffs set
            # require_goal_span and are rejected earlier when it is absent.
            goal_clause = (source_span(message, proposal["goal_span"])
                           if proposal.get("goal_span") else "")
            explicit_query_matches = tuple(re.finditer(
                r'(?i)(?:\b(?:search\s+(?:query|phrase|term)|exact\s+query)\b|عبارت\s+جست[‌\s-]*وجو(?:ی\s+دقیق)?)'
                r'\s*[:：]?\s*(?:"([^"\r\n]+)"|«([^»\r\n]+)»)',
                goal_clause,
            ))
            if explicit_query_matches and operation == "select":
                if not re.search(r"\bretrieve\b.*\bevidence\b|بازیابی.*شواهد|شواهد.*بازیابی",
                                 goal_clause, re.I) or explicit_fields:
                    raise ValueError("incompatible_read_parameters")
                # Asking to cite a source is retrieval provenance, not a
                # request to project the dataset's legacy "source" column.
                projection_clause = re.sub(
                    r"\bcite\s+(?:(?:its|the|your)\s+)?sources?\b",
                    "", goal_clause, flags=re.I,
                )
                if any(re.search(r"(?<!\w)" + re.escape(field) + r"(?!\w)", projection_clause, re.I)
                       for field in fields):
                    raise ValueError("incompatible_read_parameters")
                operation = "retrieve"
                fields = ()
                goal = replace(goal, intent="analysis", operation=operation)
        keys = tuple(proposal.get("keys", ()))
        sort_field = proposal.get("sort")
        raw_filters = proposal.get("filters", [])
        if not isinstance(raw_filters, list) or len(raw_filters) > 8:
            raise ValueError("invalid_filters")
        referenced_fields = {*fields, *keys, sort_field, *(entry["field"] for entry in raw_filters)}
        if referenced_fields & blocked:
            return replace(goal, status="unauthorized", issue="protected_identity")
        stage = "filter"
        lookup_fields = {"skills", "skill_id", "job_field", "course_id", "program_id", "specialization", "study_level",
                         "course_name", "course_name_en", "course_name_fa", "program_name_fa", "specialization_fa",
                         "degree", "degree_level"}
        filters: list[FilterCondition | FilterGroup] = []
        grounded = []
        verified = []
        for entry in raw_filters:
            field = entry["field"]
            operator = entry["operator"]
            if field == "skills":
                operator = {"contains": "eq", "not_contains": "neq"}.get(operator, operator)
            op = Op(operator)
            if op not in {Op.EQ, Op.NEQ}:
                raise ValueError("unsupported_filter_operator")
            value = source_span(message, entry["value"])
            evidence = source_span(message, entry["evidence"])
            source_span(evidence, value)
            temporal_evidence = evidence.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"))
            if re.search(r"\b(?:year|month|week|day|سال|ماه|هفته|روز)\b|\b(?:12[0-9]{2}|13[0-9]{2}|14[0-9]{2}|1[89][0-9]{2}|20[0-9]{2})\b",
                         temporal_evidence.casefold()):
                raise ValueError("misplaced_temporal_filter")
            # The model interprets polarity and selects the registry field.
            # Validate the literal evidence and entity against the data contract,
            # without reinterpreting the user's language in Python.
            verified.append((field, op, value))
        # Retrieval searches may legitimately ask for an identifier that does
        # not exist. Keep a literal, registry-recognized identifier as an exact
        # typed predicate and let the complete retrieval result establish
        # presence or absence. Requiring a pre-read entity lookup here turns a
        # valid no-match question into clarification and can otherwise leave
        # only a broad lexical query. Other operations still require positive
        # entity grounding before execution.
        retrieval_identifiers = set()
        if operation == "retrieve":
            from tools.conversation_constraint_evidence import _registered_identifier_evidence
            retrieval_identifiers = set(_registered_identifier_evidence(
                source_span(message, proposal.get("goal_span", "")), dataset,
            ))
        joint = {}
        if (operation != "retrieve" and scope == "operational" and dataset == CATALOG
                and proposal.get("logic", "and") == "and"):
            programs = [value for field, op, value in verified if field == "program_id" and op == Op.EQ]
            courses = [value for field, op, value in verified if field == "course_id" and op == Op.EQ]
            if len(programs) == len(courses) == 1:
                hits = ground_course_pair(programs[0], courses[0], access)
                if not hits:
                    raise ValueError("entity_unresolved")
                joint = {(hit.field, hit.source): hit for hit in hits}
        lookups = {}
        for field in dict.fromkeys(field for field, _, _ in verified if field in lookup_fields):
            spans = tuple(
                value for item, op, value in verified
                if item == field and (field, value) not in joint
                and not (operation == "retrieve" and op == Op.EQ
                         and (field, value) in retrieval_identifiers)
            )
            if spans:
                lookups.update({(hit.field, hit.source): hit for hit in ground_entities(
                    spans, dataset, access, field=field, scope=scope,
                    classification=classification if scope == "reference" else None)})
        for field, op, value in verified:
            if field in lookup_fields:
                hit = joint.get((field, value)) or lookups.get((field, value))
                if hit is None and not (
                    operation == "retrieve" and op == Op.EQ and (field, value) in retrieval_identifiers
                ):
                    raise ValueError("entity_unresolved")
                if hit is not None:
                    grounded.append(hit)
                    value = hit.canonical
            filters.append(FilterCondition(field, op, value))
        if len(filters) > 1:
            logic = FilterLogic(proposal.get("logic", "and"))
            filters = [FilterGroup(logic, tuple(filters))]
        stage = "period"
        periods = ()
        if bool(proposal.get("date_span")) != bool(proposal.get("date_field")):
            raise ValueError("date_unresolved")
        if proposal.get("date_span"):
            span = source_span(message, proposal["date_span"])
            if operation == "metric" and proposal.get("metric") == "demand_growth":
                parts = re.split(r"\s+(?:and|to|through|versus|vs\.?|و|تا)\s+", span, flags=re.I)
                parts[0] = re.sub(r"^(?:between|from|از|بین)\s+", "", parts[0], flags=re.I)
            else:
                parts = [span]
            parsed_periods = tuple(interpret_period(part, now) for part in parts)
            periods = tuple(period for period in parsed_periods if period is not None)
            if len(periods) != len(parsed_periods):
                raise ValueError("date_unresolved")
            if operation == "metric" and proposal.get("metric") == "demand_growth":
                if (len(periods) != 2 or any(
                    not period.start or not period.end_exclusive or period.start.day != 1
                    or period.end_exclusive.day != 1
                    or (period.end_exclusive - timedelta(days=1)).replace(day=1) != period.start
                    for period in periods
                )):
                    raise ValueError("missing_metric_period")
                first_end, second_start = periods[0].end_exclusive, periods[1].start
                if first_end is None or second_start is None or first_end > second_start:
                    raise ValueError("missing_metric_period")
            date_field = proposal["date_field"]
            if date_field in blocked:
                raise ValueError("protected_identity")
            windows = [tuple(FilterCondition(date_field, op, endpoint.isoformat())
                             for endpoint, op in ((period.start, Op.GTE), (period.end_exclusive, Op.LT))
                             if endpoint is not None) for period in periods]
            if len(windows) == 2:
                filters.append(FilterGroup(FilterLogic.OR, tuple(
                    FilterGroup(FilterLogic.AND, window) for window in windows)))
            else:
                filters.extend(windows[0])
        stage = "limit"
        limit = _verified_limit(proposal, message, goal_clause, explicit_query_matches,
                                operation, dataset, scope, keys, raw_filters)
        if operation == "retrieve":
            stage = "retrieval_contract"
            if scope != "operational" or proposal.get("date_span") or proposal.get("date_field"):
                raise ValueError("invalid_source_scope")
            if fields or keys or sort_field or proposal.get("metric") or proposal.get("relationship"):
                raise ValueError("incompatible_read_parameters")
            from tools.retrieval_contract import RetrievalRequest, prepare_retrieval
            # Retrieval is a content operation: retain topical text even when
            # an exact identifier filter is also present. The reader applies
            # both as independent constraints; dropping the lexical query
            # would return every evidence record for the identifier and could
            # misrepresent unrelated content as responsive.
            try:
                explicit_queries = [
                    next(value for value in match.groups() if value is not None).strip()
                    for match in explicit_query_matches
                ]
                retrieval_query = (source_span(goal_clause, proposal["query"])
                                   if proposal.get("query") else goal_clause)
                if explicit_queries:
                    literal, = explicit_queries
                    if not literal or (proposal.get("query") and retrieval_query != literal):
                        raise ValueError("Conflicting retrieval query.")
                    retrieval_query = literal
                # This reviewed bilingual term is used only for the registered
                # program-rule source after the original span was verified.
                if dataset == "national_curriculum_program_rules" and retrieval_query == "سمینار":
                    retrieval_query = "seminar"
            except ValueError:
                raise ValueError("unverified_retrieval_query") from None
            # A course identifier selects the registered course, not a lexical
            # search across prose. Keep the exact structured filter as evidence.
            if (dataset == "course_skill_evidence" and len(filters) == 1
                    and isinstance(filters[0], FilterCondition) and filters[0].field == "course_id"
                    and filters[0].operator == Op.EQ and isinstance(retrieval_query, str)
                    and retrieval_query.casefold() == str(filters[0].value).casefold()):
                retrieval_query = None
            typed = RetrievalRequest(dataset=dataset, query=retrieval_query, filters=tuple(filters),
                                     scope="operational", limit=limit)
            prepared = prepare_retrieval(typed)
            return replace(goal, dataset=dataset, classification=prepared.classification, scope=scope,
                           retrieval_request=typed, entities=tuple(grounded), status="ready")
        stage = "registry"
        metric = proposal.get("metric")
        from tools.metric_registry import METRIC_ALIASES
        aliases = {alias: key[0] for (alias, _), key in METRIC_ALIASES.items()}
        metric = aliases.get(metric, metric)
        if operation in {"count", "group"} and metric in {"row_count", "record_count"}:
            # Plain Phase 3 reads already count documents. A supporting model label
            # never authorizes switching to a pooled or mathematical metric.
            metric = None
        if operation == "relationship" and not proposal.get("relationship"):
            raise ValueError("missing_relationship")
        metrics = tuple(pair for pair, definition in METRIC_REGISTRY.items()
                        if pair[0] == metric and definition.scope == scope
                        and dataset in {name for name, _ in definition.required_fields})
        if metric and len(metrics) != 1:
            raise ValueError("metric_not_applicable")
        if operation == "compare":
            endpoint_values = {}
            for field, op, value in verified:
                if op == Op.EQ:
                    endpoint_values.setdefault(field, set()).add(value)
            endpoint_fields = {field for field, values in endpoint_values.items() if len(values) >= 2}
            if not endpoint_fields:
                raise ValueError("missing_comparison_endpoints")
            if metrics:
                metric_fields = {field for source, names in METRIC_REGISTRY[metrics[0]].required_fields
                                 if source == dataset for field in names}
                if not endpoint_fields.intersection(metric_fields):
                    raise ValueError("comparison_metric_incompatible")
        if operation == "metric" and metric in {"demand_count", "demand_share", "recorded_share",
                                               "demand_growth", "demand_score", "average_demand_score"}:
            if not any(field == "skills" and op == Op.EQ for field, op, _ in verified):
                raise ValueError("missing_metric_skill")
            if metric in {"demand_growth", "demand_score", "average_demand_score"} and not periods:
                raise ValueError("missing_metric_period")
        if operation == "metric" and not metrics:
            raise ValueError("missing_metric")
        stage = "sort"
        sort = (SortSpec(sort_field, SortOrder(proposal.get("order", "desc"))),) if sort_field else ()
        output = proposal.get("format")
        if output not in {None, "table", "list", "summary"}:
            raise ValueError("unsupported_output_format")
        if proposal.get("continuation"):
            stage = "continuation"
            prior = previous_goal.read if previous_goal else None
            if (proposal["continuation"] != "refine" or previous_goal is None or prior is None or
                    (prior.scope, prior.operation, prior.dataset) != ("operational", "count", dataset) or
                    scope != prior.scope or operation != prior.operation or metric or relationship or
                    not filters or not all(isinstance(item, FilterCondition) for item in (*prior.filters, *filters))):
                raise ValueError("unresolved_continuation")
            updated = {item.field for item in filters if isinstance(item, FilterCondition)}
            filters = [item for item in prior.filters if isinstance(item, FilterCondition) and item.field not in updated] + filters
            prior_period_fields = {item.field for item in prior.filters if item.operator in {Op.GTE, Op.LT}}
            if not periods and not updated.intersection(prior_period_fields):
                periods = previous_goal.periods
            grounded = [item for item in previous_goal.entities if item.field not in updated] + grounded
        stage = "phase3_read"
        if operation == "group" and fields and set(fields) <= set(keys) and "output_fields" not in proposal:
            fields = ()
        if operation in {"metric", "relationship"} and "output_fields" not in proposal:
            if metrics:
                inputs = {field for metric_key in metrics for source, names in METRIC_REGISTRY[metric_key].required_fields
                          if source == dataset for field in names}
                fields = tuple(field for field in fields if field not in inputs)
            if relationship:
                endpoint_fields = {field for endpoint in (definition.left, definition.right)
                                   if endpoint.dataset == dataset for field in endpoint.fields}
                fields = tuple(field for field in fields if field not in endpoint_fields)
        read_operation = "group" if operation == "rank" else operation
        if operation == "rank" and sort:
            # The ranking order applies to document count. A secondary field
            # sort has no existing typed execution contract.
            raise ValueError("unsupported_sort_field")
        if operation in {"metric", "relationship", "compare"}:
            # Validate the anchor's filters and projection without pretending to execute
            # the indicator calculation or the relationship join.
            read_operation = "group" if keys else "select" if fields else "count"
        read = ReadRequest(dataset, read_operation, scope=scope, classification=classification if scope == "reference" else None,
                           fields=fields, filters=tuple(filters), sort=sort, keys=keys, limit=limit)
        validate_read_request(read)
        ranking = None
        if intent == "rank" and not (operation == "metric" and metric == "peak_year"):
            if operation not in {"group", "rank"} or proposal.get("rank_by") != "document_count" or "limit" not in proposal:
                raise ValueError("missing_ranking_parameters")
            ranking = Ranking("document_count", SortOrder(proposal.get("order", "desc")).value, limit)
        if operation == "select" and not fields:
            raise ValueError("missing_projection")
        metric_inputs = tuple(dict.fromkeys(entry for metric_key in metrics
                                             for entry in METRIC_REGISTRY[metric_key].required_fields))
        relationship_keys = tuple((endpoint.dataset, endpoint.fields)
                                  for endpoint in (definition.left, definition.right)) if relationship else ()
        deferred = operation in {"metric", "relationship", "compare"} or bool(metrics or relationship or (ranking and operation != "rank"))
        return replace(goal, read=read, entities=tuple(grounded), metrics=metrics, relationship=relationship,
                       periods=periods, output_format=output, status="deferred" if deferred else "ready",
                       metric_inputs=metric_inputs, relationship_keys=relationship_keys, ranking=ranking)
    except (ValueError, KeyError, TypeError, OverflowError) as exc:
        # Keep user-supplied values and backend details out of diagnostics.
        code = str(exc)
        safe_codes = {"incomplete_reference_scope", "entity_unresolved", "date_unresolved",
                      "unverified_filter_polarity", "unverified_limit", "metric_not_applicable",
                      "relationship_not_applicable", "missing_projection", "missing_metric", "missing_relationship",
                      "missing_metric_skill", "missing_metric_period", "unsupported_filter_operator",
                      "unsupported_output_format", "invalid_filters", "missing_ranking_parameters", "missing_goal_span", "unresolved_continuation",
                      "incompatible_intent_operation", "misplaced_temporal_filter", "unsupported_sort_field",
                      "missing_comparison_endpoints", "comparison_metric_incompatible",
                      "unverified_retrieval_query"}
        if stage == "phase3_read" and isinstance(exc, ValueError):
            for prefix, diagnostic in (
                ("Parameters are incompatible", "incompatible_read_parameters"),
                ("Select requires", "missing_projection"),
                ("Grouping keys", "invalid_group_keys"),
                ("Field does not support sorting", "unsupported_sort_field"),
            ):
                if code.startswith(prefix):
                    return replace(goal, issue=diagnostic)
        return replace(goal, issue=code if code in safe_codes else f"invalid_{stage}")


@dataclass(frozen=True)
class GoalSlots:
    intent: str
    entity_spans: tuple[str, ...]
    constraint_spans: tuple[str, ...]
    status: str = "needs_clarification"
    dataset: str | None = None
    classification: str | None = None
    filters: tuple[FilterCondition | FilterGroup, ...] = ()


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
    filters: tuple[FilterCondition | FilterGroup, ...] = ()
    resolved_goals: tuple[ValidatedGoal, ...] = ()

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
    def from_turn(cls, turn, now, *, resolved_goals=()):
        model = turn.model_call
        resolved_goals = tuple(resolved_goals)
        periods, unresolved = [], []
        if resolved_goals:
            periods = list(dict.fromkeys(period for goal in resolved_goals for period in goal.periods))
            if any(goal.issue == "date_unresolved" for goal in resolved_goals) and model:
                unresolved = list(model.periods)
        else:
            for span in model.periods if model else ():
                try:
                    period = interpret_period(span, now)
                except (ValueError, OverflowError):
                    period = None
                if period:
                    periods.append(period)
                else:
                    unresolved.append(span)
        analytical = model and any(goal in {"analysis", "count", "rank", "compare"} for goal in model.intents)
        if resolved_goals:
            metrics = tuple(dict.fromkeys(pair for goal in resolved_goals for pair in goal.metrics))
            relationships = tuple(dict.fromkeys(goal.relationship for goal in resolved_goals if goal.relationship))
        else:
            metrics = tuple(pair for pair, contract in METRIC_REGISTRY.items()
                            if analytical and pair[0] in model.metrics and contract.scope == "operational")
            from tools.semantic_relationships import list_relationships
            relationships = tuple(name for name in list_relationships()
                                  if analytical and name in model.relationships)
        dataset = turn.handoff.dataset if turn.handoff else None
        scope = turn.handoff.scope if turn.handoff else "operational"
        classification = None
        filters = ()
        grounded_entities = ()
        if turn.handoff:
            if turn.handoff.scope == "operational":
                from tools.dataset_registry import get_operational_contract
                classification = get_operational_contract(turn.handoff.dataset)["classification"]
            else:
                classification = turn.handoff.classification
            filters = turn.handoff.filters
        if len(resolved_goals) == 1:
            goal = resolved_goals[0]
            dataset, scope, classification = goal.dataset, goal.scope, goal.classification
            filters = goal.read.filters if goal.read else ()
            grounded_entities = goal.entities
        elif len(resolved_goals) > 1:
            dataset = classification = None
            scope = "operational"
        return cls("1.0", turn.conversation_id, turn.request_id, turn.message.language,
                   model.intents if model else (turn.intent,), turn.status, scope,
                   dataset, model.entities if model else (),
                   model.constraints if model else (), metrics, relationships,
                   tuple(periods), tuple(unresolved), grounded_entities=grounded_entities,
                   classification=classification, filters=filters, resolved_goals=resolved_goals)
