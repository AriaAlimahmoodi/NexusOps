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



DATASET_LANGUAGE_ALIASES = {
    "national_curriculum_program_rules": (
        "national program rules",
        "national program",
        "\u0628\u0631\u0646\u0627\u0645\u0647 \u0645\u0644\u06cc",
        "\u0636\u0648\u0627\u0628\u0637 \u0628\u0631\u0646\u0627\u0645\u0647 \u0645\u0644\u06cc",
    ),
    "national_curriculum_catalog": (
        "national course catalog",
        "national curriculum catalog",
        "\u0641\u0647\u0631\u0633\u062a \u0645\u0644\u06cc",
        "\u0641\u0647\u0631\u0633\u062a \u0645\u0644\u06cc \u062f\u0631\u0648\u0633",
    ),
    "job_postings": (
        "career-website job postings",
        "career website job postings",
        '\u0622\u06af\u0647\u06cc \u0633\u0627\u06cc\u062a \u06a9\u0627\u0631\u06cc\u0627\u0628\u06cc',
        '\u0622\u06af\u0647\u06cc\u200c\u0647\u0627\u06cc \u0633\u0627\u06cc\u062a \u06a9\u0627\u0631\u06cc\u0627\u0628\u06cc',
        '\u0622\u06af\u0647\u06cc \u0648\u0628\u200c\u0633\u0627\u06cc\u062a \u06a9\u0627\u0631\u06cc\u0627\u0628\u06cc',
        "\u0622\u06af\u0647\u06cc\u200c\u0647\u0627\u06cc \u0648\u0628\u200c\u0633\u0627\u06cc\u062a \u06a9\u0627\u0631\u06cc\u0627\u0628\u06cc",
    ),
}


def resolved_schema_mentions(entities, proposal, goal):
    """Only accept source and field labels covered by a validated goal."""
    from tools.conversation_gateway import source_span

    if not goal.planner_ready:
        return set()

    source = proposal.get("source")
    if not isinstance(source, str):
        return set()

    def normalized(value):
        return re.sub(
            r"[\s_\-\u200c]+", " ", value.strip().casefold()
        )

    allowed = {
        normalized(alias)
        for alias in DATASET_LANGUAGE_ALIASES.get(goal.dataset, ())
    }

    allowed.add(normalized(goal.dataset))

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


def explicit_reference(text, proposed_dataset=None):
    """Recognize explicit reference requests; authorization remains in the Phase 2 scope resolver."""
    from tools.dataset_registry import DATASET_PROFILES, resolve_scope
    tokens = set(re.findall(r"[\w]+", text.casefold()))
    if not tokens & {"reference", "training", "مرجع", "آموزشی"}:
        return None
    ids = set(DATASET_PROFILES) & tokens
    named_ids = {
        dataset
        for dataset, aliases in DATASET_LANGUAGE_ALIASES.items()
        if dataset in DATASET_PROFILES
        and any(
            re.search(r"(?<!\w)" + re.escape(alias.casefold()) + r"(?!\w)",
                      text.casefold())
            for alias in aliases
        )
    }
    if ids and named_ids and not named_ids <= ids:
        return ("reference", None, None)
    ids = ids or named_ids
    if not ids and isinstance(proposed_dataset, str) and proposed_dataset in DATASET_PROFILES:
        ids = {proposed_dataset}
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
               EVIDENCE: ("skill_id", "program_id", "specialization", "study_level"),
               OUTCOMES: ("degree", "program_id", "job_field")}
    fields = allowed.get(dataset, ())
    if scope == "reference":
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


    @property
    def planner_ready(self) -> bool:
        return self.read is not None and self.issue is None and self.status in {"ready", "deferred"}

    @property
    def runtime_capability(self) -> str:
        if self.status == "deferred":
            return "deferred"
        if self.planner_ready:
            return "phase3_read"
        return "unavailable"


