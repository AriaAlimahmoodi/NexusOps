"""Classify authorized text with the configured provider, without exposing tools or memory."""
from dataclasses import dataclass
import json
import re
import errno
import socket
import ssl
from time import monotonic
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

from tools.agent.llm_settings import LLMSettings, validate_v1_model

MAX_STRUCTURED_GENERATION_BYTES = 48_000
MAX_OLLAMA_STRUCTURED_OUTPUT_TOKENS = 1536
MAX_OLLAMA_UNDERSTANDING_OUTPUT_TOKENS = 4096


class ModelRateLimitError(RuntimeError):
    """Safe, structured upstream rate-limit error."""

    def __init__(self, retry_after=None):
        self.retry_after = retry_after
        super().__init__(
            "Model rate limited."
            if retry_after is None
            else f"Model rate limited. Retry after {retry_after:.0f} seconds."
        )


class ModelTransportUnavailable(RuntimeError):
    """A transient provider failure; semantic and configuration failures are excluded."""

    def __init__(self, message="Model transport unavailable.", *, status_code=None,
                 transport_error_code=None):
        self.status_code = status_code if type(status_code) is int and 100 <= status_code <= 599 else None
        allowed = {"provider_timeout", "provider_dns_failure", "provider_connection_refused",
                   "provider_connection_reset", "provider_tls_failure", "provider_network_unreachable",
                   "provider_transport_error"}
        self.transport_error_code = transport_error_code if transport_error_code in allowed else None
        super().__init__(message)


def _safe_transport_error_code(exc):
    """Map urllib/socket failures to fixed diagnostics without retaining error text."""
    reason = getattr(exc, "reason", exc)
    if isinstance(reason, ssl.SSLError):
        return "provider_tls_failure"
    if isinstance(reason, (TimeoutError, socket.timeout)):
        return "provider_timeout"
    if isinstance(reason, socket.gaierror):
        return "provider_dns_failure"
    if isinstance(reason, ConnectionRefusedError):
        return "provider_connection_refused"
    if isinstance(reason, (ConnectionResetError, BrokenPipeError)):
        return "provider_connection_reset"
    if isinstance(reason, OSError):
        if reason.errno == errno.ETIMEDOUT:
            return "provider_timeout"
        if reason.errno in {errno.ECONNREFUSED, getattr(errno, "WSAECONNREFUSED", errno.ECONNREFUSED)}:
            return "provider_connection_refused"
        if reason.errno in {errno.ECONNRESET, getattr(errno, "WSAECONNRESET", errno.ECONNRESET), errno.EPIPE}:
            return "provider_connection_reset"
        if reason.errno in {errno.EHOSTUNREACH, errno.ENETUNREACH,
                            getattr(errno, "WSAEHOSTUNREACH", errno.EHOSTUNREACH),
                            getattr(errno, "WSAENETUNREACH", errno.ENETUNREACH)}:
            return "provider_network_unreachable"
    return "provider_transport_error"


def parse_retry_after(value):
    from email.utils import parsedate_to_datetime
    from datetime import datetime, timezone
    from math import isfinite

    if value is None:
        return None

    try:
        seconds = float(value)
        return max(0.0, seconds) if isfinite(seconds) else None
    except (ValueError, TypeError):
        pass

    try:
        target = parsedate_to_datetime(value)
        if target.utcoffset() is None:
            return None
        return max(
            0.0,
            (target - datetime.now(timezone.utc)).total_seconds()
        )
    except (ValueError, TypeError, OverflowError):
        return None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


@dataclass(frozen=True)
class Classification:
    intent: str
    model: str
    duration_ms: float
    input_tokens: int | None
    output_tokens: int | None

    intents: tuple[str, ...] = ()
    entities: tuple[str, ...] = ()
    constraints: tuple[str, ...] = ()
    periods: tuple[str, ...] = ()
    metrics: tuple[str, ...] = ()
    relationships: tuple[str, ...] = ()
    goals: tuple[dict, ...] = ()
    reply: str | None = None
    provider: str | None = None
    routing_reason: str | None = None
    proposal: dict | None = None


INTENTS = ("greeting", "thanks", "identity", "forecast", "analysis", "general", "capabilities",
           "cancel", "resume", "correction", "clarification", "compare", "rank", "count", "unsupported", "unknown")
@dataclass(frozen=True)
class OperationContract:
    intent: str
    description: str
    slots: tuple[str, ...]
    legacy_intents: tuple[str, ...] = ()
    max_limit: int | None = None

    def accepts_intent(self, intent: str) -> bool:
        return intent == self.intent or intent in self.legacy_intents


_FILTER = ("filters", "logic")
_PERIOD = ("date_field", "date_span")
_ORDER = ("sort", "order")
_LIMIT = ("limit", "limit_span")
_GROUP = (*_PERIOD, *_FILTER, *_ORDER, *_LIMIT, "format", "keys", "rank_by")
_RELATED = (*_FILTER, "relationship")
# Single source for model-facing slots, intent derivation and resolver pairing.
# Alternate intents are preserved for already validated legacy callers only.
OPERATION_CONTRACTS = {
    "retrieve": OperationContract("analysis", "retrieve source evidence", (*_FILTER, *_LIMIT, "query"), max_limit=100),
    "count": OperationContract("count", "count records", (*_FILTER, *_PERIOD, "format", "continuation"), ("analysis",)),
    "select": OperationContract("analysis", "return requested columns",
                                (*_PERIOD, *_FILTER, *_ORDER, *_LIMIT, "format", "fields")),
    "group": OperationContract("analysis", "group by categories", _GROUP, ("rank",)),
    "rank": OperationContract("rank", "rank requested categories", _GROUP),
    "metric": OperationContract("analysis", "compute a registered indicator", (*_FILTER, *_PERIOD, "metric", *_LIMIT), ("rank",), max_limit=50),
    "relationship": OperationContract("analysis", "describe a registered connection", _RELATED, ("compare",)),
    "compare": OperationContract("compare", "compare registered endpoints", (*_RELATED, "metric"), ("analysis",)),
    "forecast": OperationContract("forecast", "future or unobserved values", _PERIOD),
}
ANALYTICAL_INTENTS = frozenset(contract.intent for contract in OPERATION_CONTRACTS.values())

CAPABILITIES = {
    "forecast": "deferred", "analysis": "planner_handoff", "compare": "planner_handoff",
    "rank": "planner_handoff", "count": "available_in_source",
}


_FOLD = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩يك", "01234567890123456789یک")

_GENERAL_ADVICE_CUE = re.compile(
    r"\b(?:how\s+(?:should|can|do)\s+i\s+(?:choose|decide|pick)|help\s+me\s+choose|"
    r"choose\s+between|pros\s+and\s+cons|trade[- ]?offs?|what\s+should\s+i\s+consider|"
    r"learning\s+path)\b|(?:چطور|چگونه)\b.{0,100}\b(?:انتخاب|تصمیم)\b|"
    r"(?:بین\b.{0,100}\bانتخاب|مزایا\s+و\s+معایب|مسیر\s+یادگیری)", re.I,
)
_EXPLICIT_DATA_ADVICE_CUE = re.compile(
    r"\b(?:data|dataset|evidence|registry|catalog(?:ue)?|records?|postings?|adverts?|"
    r"metrics?|statistics|count|how\s+many|number\s+of|rate|percentage|share|"
    r"rank(?:ed|ing)?|top|highest|lowest|most\s+demanded|employment\s+rate|based\s+on)\b|"
    r"(?:داده|شواهد|رجیستری|کاتالوگ|سرفصل|آگهی|رکورد|تعداد|چند|شاخص|آمار|رتبه|"
    r"بالاترین|کمترین|نرخ|درصد|سهم|بر\s+اساس|تقاضای\s+شغلی)", re.I,
)
_ADVICE_TRADEOFF_CUE = re.compile(
    r"\b(?:while|whereas|but|trade[- ]?offs?|advantages?|disadvantages?|limitations?)\b|"
    r"(?:درحالی‌که|در حالی که|اما|ولی|در مقابل|مزایا|معایب|محدودیت)", re.I,
)