def resolve_goal(proposal, message, now, access, *, require_goal_span=False):
    from dataclasses import replace
    from tools.analytical_access import ReadRequest, validate_read_request
    from tools.analytics_engine.models import FilterCondition, FilterGroup, FilterLogic, FilterOperator as Op
    from tools.analytics_engine.models import SortSpec, SortOrder
    from tools.conversation_gateway import ANALYTICAL_INTENTS, source_span
    from tools.dataset_registry import get_operational_contract
    from tools.semantic_relationships import CATALOG, get_relationship

    intent = proposal.get("intent")
    operation = proposal.get("operation")
    if not isinstance(intent, str) or intent not in ANALYTICAL_INTENTS or not isinstance(operation, str):
        return ValidatedGoal("analysis", "", issue="invalid_goal")
    goal = ValidatedGoal(intent, operation)
    stage = "operation"
    try:
        if operation not in {"count", "select", "group", "metric", "relationship", "compare", "forecast", "rank"}:
            raise ValueError("unsupported_operation")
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
        reference = explicit_reference(message, dataset)
        source = proposal["source"]
        try:
            source_span(message, source)
        except ValueError:
            # Recover literal provenance for an operational proposal.
            # Reference requests retain their stricter explicit scope.
            if reference is not None or source != dataset:
                raise
            literal_goal = proposal.get("goal_span")
            if not literal_goal:
                raise
            source_span(message, literal_goal)
            get_operational_contract(dataset)
        if reference:
            if not reference[1]:
                raise ValueError("incomplete_reference_scope")
            dataset = reference[1]
        scope = "reference" if reference else "operational"
        contract = get_operational_contract(dataset) if not reference else None
        classification = reference[2] if reference else contract["classification"]

        from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

        maximum_year = (
            scope == "operational"
            and dataset == IRAN_CE_POSTINGS_ID
            and intent == "rank"
            and operation in {"rank", "group"}
            and tuple(proposal.get("keys", ())) == ("publication_years",)
            and proposal.get("limit", 1) == 1
            and re.search(
                r"largest|highest|maximum|greatest|most|\u0628\u06cc\u0634\u062a\u0631\u06cc\u0646|\u0628\u0627\u0644\u0627\u062a\u0631\u06cc\u0646",
                message,
                re.I,
            )
            and re.search(
                r"\byear\b|\u0633\u0627\u0644",
                message,
                re.I,
            )
            and re.search(
                r"number|count|postings|job ads|\u062a\u0639\u062f\u0627\u062f",
                message,
                re.I,
            )
            and not re.search(r"least|lowest|minimum", message, re.I)
        )

        if maximum_year:
            proposal = dict(proposal)
            proposal["operation"] = "metric"
            proposal["metric"] = "peak_year"
            proposal["keys"] = []
            for key in ("rank_by", "sort", "order", "limit", "limit_span"):
                proposal.pop(key, None)
            operation = "metric"
        elif operation == "rank":
            operation = "group"

        goal = replace(goal, operation=operation, dataset=dataset,
                       classification=classification, scope=scope)
        blocked = {"person_id", "degree_episode_id", "linked_prior_episode_id", "student_id",
                   "record_id", "status_record_id", "completion_record_id", "feedback_term_id"}
        stage = "projection"
        fields = tuple(proposal.get("output_fields", proposal.get("fields", ())))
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
        filters, grounded = [], []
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
            negated = bool(re.search(r"(?<!\w)(?:without|exclud(?:e|es|ed|ing)|except|not|no|بدون|بجز|غیر از|به جز)(?!\w)", evidence, re.I))
            if negated != (op == Op.NEQ):
                raise ValueError("unverified_filter_polarity")
            explicit_job_dimension = re.search(
                r"job[_ -]field|job category|occupation|"
                r"\u062d\u0648\u0632\u0647\s*\u0634\u063a\u0644\u06cc|"
                r"\u062f\u0633\u062a\u0647\s*\u0634\u063a\u0644\u06cc",
                message,
                re.I,
            )
            if (
                scope == "operational"
                and dataset == IRAN_CE_POSTINGS_ID
                and field == "job_field"
                and access is not None
                and not explicit_job_dimension
            ):
                from tools.computational_engine.skill_ids import canonical
                probe = ReadRequest(
                    dataset,
                    "counts",
                    facets=(
                        ("job", FilterCondition("job_field", Op.EQ, value.casefold())),
                        ("skill", FilterCondition("skills", Op.EQ, canonical(value))),
                    ),
                )
                validate_read_request(probe)
                result = access.execute(probe)
                if result.complete and result.status == "success":
                    counts = result.data.get("counts", {})
                    if counts.get("job") == 0 and counts.get("skill", 0) > 0:
                        field = "skills"

            verified.append((field, op, value))
        joint = {}
        if scope == "operational" and dataset == CATALOG and proposal.get("logic", "and") == "and":
            programs = [value for field, op, value in verified if field == "program_id" and op == Op.EQ]
            courses = [value for field, op, value in verified if field == "course_id" and op == Op.EQ]
            if len(programs) == len(courses) == 1:
                hits = ground_course_pair(programs[0], courses[0], access)
                if not hits:
                    raise ValueError("entity_unresolved")
                joint = {(hit.field, hit.source): hit for hit in hits}
        lookups = {}
        for field in dict.fromkeys(field for field, _, _ in verified if field in lookup_fields):
            spans = tuple(value for item, _, value in verified if item == field and (field, value) not in joint)
            if spans:
                lookups.update({(hit.field, hit.source): hit for hit in ground_entities(
                    spans, dataset, access, field=field, scope=scope,
                    classification=classification if scope == "reference" else None)})
        for field, op, value in verified:
            if field in lookup_fields:
                hit = joint.get((field, value)) or lookups.get((field, value))
                if hit is None:
                    raise ValueError("entity_unresolved")
                grounded.append(hit)
                value = hit.canonical
            filters.append(FilterCondition(field, op, value))
        if len(filters) > 1:
            logic = FilterLogic(proposal.get("logic", "and"))
            filters = [FilterGroup(logic, tuple(filters))]
        stage = "period"
        periods = ()
        if proposal.get("date_span"):
            period = interpret_period(source_span(message, proposal["date_span"]), now)
            if period is None:
                raise ValueError("date_unresolved")
            periods = (period,)
            date_field = proposal["date_field"]
            if date_field in blocked:
                raise ValueError("protected_identity")
            for endpoint, op in ((period.start, Op.GTE), (period.end_exclusive, Op.LT)):
                if endpoint is not None:
                    filters.append(FilterCondition(date_field, op, endpoint.isoformat()))
        stage = "limit"
        limit = proposal.get("limit", 25)
        if "limit" in proposal:
            literal = source_span(message, proposal.get("limit_span", ""))
            if type(limit) is not int or int(literal) != limit:
                raise ValueError("unverified_limit")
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
        if operation == "metric" and metric in {"demand_count", "demand_share", "recorded_share",
                                               "demand_growth", "demand_score", "average_demand_score"}:
            if not any(field == "skills" and op == Op.EQ for field, op, _ in verified):
                raise ValueError("missing_metric_skill")
            if metric in {"demand_growth", "demand_score", "average_demand_score"} and not periods:
                raise ValueError("missing_metric_period")
        if operation == "metric" and not metrics:
            raise ValueError("missing_metric")
        relationship = proposal.get("relationship")
        if relationship:
            definition = get_relationship(relationship)
            if scope != "operational" or dataset not in {definition.left.dataset, definition.right.dataset}:
                raise ValueError("relationship_not_applicable")
        elif operation == "relationship":
            raise ValueError("missing_relationship")
        stage = "sort"
        sort = (SortSpec(sort_field, SortOrder(proposal.get("order", "desc"))),) if sort_field else ()
        output = proposal.get("format")
        if output not in {None, "table", "list", "summary"}:
            raise ValueError("unsupported_output_format")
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
        read_operation = operation
        if operation in {"metric", "relationship", "compare"}:
            # Validate the anchor's filters and projection without pretending to execute
            # the indicator calculation or the relationship join.
            read_operation = "group" if keys else "select" if fields else "count"
        read = ReadRequest(dataset, read_operation, scope=scope, classification=classification if reference else None,
                           fields=fields, filters=tuple(filters), sort=sort, keys=keys, limit=limit)
        validate_read_request(read)
        ranking = None
        if intent == "rank" and not (operation == "metric" and metric == "peak_year"):
            if operation != "group" or proposal.get("rank_by") != "document_count" or "limit" not in proposal:
                raise ValueError("missing_ranking_parameters")
            ranking = Ranking("document_count", SortOrder(proposal.get("order", "desc")).value, limit)
        if operation == "select" and not fields:
            raise ValueError("missing_projection")
        metric_inputs = tuple(dict.fromkeys(entry for metric_key in metrics
                                             for entry in METRIC_REGISTRY[metric_key].required_fields))
        relationship_keys = tuple((endpoint.dataset, endpoint.fields)
                                  for endpoint in (definition.left, definition.right)) if relationship else ()
        deferred = operation in {"metric", "relationship", "compare"} or bool(metrics or relationship or ranking)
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
                      "unsupported_output_format", "invalid_filters", "missing_ranking_parameters", "missing_goal_span"}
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