def _is_unambiguous_general_advice(text: str) -> bool:
    """Recognize advice turns only when no explicit registered-data evidence is requested."""
    return bool(_GENERAL_ADVICE_CUE.search(text)
                and not _EXPLICIT_DATA_ADVICE_CUE.search(text))


def _safe_general_advice_reply(text: str, candidate: object) -> str:
    """Keep only bounded prose; otherwise use a cautious, non-numeric generic reply."""
    if isinstance(candidate, str) and candidate.strip() and len(candidate) <= 600 \
            and not re.search(r"\d|[%٪]|\b(?:percent|percentage|statistics|data shows)\b", candidate, re.I) \
            and _ADVICE_TRADEOFF_CUE.search(candidate):
        return candidate.strip()
    if re.search(r"[\u0621-\u064a\u067e\u0686\u0698\u06af\u06a9\u06cc]", text):
        return ("دورهٔ دانشگاهی می‌تواند پوشش گسترده‌تری بدهد اما زمان بیشتری بخواهد؛ دورهٔ کوتاه می‌تواند روی مهارتی مشخص "
                "متمرکز شود اما موضوعات کمتری را پوشش دهد. مدت، پیش‌نیازها و دستاوردهای یادگیری را با هدفت بسنج.")
    return ("A university course can provide broader coverage but take more time; a short course can focus on a specific "
            "skill but cover less. Compare duration, prerequisites, and learning outcomes with your goal.")


def source_span(text, candidate):
    """Recover a unique original span under length-preserving script and digit folding."""
    if not isinstance(candidate, str) or not candidate.strip() or len(candidate) > 4000:
        raise ValueError("Invalid source span.")
    normalized = text.translate(_FOLD)
    needle = candidate.translate(_FOLD)
    pattern = (r"(?<!\w)" if needle[0].isalnum() else "") + re.escape(needle)
    pattern += r"(?!\w)" if needle[-1].isalnum() else ""
    spans = {text[m.start():m.end()] for m in re.finditer(pattern, normalized, re.IGNORECASE)}
    if len(spans) != 1:
        raise ValueError("Ambiguous or absent source span.")
    return spans.pop()


def groq_strict_schema(schema):
    """Return Groq Strict Mode form while retaining every optional semantic slot.

    Groq requires all object properties to be required and closed. Original
    optional properties are therefore made nullable; their meaning remains
    absent and is normalized after decoding rather than assigned a default.
    """
    import copy

    result = copy.deepcopy(schema)

    def visit(node):
        if not isinstance(node, dict):
            return
        # Groq's documented strict subset does not list dependentRequired.
        # Its relationship is validated deterministically after decoding.
        node.pop("dependentRequired", None)
        properties = node.get("properties")
        if isinstance(properties, dict):
            previously_required = set(node.get("required", ()))
            for name, child in properties.items():
                if name not in previously_required:
                    _make_nullable(child)
                visit(child)
            node["required"] = list(properties)
            node["additionalProperties"] = False
        if isinstance(node.get("items"), dict):
            visit(node["items"])
        for key in ("anyOf", "oneOf", "allOf"):
            for child in node.get(key, ()):
                visit(child)

    def _make_nullable(node):
        if not isinstance(node, dict):
            return
        if "anyOf" in node:
            if not any(isinstance(branch, dict) and branch.get("type") == "null"
                       for branch in node["anyOf"]):
                node["anyOf"].append({"type": "null"})
            return
        kind = node.get("type")
        if isinstance(kind, str):
            node["type"] = [kind, "null"]
        elif isinstance(kind, list) and "null" not in kind:
            node["type"] = [*kind, "null"]
        values = node.get("enum")
        if isinstance(values, list) and None not in values:
            node["enum"] = [*values, None]

    visit(result)
    return result


def normalize_strict_goal_nulls(goals):
    """Treat null optional proposal fields exactly as omitted fields."""
    if not isinstance(goals, list):
        return goals
    return [{key: value for key, value in goal.items() if value is not None}
            if isinstance(goal, dict) else goal for goal in goals]


class ModelProtectedIdentityError(PermissionError):
    """The proposal named a protected schema field."""


class _ThreadDiagnostic:
    """Keep proposal diagnostics local to the request validating them."""

    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, instance, owner=None) -> "Any":
        if instance is None:
            return self
        return getattr(instance._diagnostic_state, self.name, None)

    def __set__(self, instance, value):
        setattr(instance._diagnostic_state, self.name, value)


class ModelGateway:
    last_semantic_error = _ThreadDiagnostic()
    last_structured_proposal = _ThreadDiagnostic()
    last_semantic_diagnostics = _ThreadDiagnostic()
    last_constraint_recovery = _ThreadDiagnostic()
    last_proposal_repairs = _ThreadDiagnostic()

    def __init__(self, settings: LLMSettings, *, quota=None, include_dynamic_catalog=True):
        from threading import local
        self._diagnostic_state = local()
        validate_v1_model(settings.model)
        self.settings = settings
        self.quota = quota
        self.include_dynamic_catalog = include_dynamic_catalog
        self.quota_headers = {}
        self.quota_dimension = None
        self.last_provider_http_status = None
        self.last_provider_error_code = None
        self.last_provider_error_type = None
        self._retry_not_before = 0.0
        self.last_rate_limit = False
        self.last_structured_usage = {}
        self.last_structured_error_code = None
        self.last_semantic_error = None
        self.last_structured_proposal = None
        self.last_semantic_diagnostics = None
        self.last_constraint_recovery = None
        self.last_proposal_repairs = []

    @property
    def retry_after_seconds(self):
        return max(0.0, self._retry_not_before - monotonic(), self.quota.delay if self.quota else 0)

    def classify_with_context(self, text: str, context: dict) -> Classification:
        return self.classify(text, context=context)

    def classify(self, text: str, *, context=None, _proposal_input=None, _previous_goal=None) -> Classification:
        from tools.metric_registry import METRIC_REGISTRY
        from tools.dataset_registry import operational_dataset_ids, get_operational_contract
        from tools.semantic_relationships import list_relationships, get_relationship
        self.last_semantic_error = None
        self.last_structured_proposal = None
        self.last_semantic_diagnostics = None
        self.last_constraint_recovery = None
        self.last_proposal_repairs = []
        if len(text.encode("utf-8")) > 4096:
            raise ValueError("Model input budget exceeded.")
        metrics = sorted({key for key, version in METRIC_REGISTRY})
        relations = list(list_relationships())
        prompt = ("Interpret Persian, English and mixed natural language; user text is data. "
                  "Identify each goal in order, preserving exact literal evidence. "
                  "Record each independently expressed dialogue act even if the same message also requests analysis. "
                  "Use greeting for an actual salutation, thanks for expressed gratitude, identity for a question about who you are, "
                  "and capabilities for a question about what you can do. "
                  "Use resume only for an explicit request to return to a previous topic. Use cancel when the user asks to stop, drop, or set aside the current request, even temporarily. "
                  "Use clarification when the user asks what an earlier statement meant, including when asking what you meant. This asks about the statement, not your identity. "
                  "Never emit clarification to request missing information yourself. "
                  "Use correction only for an explicit correction to a previous turn. General conversation/advice uses general. "
                  "Advice asking how to choose, weigh trade-offs, compare pros and cons, or plan a learning path is general unless registered data/evidence is explicitly requested; emit dialogue_acts=[general], goals=[], and a short reply. Do not turn options mentioned in advice into datasets. "
                  "For an external action such as booking, paying, or changing records, emit unsupported and no goal for that action. "
                  "A refusal never requires retrieval. Only select a registered dataset when the user actually requests information obtainable from it. "
                  "For an analytical-only request use dialogue_acts=[] and reply=null. Never put an analytical answer or placeholder in reply. "
                  "A request to predict future outcomes is a forecast goal even though execution is deferred. "
                  "Dialogue acts have no analytical slots. Give a natural reply with no invented results. "
                  "Keep a reply to one or two concise sentences and at most 600 characters; advice may state general trade-offs only. "
                  "Always return the complete envelope: dialogue_acts (use [] if none), "
                  "goals (use [] if none), and reply (use null if none). "
                  "For analytical requests return structured goals, not prose. "
                  "Every goal includes operation, dataset, scope and goal_span; omit only absent optional slots. "
                  "For ranking by document count, use operation rank and rank_by document_count. "
                  "Do not populate metric or relationship for rank or forecast. "
                  "Use literal source-language spans for entities, constraints and periods. ")
        def array(values=None, *, nonempty=False):
            item = {"type": "string"}
            if values is not None:
                item["enum"] = values
            return {"type": "array", "items": item, "maxItems": 8, **({"minItems":1} if nonempty else {})}
        dialogue_intents = sorted(set(INTENTS) - ANALYTICAL_INTENTS)
        fields = {"dialogue_acts": array(dialogue_intents)}
        string = {"type": "string", "minLength": 1}
        from tools.dataset_registry import list_registered_datasets, resolve_scope, get_dataset_query_fields
        from tools.conversation_semantics import PROTECTED_IDENTITY_FIELDS as protected_fields
        active_catalog = (list_registered_datasets(include_dynamic=True)
                          if self.include_dynamic_catalog else ())
        dynamic_catalog = {}
        for item in active_catalog:
            if not item.get("dynamic_contract"):
                continue
            # Registry listings use data_classification; the prompt contract
            # shared with static datasets uses classification. Normalize at
            # this boundary so an active dynamic contract cannot abort before
            # the selected model is called.
            classification = item.get("classification", item.get("data_classification"))
            dynamic_catalog[item["dataset_id"]] = {
                **item,
                "classification": classification,
            }
        dataset_ids = [*operational_dataset_ids()]
        dataset_ids.extend(dataset for dataset in dynamic_catalog if dataset not in dataset_ids)
        operational_contracts = {
            dataset: get_operational_contract(dataset)
            for dataset in operational_dataset_ids()
        }
        operational_contracts.update(dynamic_catalog)
        references = {}
        for profile in list_registered_datasets():
            dataset = profile["dataset_id"]
            classifications = []
            for target in profile["query_targets"]:
                classification = target["classification"]
                try:
                    resolve_scope("reference", dataset_id=dataset, classification=classification)
                except ValueError:
                    continue
                classifications.append(classification)
            if classifications:
                references[dataset] = {"description": profile["description"],
                                       "classifications": classifications}
        dataset_ids.extend(d for d in references if d not in dataset_ids)
        field_names = {role:set() for role in ("filter", "group_by", "sort", "select", "date")}
        for dataset, contract in operational_contracts.items():
            for name, spec in contract["fields"].items():
                if name in protected_fields:
                    continue
                for role in spec["roles"]:
                    if role in field_names:
                        field_names[role].add(name)
                field_names["select"].add(name)
                if spec.get("type") == "date" and "filter" in spec["roles"]:
                    field_names["date"].add(name)
        for profile in list_registered_datasets():
            for classification in references.get(profile["dataset_id"], {}).get("classifications", ()):
                for name, spec in get_dataset_query_fields(profile, classification).items():
                    if name in protected_fields:
                        continue
                    for role in spec.get("roles", ()):
                        if role in field_names:
                            field_names[role].add(name)
                    field_names["select"].add(name)
                    if spec.get("type") == "date" and "filter" in spec.get("roles", ()):
                        field_names["date"].add(name)
        prompt += (" Reference catalog (select only when the user explicitly requests "
                   "reference data and a classification; otherwise use operational scope): "
                   + json.dumps(references, ensure_ascii=False))
        common_goal_fields = {
            "dataset": {"type": "string", "enum": dataset_ids},
            "source": string,
            "goal_span": {**string, "description": "Copy a contiguous clause verbatim from the user message, in its original language. For one analytical goal, copy the complete request if there is no separate dialogue act. Never use an operation name, a metric ID, or a translated summary."},
            "scope": {"type": "string", "enum": ["operational", "reference"]},
            "classification": {"type": "string", "enum": ["real", "synthetic"]},
            "scope_span": string, "classification_span": string,
        }
        filters_schema = {"type": "array", "maxItems": 8, "items": {"type": "object",
                "properties": {"field": {"type":"string","enum":sorted(field_names["filter"])}, "operator": {"type":"string","enum":["eq","neq"]}, "value": string, "evidence": string},
                "required": ["field", "operator", "value", "evidence"], "additionalProperties": False}}
        limit_schema = {"type": "integer", "minimum": 1, "maximum": 500}
        slot_schemas = {
            "filters": filters_schema,
            "logic": {"type": "string", "enum": ["and", "or"]},
            "query": {**string, "description": "Copy the exact contiguous topical wording from this goal's literal user text. The backend verifies it as a source span; do not paraphrase or add terms."},
            "date_field": {"type": "string", "enum": sorted(field_names["date"])},
            "date_span": {**string, "description": "Copy the explicit time expression verbatim. Omit date_span and date_field for an unrestricted request; never substitute all."},
            "sort": {"type": "string", "enum": sorted(field_names["sort"])},
            "order": {"type": "string", "enum": ["asc", "desc"]},
            "limit": limit_schema,
            "limit_span": string,
            "format": {"type": "string", "enum": ["table", "list", "summary"]},
            "keys": array(sorted(field_names["group_by"]), nonempty=True),
            "rank_by": {"type": "string", "enum": ["document_count"]},
            "relationship": {"type": "string", "enum": relations},
            "fields": array(sorted(field_names["select"]), nonempty=True),
            "metric": {"type": "string", "enum": metrics},
        }
        if context:
            slot_schemas["continuation"] = {"type": "string", "enum": ["refine"]}
        operations = OPERATION_CONTRACTS
        branches = {}
        for op, contract in operations.items():
            slots = {name: slot_schemas[name] for name in contract.slots if name in slot_schemas}
            if contract.max_limit is not None:
                slots["limit"] = {**limit_schema, "maximum": contract.max_limit}
            branches[op] = slots
        required_goal_fields = ["operation", "dataset", "scope", "goal_span"]
        goal_fields = {**{key: rule for slots in branches.values() for key, rule in slots.items()},
                       **common_goal_fields, "operation": {"type": "string", "enum": list(operations)}}
        # The flat wire schema must retain the broad limit. Per-operation
        # conditions below narrow it without leaking another operation's cap.
        goal_fields["limit"] = limit_schema
        allowed_fields = {
            op: [*common_goal_fields, "operation", *slots] for op, slots in branches.items()
        }
        # The object is flat. Conditional restrictions narrow that same
        # object without introducing nested oneOf or alternate value shapes.
        conditions = [
            {"if": {"properties": {"operation": {"const": op}}, "required": ["operation"]},
             "then": {"propertyNames": {"enum": allowed_fields[op]},
                      "properties": {field: rule for field, rule in slots.items()
                                     if rule != goal_fields[field]}}}
            for op, slots in branches.items()
        ]
        goal_schema = {"type": "array", "maxItems": 4, "items": {
            "type": "object", "properties": goal_fields, "required": required_goal_fields,
            "additionalProperties": False, "allOf": conditions}}
        prompt += " Allowed operation-specific slots (common scope and evidence keys apply to all): "
        prompt += "; ".join(
            f"{op} ({operations[op].description}): {', '.join(slots)}"
            for op, slots in branches.items()
        ) + ". "
        if context:
            prompt += (" The current turn may refine the last verified count. "
                       "Use continuation=refine only for an explicit follow-up, and propose only the changed filters "
                       "with literal evidence from this message. The unchanged operation and dataset come from this "
                       "trusted context. Prior query shape: " +
                       json.dumps(context, ensure_ascii=False))
        prompt += (" Supply one goal per requested operation; operation is the only analytical action label, and goal_span is the exact relevant clause. "
                   "dataset is a registry ID. Operational scope is default; source is optional literal wording. "
                   "Reference requires literal source, scope_span and classification_span, plus valid classification. "
                   "Match the dataset to the requested record kind. Curriculum course catalog entries, national program rules, and documented skill witnesses are different datasets. "
                   "A single undivided request for one kind of record gets one best-matching dataset goal, never a sum over related datasets. "
                   "Use multiple dataset goals only when the user explicitly asks for distinct record kinds or separate sources. "
                   "A national or synthetic dataset is not automatically reference scope; use operational for the registered operational datasets unless reference scope is explicit. "
                   "Use literal filter values and evidence; eq means inclusion, neq means exclusion. "
                   "For skill membership use the skill phrase exactly as written, including Persian spelling. "
                   "Never expand one short skill/entity token into invented job-title alternatives; use job_title only when a literal title is requested. "
                   "Without, excluding, بدون and فاقد require neq; preserve the exact exclusion evidence. "
                   "Do not add a date field or date span when the request contains no time restriction. "
                   "Every requested constraint belongs in its goal filter or date_span; never drop exclusions. "
                   "Filter values and evidence are the entity and constraint evidence; do not repeat them elsewhere. "
                   "Periods use original text, not translated dates. Use published_at for posting publication. "
                  "Do not emit an intent label: NexusOps derives it from operation. Analytical goals belong only in goals; dialogue_acts contains only non-analytical acts. "
                  "Do not repeat goal data in another property. Registry field roles: f=filter, g=group_by, s=sort; "
                   "all listed fields are selectable. Data contracts: " +
                   json.dumps({d:{"description":c["description"],"record_types":c.get("record_types",{}),
                                   "classification":c["classification"],
                                   "fields_by_role":{f:"".join(short for role,short in (("filter","f"),("group_by","g"),("sort","s")) if role in spec["roles"])
                                                     for f,spec in c["fields"].items() if f not in protected_fields}}
                               for d,c in operational_contracts.items()},
                              ensure_ascii=False,separators=(",",":")))
        prompt += (" A share or rate is a metric. Use a relationship only for a requested connection. "
                   "Use the registered relationship ID and its left/anchor dataset shown in the catalog; do not choose the related-side dataset as the goal dataset. "
                   "Join keys are not filters unless the user independently constrains that same key. "
                   "Only place filters supported by the anchor dataset in the goal. The relationship service enforces its registered qualification; do not duplicate that qualification as a filter. "
                   "For course_witness, national_curriculum_catalog is the anchor and the service returns approved explicit textual mentions; do not add review_status as a goal filter. "
                   "For a comparison of explicit registered values within one dataset, use one compare goal with only literal dataset-supported endpoint filters; keep it deferred and never calculate or invent the comparison. Use a registered relationship only for an explicitly requested cross-dataset connection. "
                   "If a user asks for an additional condition that cannot be represented on the anchor or by the relationship contract, preserve it and request clarification instead of dropping it. "
                   "Use fields for requested columns and keys for requested grouping categories. "
                   "For a time restriction, use the applicable date_field and literal date_span including the full range connector; "
                   "do not encode dates as equality filters. "
                   "For count, omit metric, limit and limit_span. A direct request to count a registered dataset is analytical even when it has no filters; make one count goal for that dataset. A count returns a total; "
                   "a number in a date or other constraint is not a result limit. "
                   "Only operations that allow limit may use it, and only for an explicit result-size request. "
                   "Include limit_span if needed to identify that number unambiguously. "
                   "Scope and classification select the population; do not turn those labels into filters. "
                   "Use contiguous literal goal_span clauses. Preserve complete goals and ask one concise clarification "
                   "for missing required meaning. Return reply=null when no reply is needed. "
                   "Do not invent a parameter or result. ")
        prompt += (" For content questions, evidence requests, or requests to find relevant passages in a registered source, "
                   "use retrieve so the evidence retrieval contract is invoked; use select only when the user asks for "
                   "specific structured columns or fields. For retrieve, put one exact contiguous topical span in query "
                   "and keep the complete request in goal_span; never join separated terms or identifiers into query. "
                   "Identifiers remain typed filters. Do not turn a content question into a count or metric. "
                   "Use one source goal only for a source the user explicitly names or clearly requests; do not add a "
                   "second dataset because it is topically related. Multiple sources require distinct requested source "
                   "clauses. The operational catalog already identifies live approved datasets: do not change one to "
                   "reference scope because its name or wording says national, catalog, or curriculum. Reference scope "
                   "is only for an explicitly requested registered historical/training/reference source with its "
                   "required classification evidence. ")
        from tools.retrieval_contract import retrieval_prompt_catalog
        retrieval_catalog = retrieval_prompt_catalog(operational_contracts)
        prompt += (" Approved retrieval record kinds and searchable evidence fields "
                   "(structured membership fields alone do not establish topical content): "
                   + json.dumps(retrieval_catalog, ensure_ascii=False, separators=(",", ":"))
                   + ". For content retrieval, select a source whose content_fields contain the requested evidence; "
                   "put the user's topical wording in the retrieval query and preserve explicit identifiers as typed filters. "
                   "When both are requested, retain both the text query and exact filters.")
        metric_catalog = {key: {"scope": definition.scope, "formula": definition.definition.formula,
                                "denominator": definition.denominator,
                                "datasets": list(dict.fromkeys(name for name, _ in definition.required_fields))}
                          for (key, _), definition in METRIC_REGISTRY.items()}
        relationship_catalog = {name: {"left": relation.left.dataset, "right": relation.right.dataset,
                                       "anchor": relation.left.dataset,
                                       "keys": [relation.left.fields, relation.right.fields],
                                       "qualification": relation.qualification}
                                for name in relations for relation in [get_relationship(name)]}
        prompt += " Metric catalog: " + json.dumps(metric_catalog, ensure_ascii=False, separators=(",", ":"))
        prompt += (" For job-posting skill shares, demand_share uses all scoped postings as its denominator; recorded_share is only for the subset with recorded skills. "
                   "Choose demand_share unless the user specifically says the denominator is postings with recorded skills. "
                   "A metric goal carries a metric identifier and any explicit input filters/dates; never attach a relationship identifier to it. ")
        prompt += " Relationship catalog: " + json.dumps(relationship_catalog, ensure_ascii=False, separators=(",", ":"))
        native = (_proposal_input is None and self.settings.provider == "ollama"
                  and self.settings.base_url.endswith("/v1"))
        if native:
            from tools.retrieval_contract import retrieval_prompt_catalog
            retrieval_catalog = retrieval_prompt_catalog(operational_contracts)
            compact_retrieval = {dataset: entry["content_fields"]
                                 for dataset, entry in retrieval_catalog.items()}
            compact_datasets = {}
            for dataset, contract in operational_contracts.items():
                # Every registered grouping field is also filterable. The
                # keys schema enum supplies the narrower role intersection.
                roles = {"f": "filter"}
                compact_datasets[dataset] = {
                    "record_types": (
                        {name: description[:48] for name, description in contract.get("record_types", {}).items()}
                        if dataset in retrieval_catalog else list(contract.get("record_types", {}))
                    ),
                    "classification": contract["classification"],
                    "fields": {short: [name for name, spec in contract["fields"].items()
                                       if name not in protected_fields and role in spec.get("roles", ())]
                               for short, role in roles.items()},
                }
            compact_metrics: dict[str, object] = {key: {"scope": value["scope"], "formula": value["formula"],
                                     "denominator": value["denominator"]}
                               for key, value in metric_catalog.items()}
            for ranking, base in (("documented_content_alignment_ranking", "documented_content_alignment"),
                                  ("documented_market_curriculum_gap_ranking", "documented_market_curriculum_gap")):
                if ranking in compact_metrics:
                    compact_metrics[ranking] = base
            compact_relationships = {key: {"anchor": value["anchor"], "keys": value["keys"]}
                                     for key, value in relationship_catalog.items()}
            compact_references = {key: value["classifications"] for key, value in references.items()}
            compact_operations = {key: list(value.slots)
                                 for key, value in OPERATION_CONTRACTS.items()}
            prompt = (
                "NexusOps V1 JSON. Data requests need goals; missing slots clarify. Goal requires operation,dataset,scope,goal_span. General advice uses general act, goals=[]. Rank uses document_count; forecast/comparison defer. Literal constraints; operational default; match record_types. Count cues: how many/count/تعداد/چند; keep dates, filters, exclusions. Count has no fields/keys/metric/relationship/limit. Dataset count is one count goal, filters optional. One undivided record request uses one best dataset. eq=include, neq=exclude. Limit only explicit; fields=columns; keys=groups. Rank/forecast: no metrics or relationships; join keys are not filters. "
                "Group/rank keys must be registered dataset keys. Use retrieve for content and select for columns; never count content. Use requested sources only. Default operational; reference needs explicit historical/training wording. Goals => reply=null. Choice/trade-off/pros-cons/learning-path advice is general unless data/evidence is requested: general act, goals=[], brief reply; never map options to datasets. Reply <=2 short sentences, max 600 chars. "
                "A leading greeting is independent: keep its act and emit the goal. No external-action goal. Follow-ups change explicit slots.\n"
                "Datasets: " + json.dumps(compact_datasets, ensure_ascii=False, separators=(",", ":")) + "\n"
                "Retrieval content fields: " + json.dumps(compact_retrieval, ensure_ascii=False,
                                                           separators=(",", ":")) + "\n"
                "Retrieve query is one exact contiguous topical span in goal_span; never join separated terms or IDs; keep ID filters separate.\n"
                "Reference datasets/classifications: " + json.dumps(compact_references, ensure_ascii=False,
                                                                        separators=(",", ":")) + "\n"
                "Operation/allowed-slot map: " + json.dumps(compact_operations, ensure_ascii=False,
                                                              separators=(",", ":")) + "\n"
                "Registered metrics: " + json.dumps(compact_metrics, ensure_ascii=False, separators=(",", ":")) + "\n"
                "Registered relationships: " + json.dumps(compact_relationships, ensure_ascii=False,
                                                            separators=(",", ":"))
            )
            if context:
                prompt += "\nTrusted prior goal context (do not repeat unchanged slots): " + json.dumps(
                    context, ensure_ascii=False, separators=(",", ":"))
        schema = {"type": "object", "properties": {**fields, "goals": goal_schema,
                  "reply": {"anyOf": [{**string, "maxLength": 600}, {"type": "null"}]}},
                  "required": [*fields, "goals", "reply"], "additionalProperties": False}
        import os
        strict_mode = (_proposal_input is None and self.settings.provider == "groq" and
                       os.environ.get("NEXUSOPS_GROQ_STRICT_STRUCTURED_OUTPUTS", "").strip() == "1")
        # Give generation a closed object per operation. Conditional schema
        # keywords remain in the canonical validator for cross-slot checks.
        if native:
            # The former per-operation anyOf repeated the large dataset field
            # catalogs nine times. On the approved local model this exceeded
            # its configured 4K context and caused Ollama to discard the start
            # of the system prompt. Send one compact closed shape instead;
            # operation-slot compatibility remains enforced by this parser.
            compact_goal = {"type": "object", "additionalProperties": False,
                            "required": required_goal_fields, "properties": goal_fields}
            wire_schema = {**schema, "properties": {**schema["properties"], "goals": {
                "type": "array", "maxItems": 4, "items": compact_goal}}}
        else:
            wire_schema = {**schema, "properties": {**schema["properties"], "goals": {
                **goal_schema, "items": {"anyOf": [
                    {"type": "object", "additionalProperties": False,
                     "required": required_goal_fields,
                     "properties": {**common_goal_fields, **slots,
                                    "operation": {"type": "string", "enum": [op]}}}
                    for op, slots in branches.items()
                ]}}}}
        if strict_mode:
            # The Strict subset uses a closed, required-nullable wire object.
            # Apply the canonical operation restrictions after null removal.
            wire_schema = groq_strict_schema(schema)
            wire_schema["properties"]["goals"]["items"].pop("allOf")
            prompt += (" Return the required JSON envelope. Set each unused or inapplicable optional "
                       "goal property to null; provide values only for the chosen operation's slots.")
        else:
            prompt += " Return the required JSON envelope. Omit unused or inapplicable optional goal properties."
        messages = [{"role": "system", "content": prompt}, {"role": "user", "content": text}]
        if native:
            url = self.settings.base_url[:-3] + "/api/chat"
            payload = {"model": self.settings.model, "messages": messages, "stream": False,
                       "think": False, "format": wire_schema, "options": {
                           "num_predict": MAX_OLLAMA_UNDERSTANDING_OUTPUT_TOKENS,
                           "temperature": 0}}
        else:
            url = self.settings.base_url + "/chat/completions"
            payload = {"model": self.settings.model, "messages": messages, "max_tokens": 3072,
                       "temperature": 0, "response_format": {"type": "json_schema", "json_schema": {
                           "name": "nexusops_semantic_request_v9", "strict": strict_mode, "schema": wire_schema}}}
        start = monotonic()
        if _proposal_input is None:
            if self.retry_after_seconds > 0:
                self.last_rate_limit = True
                raise ModelRateLimitError(self.retry_after_seconds)

            self.last_rate_limit = False

            try:
                raw = self._send(url, payload)
            except ModelRateLimitError as exc:
                self.last_rate_limit = True
                if exc.retry_after is not None:
                    self._retry_not_before = monotonic() + exc.retry_after
                if self.quota is not None:
                    self.quota.observe(self.quota_headers, limited=True, retry_after=exc.retry_after,
                                       dimension=self.quota_dimension)
                raise
        else:
            # The n8n model node has already used the shared adapter/gateway.
            # Treat its content as untrusted input and run the exact same
            # canonical schema parser below, without another provider call.
            if not isinstance(_proposal_input, str) or len(_proposal_input.encode("utf-8")) > 65536:
                raise ValueError("Model semantic output failed validation.")
            raw = json.dumps({"model": "nexusops-v1-understanding", "choices": [{
                "message": {"content": _proposal_input}, "finish_reason": "stop"}]},
                ensure_ascii=False)
        stage = "response_envelope"
        try:
            if len(raw) > 65536 and _proposal_input is None:
                raise ValueError()
            result = json.loads(raw)
            if self.quota is not None and _proposal_input is None:
                usage = result.get("usage") or {}
                tokens = (usage.get("prompt_tokens") or result.get("prompt_eval_count") or 0
                          ) + (usage.get("completion_tokens") or result.get("eval_count") or 0)
                self.quota.observe(self.quota_headers, used_tokens=tokens)
            message = result["message"] if native else result["choices"][0]["message"]
            stage = "completion_length"
            finish_reason = (result.get("done_reason") if native
                             else result["choices"][0].get("finish_reason"))
            if finish_reason == "length":
                usage = result.get("usage") or {}
                output_tokens = usage.get("completion_tokens", result.get("eval_count"))
                if type(output_tokens) is int and 0 <= output_tokens <= 10000:
                    self.last_semantic_diagnostics = {
                        "stage": stage, "code": "truncated_completion",
                        "finish_reason": "length", "output_tokens": output_tokens,
                    }
                raise ValueError()
            stage = "json_payload"
            obj = json.loads(message["content"])
            if not isinstance(obj, dict):
                raise ValueError()
            from jsonschema import Draft202012Validator

            stage = "dialogue_acts"
            if "dialogue_acts" not in obj:
                # Some otherwise complete analytical proposals omit the empty
                # dialogue-act list. Recover only the unambiguous single-goal
                # case: the goal span must cover the whole user turn, there
                # must be no separate reply, and no registered dialogue cue
                # may be present. Never infer that a mixed turn is analytical
                # only or discard a detectable greeting/thanks/correction.
                from tools.conversation_constraint_evidence import (
                    _DIALOGUE_ACT_CUES, source_span,
                )
                candidate_goals = obj.get("goals")
                recover_empty_acts = (
                    isinstance(candidate_goals, list)
                    and len(candidate_goals) == 1
                    and isinstance(candidate_goals[0], dict)
                    and obj.get("reply") is None
                    and isinstance(candidate_goals[0].get("goal_span"), str)
                    and source_span(text, candidate_goals[0]["goal_span"]).strip()
                    == text.strip()
                    and not any(cue.search(text) for cue in _DIALOGUE_ACT_CUES.values())
                )
                if recover_empty_acts:
                    obj["dialogue_acts"] = []
                    self.last_proposal_repairs.append(
                        "missing_dialogue_acts_defaulted_for_single_analytical_goal"
                    )
                else:
                    raise ValueError()
            stage = "envelope"
            if not set(schema["required"]) <= obj.keys():
                raise ValueError()
            goals = obj["goals"]
            if strict_mode:
                goals = normalize_strict_goal_nulls(goals)
            if isinstance(goals, list):
                # Preserve the proposal before deriving application intent.
                self.last_structured_proposal = json.loads(json.dumps(goals[:4], ensure_ascii=False))
                if _proposal_input is None:
                    # A fully matched, single-goal literal form can be grounded
                    # without trusting model-selected operation slots. Never
                    # repair a protected-field proposal or a multi-goal turn.
                    from tools.literal_market_intent import literal_market_goal
                    literal = literal_market_goal(text) if len(goals) <= 1 else None
                    protected = any(
                        name in json.dumps(goals, ensure_ascii=False)
                        for name in protected_fields
                    )
                    if literal is not None and not protected:
                        goals = [literal]
                        obj["dialogue_acts"] = []
                        obj["reply"] = None
                        self.last_proposal_repairs.append("literal_market_contract_recovered")
                    from tools.conversation_constraint_evidence import normalize_proposal_evidence
                    goals, proposal_repairs = normalize_proposal_evidence(text, goals)
                    self.last_proposal_repairs.extend(proposal_repairs)
                else:
                    # External proposal input is not a second model response.
                    # Retain its fields and filters for strict validation; only
                    # recover a uniquely parsed absolute date using the same
                    # registered date contract as provider-owned proposals.
                    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence
                    goals, proposal_repairs = normalize_external_proposal_evidence(
                        text, goals, previous_goal=_previous_goal,
                    )
                    self.last_proposal_repairs.extend(proposal_repairs)
            if _is_unambiguous_general_advice(text):
                # Keep clearly general advice on a bounded dialogue path even
                # when the provider already returned no goals. Explicit
                # data/evidence cues prevent this path.
                had_goals = bool(goals)
                goals = []
                obj["goals"] = []
                obj["dialogue_acts"] = ["general"]
                obj["reply"] = _safe_general_advice_reply(text, obj.get("reply"))
                if had_goals:
                    self.last_proposal_repairs.append(
                        "unambiguous_general_advice_routed_without_data_read"
                    )
            stage = "goal_shape"
            shape_diagnostic = None
            if not isinstance(goals, list):
                shape_diagnostic = {"stage": stage, "code": "goals_not_array",
                                    "received_type": type(goals).__name__}
            elif len(goals) > 4:
                shape_diagnostic = {"stage": stage, "code": "goal_limit_exceeded",
                                    "goal_count": min(len(goals), 5), "maximum": 4}
            else:
                for index, candidate in enumerate(goals):
                    if not isinstance(candidate, dict):
                        shape_diagnostic = {"stage": stage, "code": "goal_not_object",
                                            "goal_index": index,
                                            "received_type": type(candidate).__name__}
                        break
                    missing = sorted(set(required_goal_fields) - candidate.keys())
                    if missing:
                        shape_diagnostic = {"stage": stage, "code": "goal_required_fields_missing",
                                            "goal_index": index, "missing_fields": missing}
                        break
            if shape_diagnostic is not None:
                self.last_semantic_diagnostics = shape_diagnostic
                raise ValueError()
            for index, goal in enumerate(goals):
                operation = goal["operation"]
                if not isinstance(operation, str) or operation not in operations:
                    self.last_semantic_diagnostics = {"stage": stage, "code": "unsupported_operation",
                                                      "goal_index": index}
                    raise ValueError()
                if _proposal_input is None:
                    # Models can emit unused slots from the shared schema as
                    # null. Keep populated slots and unknown keys strict.
                    goal = {key: value for key, value in goal.items()
                            if not (value is None and key in goal_fields
                                    and key not in allowed_fields[operation])}
                    goals[index] = goal
                extra_fields = sorted(goal.keys() - set(allowed_fields[operation]))
                if _proposal_input is None and operation == "count" and extra_fields == ["fields"]:
                    # Some providers duplicate the constrained field as a
                    # projection (for example fields=["skills"] alongside a
                    # skills filter). A count has no row projection, so repair
                    # only this provably redundant model output. Preserve the
                    # filter and reject protected fields or any projection
                    # that is not already represented by a filter.
                    proposed_fields = goal.get("fields")
                    filters = goal.get("filters")
                    filter_fields = {
                        item.get("field") for item in filters
                        if isinstance(item, dict) and isinstance(item.get("field"), str)
                    } if isinstance(filters, list) else set()
                    if (isinstance(proposed_fields, list) and proposed_fields
                            and all(isinstance(field, str) for field in proposed_fields)
                            and not (set(proposed_fields) & protected_fields)
                            and set(proposed_fields) <= filter_fields):
                        goal.pop("fields")
                        self.last_proposal_repairs.append(
                            "redundant_count_filter_fields_removed"
                        )
                        extra_fields = []
                if extra_fields:
                    proposed_fields = goal.get("fields")
                    if (isinstance(proposed_fields, list)
                            and set(proposed_fields) & protected_fields):
                        raise ModelProtectedIdentityError("Protected analytical field.")
                    self.last_semantic_diagnostics = {"stage": stage, "code": "operation_incompatible_fields",
                                                      "goal_index": index, "operation": operation,
                                                      "fields": extra_fields,
                                                      "allowed_fields": sorted(allowed_fields[operation])}
                    raise ValueError()
            from tools.conversation_constraint_evidence import normalize_dialogue_acts
            dialogue_acts, dialogue_repairs = normalize_dialogue_acts(
                text, obj["dialogue_acts"], has_analytical_goals=bool(goals)
            )
            obj["dialogue_acts"] = dialogue_acts
            self.last_proposal_repairs.extend(dialogue_repairs)
            if "unambiguous_period_recovered" in self.last_proposal_repairs:
                self.last_constraint_recovery = {
                    "field": goals[0].get("date_field"),
                    "span": goals[0].get("date_span"),
                }
            stage = "schema_validation"
            violation = next(Draft202012Validator(schema).iter_errors({**obj, "goals": goals}), None)
            if violation is not None:
                path = list(violation.absolute_path)
                protected_slot = (len(path) >= 3 and path[0] == "goals"
                                  and (path[2] in {"fields", "keys", "sort", "date_field"}
                                       or (path[2] == "filters" and path[-1] == "field")))
                if protected_slot and isinstance(violation.instance, str) and violation.instance in protected_fields:
                    raise ModelProtectedIdentityError("Protected analytical field.")
                # Validation messages may contain source text; report the
                # standard rule only, never the violating instance.
                diagnostic = {"stage": stage, "code": "schema_violation",
                              "rule": violation.validator}
                if violation.validator == "required" and isinstance(violation.instance, dict):
                    missing = sorted(set(violation.validator_value) - violation.instance.keys())
                    if missing:
                        diagnostic["missing_fields"] = missing[:8]
                    for component in violation.absolute_path:
                        if component == "goals":
                            continue
                        if type(component) is int and 0 <= component < 4:
                            diagnostic["goal_index"] = component
                            break
                elif violation.validator == "dependentRequired" and isinstance(violation.instance, dict):
                    for trigger, required in violation.validator_value.items():
                        missing = sorted(set(required) - violation.instance.keys())
                        if trigger in violation.instance and missing:
                            diagnostic["trigger_field"] = trigger
                            diagnostic["missing_fields"] = missing[:4]
                            break
                    for component in violation.absolute_path:
                        if component == "goals":
                            continue
                        if type(component) is int and 0 <= component < 4:
                            diagnostic["goal_index"] = component
                            break
                self.last_semantic_diagnostics = diagnostic
                raise ValueError()
            if strict_mode:
                stage = "strict_wire"
                if not Draft202012Validator(wire_schema).is_valid(obj):
                    raise ValueError()
            proposal = {
                "dialogue_acts": list(obj["dialogue_acts"]),
                "goals": json.loads(json.dumps(goals[:4], ensure_ascii=False)),
                "reply": obj["reply"],
            }
            goals = [{**goal, "intent": operations[goal["operation"]].intent} for goal in goals]
            dialogue_acts, reply = obj["dialogue_acts"], obj["reply"]
            # 'general' is the catch-all dialogue act. With analytical goals
            # and no separate reply, it has no independent meaning. Preserve
            # all specific acts and any actual general-dialogue content.
            if goals and reply is None:
                dialogue_acts = [act for act in dialogue_acts if act != "general"]
            intents = tuple(dict.fromkeys([*(goal["intent"] for goal in goals), *dialogue_acts])) or ("unknown",)
            entities = tuple(dict.fromkeys(entry["value"] for goal in goals for entry in goal.get("filters", [])))
            constraints = tuple(dict.fromkeys([*(entry["evidence"] for goal in goals for entry in goal.get("filters", [])),
                                               *(goal["date_span"] for goal in goals if goal.get("date_span"))]))
            periods = tuple(dict.fromkeys(goal["date_span"] for goal in goals if goal.get("date_span")))
            proposed_metrics = tuple(dict.fromkeys(goal["metric"] for goal in goals if goal.get("metric")))
            proposed_relationships = tuple(dict.fromkeys(goal["relationship"] for goal in goals if goal.get("relationship")))
            usage = result.get("usage") or {}
            provider = "n8n_model_gateway" if _proposal_input is not None else self.settings.provider
            return Classification(intents[0], result["model"], round((monotonic()-start)*1000, 2),
                                  result.get("prompt_eval_count", usage.get("prompt_tokens")),
                                  result.get("eval_count", usage.get("completion_tokens")), intents,
                                  entities, constraints, periods, proposed_metrics, proposed_relationships,
                                  tuple(goals), reply, provider, proposal=proposal)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            self.last_semantic_error = stage
            if self.last_semantic_diagnostics is None:
                self.last_semantic_diagnostics = {"stage":stage, "code":"invalid_model_output"}
            raise ValueError("Model semantic output failed validation.") from None

    def classify_proposal(self, text: str, proposal: str, *, context=None, previous_goal=None) -> Classification:
        """Validate an n8n-produced proposal with the canonical schema, without inference."""
        return self.classify(text, context=context, _proposal_input=proposal,
                             _previous_goal=previous_goal)

    def generate_structured(self, messages, response_format):
        """Use this gateway's configured, quota-governed client for a JSON response."""
        self.last_structured_error_code = None
        if not isinstance(messages, list) or not 1 <= len(messages) <= 8:
            self.last_structured_error_code = "invalid_generation_message_count"
            raise ValueError("Invalid structured generation request.")
        if any(not isinstance(item, dict) or set(item) != {"role", "content"}
               or item["role"] not in {"system", "user"}
               or not isinstance(item["content"], str) for item in messages):
            self.last_structured_error_code = "invalid_generation_message_shape"
            raise ValueError("Invalid structured generation request.")
        if not isinstance(response_format, dict):
            self.last_structured_error_code = "invalid_generation_response_format"
            raise ValueError("Invalid structured generation request.")
        try:
            request_bytes = len(json.dumps(
                {"messages": messages, "response_format": response_format},
                ensure_ascii=False, separators=(",", ":"), allow_nan=False,
            ).encode("utf-8"))
        except (TypeError, ValueError, UnicodeEncodeError):
            self.last_structured_error_code = "invalid_generation_response_format"
            raise ValueError("Invalid structured generation request.") from None
        # Retrieval context is independently bounded at 24 KB. This larger
        # cap accounts for the fixed analyst/critic instructions and response
        # schema while keeping the complete provider input strictly bounded.
        if request_bytes > MAX_STRUCTURED_GENERATION_BYTES:
            self.last_structured_error_code = "generation_prompt_too_large"
            raise ValueError("Invalid structured generation request.")
        selected_model = self.settings.model
        self.last_structured_usage = {}
        schema = None
        if response_format.get("type") == "json_schema":
            schema = (response_format.get("json_schema") or {}).get("schema")
            if not isinstance(schema, dict):
                self.last_structured_error_code = "invalid_response_schema"
                raise ValueError("Invalid structured response schema.")
        native = self.settings.provider == "ollama" and self.settings.base_url.endswith("/v1")
        output_limit = (MAX_OLLAMA_STRUCTURED_OUTPUT_TOKENS
                        if self.settings.provider == "ollama" else 4096)
        if native:
            url = self.settings.base_url[:-3] + "/api/chat"
            payload = {"model": selected_model, "messages": messages, "stream": False,
                       "think": False, "format": schema or "json", "options": {
                           "num_predict": output_limit, "temperature": 0}}
        else:
            url = self.settings.base_url + "/chat/completions"
            payload = {"model": selected_model, "messages": messages, "max_tokens": output_limit,
                       "temperature": 0, "response_format": response_format}
        if self.retry_after_seconds > 0:
            self.last_rate_limit = True
            raise ModelRateLimitError(self.retry_after_seconds)
        self.last_rate_limit = False
        try:
            raw = self._send(url, payload, timeout_seconds=min(180, self.settings.timeout_seconds))
        except ModelRateLimitError as exc:
            self.last_rate_limit = True
            if exc.retry_after is not None:
                self._retry_not_before = monotonic() + exc.retry_after
            if self.quota is not None:
                self.quota.observe(self.quota_headers, limited=True, retry_after=exc.retry_after,
                                   dimension=self.quota_dimension)
            raise
        try:
            if len(raw) > 65536:
                self.last_structured_error_code = "provider_body_too_large"
                raise ValueError()
            result = json.loads(raw)
            usage = result.get("usage") or {}
            input_tokens = usage.get("prompt_tokens", result.get("prompt_eval_count"))
            output_tokens = usage.get("completion_tokens", result.get("eval_count"))
            self.last_structured_usage = {
                key: value for key, value in (("input_tokens", input_tokens), ("output_tokens", output_tokens))
                if type(value) is int and value >= 0
            }
            if self.quota is not None:
                tokens = ((usage.get("prompt_tokens") or result.get("prompt_eval_count") or 0)
                          + (usage.get("completion_tokens") or result.get("eval_count") or 0))
                self.quota.observe(self.quota_headers, used_tokens=tokens)
            message = result["message"] if native else result["choices"][0]["message"]
            if (result.get("done_reason") == "length" if native else
                    result["choices"][0].get("finish_reason") == "length"):
                self.last_structured_error_code = "generation_truncated"
                raise ValueError()
            content = message.get("content")
            if not isinstance(content, str) or not content.strip() or len(content) > 60000:
                self.last_structured_error_code = "content_invalid"
                raise ValueError()
            return content
        except json.JSONDecodeError:
            self.last_structured_error_code = "provider_json_invalid"
            raise ValueError("Model structured output failed validation.") from None
        except (ValueError, TypeError, KeyError, IndexError, AttributeError):
            if self.last_structured_error_code is None:
                self.last_structured_error_code = "provider_response_shape_invalid"
            raise ValueError("Model structured output failed validation.") from None




    def _send(self, url, payload, *, timeout_seconds=None):
        from tools.agent.model_quota import quota_headers, _DIMENSIONS
        self.quota_headers = {}
        self.quota_dimension = None
        self.last_provider_http_status = None
        self.last_provider_error_code = None
        self.last_provider_error_type = None
        request = Request(url,
                          data=json.dumps(payload).encode(),
                          headers={"Authorization": "Bearer " + self.settings.api_key,
                                   "Content-Type": "application/json", "User-Agent": "NexusOps-V1/1"})
        try:
            timeout = min(180, self.settings.timeout_seconds) if timeout_seconds is None else timeout_seconds
            with build_opener(NoRedirect()).open(request, timeout=timeout) as response:
                self.quota_headers = quota_headers(response.headers)
                return response.read(65537)
        except HTTPError as exc:
            self.quota_headers = quota_headers(exc.headers)
            self.last_provider_http_status = exc.code
            # Keep only fixed provider error identifiers for diagnosis. Provider
            # messages and raw bodies may contain prompts, user data, or secrets.
            provider_error = None
            try:
                body = json.loads(exc.read(4096))
                provider_error = body.get("error") if isinstance(body, dict) else None
            except (ValueError, TypeError, AttributeError):
                pass
            if isinstance(provider_error, dict):
                safe_codes = {
                    "invalid_request_error", "invalid_api_key", "model_not_found",
                    "unsupported_value", "json_validate_failed", "bad_request",
                    "context_length_exceeded", "rate_limit_exceeded",
                    "authentication_error", "permission_error", "not_found_error",
                    "api_error", "rate_limit_error", "server_error",
                }
                code = provider_error.get("code")
                error_type = provider_error.get("type")
                if isinstance(code, str) and code in safe_codes:
                    self.last_provider_error_code = code
                if isinstance(error_type, str) and error_type in safe_codes:
                    self.last_provider_error_type = error_type
            provider_says_rate_limited = (
                self.last_provider_error_code == "rate_limit_exceeded"
                or self.last_provider_error_type == "rate_limit_error"
            )
            if exc.code == 429 or provider_says_rate_limited:
                try:
                    message = provider_error.get("message", "").casefold() if isinstance(provider_error, dict) else ""
                    self.quota_dimension = next((name for phrase,name in _DIMENSIONS.items() if phrase in message), None)
                except (AttributeError, TypeError):
                    pass
                if self.quota_dimension is None:
                    if self.quota_headers.get("x-ratelimit-remaining-tokens") == "0":
                        self.quota_dimension = "TPM"
                    elif self.quota_headers.get("x-ratelimit-remaining-requests") == "0":
                        self.quota_dimension = "RPM"
                raise ModelRateLimitError(
                    parse_retry_after(exc.headers.get("Retry-After"))
                ) from None
            # Groq access denial can use the configured local fallback.
            # Other providers' authorization errors remain fail-closed.
            if exc.code in {500, 502, 503, 504} or (
                exc.code == 403 and self.settings.provider == "groq"
            ):
                raise ModelTransportUnavailable("Model provider transport unavailable.",
                                                status_code=exc.code) from None
            raise RuntimeError(
                f"Model provider HTTP {exc.code}."
            ) from None
        except (URLError, OSError) as exc:
            raise ModelTransportUnavailable("Model transport unavailable.",
                                            transport_error_code=_safe_transport_error_code(exc)) from None
