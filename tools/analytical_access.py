"""Registry-validated, backend-neutral analytical reads for NexusOps v1."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from math import isfinite
import re
from time import monotonic
from collections.abc import Mapping
from typing import Protocol
from uuid import uuid4

from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter, ElasticsearchAdapterError
from tools.analytics_engine.models import FilterCondition, FilterGroup, FilterOperator, MetricSpec, SortSpec
from tools.dataset_registry import (
    canonical_mapping, get_dataset_profile, get_dataset_query_fields,
    get_operational_contract, resolve_scope,
)
from tools.datasets.dynamic_contract_store import DynamicDatasetRegistryError

MAX_PAGE = 500
MAX_WINDOW = 5000
MAX_REQUESTS = 60
MAX_SECONDS = 30
_RANGE = {"gt", "gte", "lt", "lte", "between"}
_NUMERIC = {"byte", "short", "integer", "long", "float", "double", "scaled_float", "half_float"}
_INTEGER_BITS = {"byte": 8, "short": 16, "integer": 32, "long": 64}
_OPERATIONS = {"discover", "select", "count", "counts", "aggregate", "group", "distinct", "calendar"}


class ReadService(Protocol):
    def execute(self, request: ReadRequest, *, budget: ReadBudget | None = None) -> ReadResult: ...


class ReadAdapter(Protocol):
    def execute_read(self, plan: dict, budget: ReadBudget) -> dict: ...


@dataclass
class ReadBudget:
    """One deadline and request cap shared by all pages and relationship lookups."""

    deadline: float = field(default_factory=lambda: monotonic() + MAX_SECONDS)
    requests: int = 0

    def next_timeout(self) -> float:
        self.check()
        if self.requests >= MAX_REQUESTS:
            raise ElasticsearchAdapterError("Request budget exhausted.", details={"code": "budget"})
        self.requests += 1
        return min(8.0, self.deadline - monotonic())

    def check(self) -> None:
        if monotonic() >= self.deadline:
            raise ElasticsearchAdapterError("Read deadline expired.", details={"code": "timeout"})


@dataclass(frozen=True)
class ReadRequest:
    dataset: str
    operation: str
    scope: str = "operational"
    classification: str | None = None
    record_type: str | None = None
    fields: tuple[str, ...] = ()
    filters: tuple[FilterCondition | FilterGroup, ...] = ()
    sort: tuple[SortSpec, ...] = ()
    keys: tuple[str, ...] = ()
    metrics: tuple[MetricSpec, ...] = ()
    calendar: tuple[str, str, str, str] | None = None  # field, interval, inclusive start, exclusive end
    limit: int = 100
    offset: int = 0
    after: tuple | None = None
    facets: tuple[tuple[str, FilterCondition], ...] = ()


@dataclass(frozen=True)
class ReadResult:
    status: str
    operation: str
    dataset: str | None
    source: str | None
    scope: str
    classification: str | None
    grain: dict
    count_unit: str
    data: dict
    filters: tuple
    complete: bool
    provenance: dict
    duration_ms: float
    trace_id: str
    requests: int
    relationship: str | None = None
    diagnostics: dict = field(default_factory=dict)
    warnings: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()
    error: dict | None = None
    version: str = "1.0"


def _contract(request: ReadRequest, *, client=None) -> dict:
    if request.scope == "operational":
        if request.classification is not None:
            raise ValueError("Operational classification is fixed by the Dataset Registry.")
        return get_operational_contract(request.dataset, client=client)
    (alias,) = resolve_scope(
        request.scope, dataset_id=request.dataset,
        classification=request.classification, client=client,
    )
    profile = get_dataset_profile(request.dataset)
    classification = request.classification
    if classification is None:
        raise ValueError("Reference scope requires one dataset and classification.")
    fields = get_dataset_query_fields(profile, classification)
    if request.operation != "discover":
        classification_field = canonical_mapping(request.dataset)["properties"].get("data_classification", {})
        if classification_field.get("type") != "keyword":
            raise ValueError("Reference contract lacks an exact classification field.")
        fields["data_classification"] = {**classification_field, "roles": ["filter"]}
    return {
        "alias": alias, "classification": request.classification, "fields": fields,
        "record_types": {}, "physical_record_type_field": None,
        "identity_fields": profile.get("document_id_fields", ()),
        "provenance_fields": profile.get("provenance_contract", {}).get("required_fields", ()),
    }


def _field(contract, name, role=None):
    if not isinstance(name, str) or name not in contract["fields"]:
        raise ValueError("Field is outside the registered query contract.")
    spec = contract["fields"][name]
    if role and role not in spec["roles"]:
        raise ValueError(f"Field '{name}' does not support {role}.")
    return spec


def _authorize_dynamic_operations(request, contract, metrics, facets):
    if not contract.get("dynamic_contract"):
        return
    allowed = set(contract["operations"])
    required = set()
    if request.operation in {"discover", "select"}:
        required.add("retrieve")
    elif request.operation in {"count", "counts"}:
        required.add("count")
    if request.filters or facets or request.calendar:
        required.add("filter")
    if request.sort:
        required.add("sort")
    if request.keys or request.operation in {"distinct", "group", "calendar"}:
        required.add("group_by")
    for metric in metrics.values():
        function = metric["function"]
        required.add("count" if function in {"count_documents", "value_count"} else function)
    denied = sorted(required - allowed)
    if denied:
        raise ValueError(f"Operation is outside the active dataset contract: {', '.join(denied)}.")


def _calendar_date(value: object) -> date:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        raise ValueError("Expected an ISO calendar date (YYYY-MM-DD).")
    return date.fromisoformat(value)


def _scalar(value, kind):
    if kind == "date":
        return _calendar_date(value)
    if kind in _NUMERIC:
        bits = _INTEGER_BITS.get(kind)
        if bits is not None:
            if type(value) is not int or not -(2 ** (bits - 1)) <= value < 2 ** (bits - 1):
                raise ValueError("Expected an integer within the mapped field range.")
        elif type(value) not in (int, float) or abs(value) > 2**63 - 1 or not isfinite(value):
            raise ValueError("Expected a finite mapped number.")
    elif kind == "boolean":
        if type(value) is not bool:
            raise ValueError("Expected a boolean.")
    elif kind in {"keyword", "constant_keyword", "wildcard", "ip"}:
        if not isinstance(value, str) or not value.strip() or len(value) > 1024:
            raise ValueError("Expected a nonempty exact value of at most 1024 characters.")
    else:
        raise ValueError("Mapped field does not support exact values.")
    return value


def _condition(node, contract, depth=0, remaining=None):
    remaining = [160] if remaining is None else remaining
    remaining[0] -= 1
    if remaining[0] < 0:
        raise ValueError("Too many filter clauses.")
    if depth > 3:
        raise ValueError("Filter nesting exceeds the read limit.")
    if isinstance(node, FilterGroup):
        if not isinstance(node.conditions, tuple) or not 1 <= len(node.conditions) <= 32:
            raise ValueError("Invalid filter group size.")
        return {"node_type": "group", "logic": node.logic.value,
                "children": [_condition(child, contract, depth + 1, remaining) for child in node.conditions]}
    if not isinstance(node, FilterCondition):
        raise ValueError("Filters must use the structured filter model.")
    spec = _field(contract, node.field, "filter")
    op = node.operator.value
    kind = spec["type"]
    value = node.value
    if op in {"exists", "not_exists"}:
        pass
    elif op in {"in", "not_in", "between"}:
        if len(value) > 100:
            raise ValueError("Too many values in one filter.")
        parsed = [_scalar(item, kind) for item in value]
        if op == "between":
            first, last = parsed
            if isinstance(first, date) and isinstance(last, date):
                reversed_range = first > last
            elif isinstance(first, (int, float)) and isinstance(last, (int, float)):
                reversed_range = first > last
            else:
                raise ValueError("Range filters require numeric or date fields.")
            if reversed_range:
                raise ValueError("Range starts after its end.")
    else:
        _scalar(value, kind)
    if op in _RANGE and kind not in _NUMERIC | {"date"}:
        raise ValueError("Range filters require numeric or date fields.")
    values = value if op in {"in", "not_in", "between"} else [value]
    if node.field == contract["physical_record_type_field"] and op not in {"exists", "not_exists"}:
        if any(item not in contract["record_types"] for item in values):
            raise ValueError("Record type filter is outside the dataset contract.")
    if node.field == "data_classification" and op in {"eq", "in"}:
        if set(values) != {contract["classification"]}:
            raise ValueError("Classification filter is outside the request scope.")
    return {"node_type": "condition", "field": {"name": node.field}, "operator": op, "value": value}


def _plan(request, contract):
    op = request.operation
    if not isinstance(op, str) or op not in _OPERATIONS:
        raise ValueError("Unsupported read operation.")
    for values, maximum in ((request.fields, 64), (request.filters, 32), (request.sort, 4),
                            (request.keys, 4), (request.metrics, 12), (request.facets, 20)):
        if not isinstance(values, tuple) or len(values) > maximum:
            raise ValueError("Invalid request collection or collection size.")
    if type(request.limit) is not int or not 1 <= request.limit <= MAX_PAGE:
        raise ValueError("Invalid page size.")
    if type(request.offset) is not int or not 0 <= request.offset < MAX_WINDOW:
        raise ValueError("Invalid page offset.")
    if ((request.offset or request.sort or request.fields) and op != "select"
            or op in {"group", "distinct"} and not request.keys
            or request.keys and op not in {"group", "distinct", "calendar"}
            or bool(request.calendar) != (op == "calendar")
            or op == "counts" and not request.facets
            or request.facets and op not in {"counts", "calendar"}
            or request.metrics and op not in {"aggregate", "group", "calendar"}
            or op == "aggregate" and not request.metrics
            or request.after is not None and op not in {"group", "distinct", "calendar"}
            or op == "discover" and (request.filters or request.record_type)):
        raise ValueError("Parameters are incompatible with this read operation.")
    if op == "select" and not request.fields:
        raise ValueError("Select requires an explicit field projection.")
    for name in request.fields:
        _field(contract, name)
    for name in request.keys:
        _field(contract, name, "group_by")
    if len(set(request.keys)) != len(request.keys):
        raise ValueError("Grouping keys must be distinct.")
    if len(request.keys) > 1 and set(request.keys) & {"skills", "raw_skill_labels", "self_reported_skill_ids",
                                                         "qualifying_course_ids"}:
        raise ValueError("Composite identity cannot contain multi-valued skill or course arrays.")
    if request.calendar and set(request.keys) & {"skills", "raw_skill_labels", "self_reported_skill_ids",
                                                  "qualifying_course_ids"}:
        raise ValueError("Calendar composite keys cannot contain multi-valued skill or course arrays.")
    sort_fields = set()
    for sort in request.sort:
        if not isinstance(sort, SortSpec):
            raise ValueError("Sort must use the structured sort model.")
        spec = _field(contract, sort.field)
        if sort.field in sort_fields:
            raise ValueError("Sort fields must be distinct.")
        sort_fields.add(sort.field)
        if not ({"sort", "group_by"} & set(spec["roles"])):
            raise ValueError("Field does not support sorting.")
    remaining = [160]
    conditions = [_condition(node, contract, remaining=remaining) for node in request.filters]
    physical_type = contract["physical_record_type_field"]
    if request.record_type is not None and (not isinstance(request.record_type, str)
                                            or request.record_type not in contract["record_types"]):
        raise ValueError("Record type is outside the dataset contract.")
    if physical_type and request.record_type is not None:
        conditions.append(_condition(_eq(physical_type, request.record_type), contract))
    if op != "discover":
        conditions.append(_condition(_eq("data_classification", contract["classification"]), contract))

    calendar = request.calendar
    key_types = [contract["fields"][name]["type"] for name in request.keys]
    if calendar is not None:
        if not isinstance(calendar, tuple) or len(calendar) != 4:
            raise ValueError("Calendar requires field, interval, start and end.")
        name, interval, start, end = calendar
        spec = _field(contract, name, "filter")
        if spec["type"] != "date" or interval not in ("day", "week", "month", "quarter", "year"):
            raise ValueError("Invalid calendar date field or interval.")
        days = (_calendar_date(end) - _calendar_date(start)).days
        if not 0 < days <= 3660:
            raise ValueError("Calendar range must be increasing and at most ten years.")
        conditions += [_condition(FilterCondition(name, FilterOperator.GTE, start), contract),
                       _condition(FilterCondition(name, FilterOperator.LT, end), contract)]
        key_types = ["date", *key_types]
    after = request.after
    if after is not None:
        if not isinstance(after, tuple) or len(after) != len(key_types):
            raise ValueError("Invalid composite continuation key.")
        for value, kind in zip(after, key_types):
            if value is not None:
                _scalar(value, kind)
    metrics = {}
    for spec in request.metrics:
        if not isinstance(spec, MetricSpec):
            raise ValueError("Metrics must use the structured metric model.")
        name, function = spec.field, spec.function.value
        if function not in {"count_documents", "value_count", "sum", "avg", "min", "max"}:
            raise ValueError("Only exact numeric and document aggregation primitives are supported.")
        if name is not None:
            definition = _field(contract, name, "metric")
            aggregations = definition.get("aggregations", ())
            allowed_aggregations = (
                aggregations if contract.get("dynamic_contract")
                else definition.get("aggregations", (function,))
            )
            if definition["type"] not in _NUMERIC or function not in allowed_aggregations:
                raise ValueError("Unsupported field aggregation.")
        alias = spec.alias or (f"{function}_{name}" if name else function)
        if alias in metrics:
            raise ValueError("Duplicate aggregation name.")
        metrics[alias] = {"alias": alias, "function": function, "field": {"name": name}}

    facets = {}
    for pair in request.facets:
        if not isinstance(pair, tuple) or len(pair) != 2 or not isinstance(pair[1], FilterCondition):
            raise ValueError("A named count requires a structured filter condition.")
        label, condition = pair
        if not isinstance(label, str) or not label.strip() or len(label) > 1024 or label in facets:
            raise ValueError("Invalid or duplicate named count.")
        facets[label] = _condition(condition, contract)

    _authorize_dynamic_operations(request, contract, metrics, facets)

    sorting = {item.field: item.order.value for item in request.sort}
    if op == "select":
        for key in contract["identity_fields"]:
            if key in contract["fields"] and contract["fields"][key]["type"] in {"keyword", "integer", "long"}:
                sorting.setdefault(key, "asc")
    return {
        "operation": op, "index": contract["alias"], "dataset": request.dataset,
        "scope": request.scope, "classification": request.classification,
        "dynamic_contract": bool(contract.get("dynamic_contract")),
        "contract_version": contract.get("contract_version"),
        "contract_digest": contract.get("contract_digest"),
        "filters": {"node_type": "group", "logic": "and", "children": conditions} if conditions else None,
        "fields": request.fields, "sort": sorting, "keys": request.keys, "metrics": list(metrics.values()),
        "calendar": calendar, "after": after, "offset": request.offset, "window": MAX_WINDOW,
        "limit": min(request.limit, MAX_WINDOW - request.offset), "facets": facets,
    }


def validate_read_request(request: ReadRequest) -> None:
    """Validate a planner handoff without contacting Elasticsearch."""
    _plan(request, _contract(request))


def _eq(name, value):
    return FilterCondition(name, FilterOperator.EQ, value)


class AnalyticalAccess:
    def __init__(self, adapter: ReadAdapter | None = None):
        self._client = None
        if adapter is None:
            from config import get_serving_elasticsearch_client
            self._client = get_serving_elasticsearch_client()
            adapter = ElasticsearchAdapter(self._client)
        self.adapter = adapter

    def close(self):
        if self._client is not None:
            self._client.close()
            self._client = None

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def execute(self, request: ReadRequest, *, budget: ReadBudget | None = None) -> ReadResult:
        """Execute with a fresh budget, or share an existing request-scoped budget."""
        return self._execute(request, budget if budget is not None else ReadBudget(), uuid4().hex)

    def retrieve(self, request, *, budget: ReadBudget | None = None, trace_id: str | None = None):
        """Run one validated ranked retrieval through this access object's shared client."""
        from dataclasses import replace
        from time import monotonic

        from tools.retrieval_contract import RetrievalRequest, prepare_retrieval
        from tools.retrieval_search import normalize_retrieval_result, retrieval_search_args

        trace = trace_id or uuid4().hex
        shared_budget = budget if budget is not None else ReadBudget()
        started = monotonic()
        prepared = None
        try:
            if not isinstance(request, RetrievalRequest):
                raise ValueError("Provide a typed retrieval request.")
            prepared = prepare_retrieval(request)
            adapter = self.adapter
            client = getattr(adapter, "client", None)
            transport = getattr(adapter, "_v1_request", None)
            compiler = getattr(adapter, "_build_query", None)
            if client is None or not callable(transport) or not callable(compiler):
                raise ElasticsearchAdapterError("Shared adapter lacks ranked retrieval transport.",
                                                details={"code": "unsupported"})
            def compile_filters(plan: dict) -> dict:
                query = compiler(plan)
                if not isinstance(query, dict):
                    raise ElasticsearchAdapterError("Invalid compiled retrieval query.",
                                                    details={"code": "backend"})
                return query

            args = retrieval_search_args(prepared, compile_filters, 8.0)
            before = transport(shared_budget, lambda current, _: current.indices.get_alias(index=args["index"]))
            body = transport(shared_budget, lambda current, timeout: current.search(
                **retrieval_search_args(prepared, compile_filters, timeout), _nexusops_scoring=True,
            ))
            after = transport(shared_budget, lambda current, _: current.indices.get_alias(index=args["index"]))
            if not isinstance(before, Mapping) or not isinstance(after, Mapping) or not isinstance(body, Mapping):
                raise ElasticsearchAdapterError("Invalid retrieval transport response.",
                                                details={"code": "backend"})
            from tools.retrieval_search import verify_retrieval_backings
            backings = verify_retrieval_backings(prepared, before, after)
            result = normalize_retrieval_result(
                prepared, body, trace_id=trace, duration_ms=(monotonic() - started) * 1000,
                requests=shared_budget.requests, verified_backings=backings,
            )
            result = replace(result, provenance={
                **result.provenance, "verified_backings": tuple(sorted(backings)),
            })
        except ValueError as exc:
            return self._retrieval_failure("invalid_request", request, trace, shared_budget, exc,
                                           "invalid_request", started=started, prepared_request=prepared)
        except ElasticsearchAdapterError as exc:
            code = exc.details.get("code", "backend")
            status = "unauthorized_scope" if code in {"authorization", "alias_binding"} else (
                "partial_retrieval" if code in {"partial", "timeout", "budget", "ranking_unavailable"}
                else "backend_unavailable"
            )
            result = self._retrieval_failure(status, request, trace, shared_budget, exc, code,
                                             started=started, prepared_request=prepared)
        return result

    def retrieve_many(self, requests, *, limit, budget: ReadBudget | None = None, trace_id: str | None = None):
        """Execute a validated source batch in stable order under one shared budget."""
        from dataclasses import replace
        from time import monotonic

        from tools.retrieval_search import prepare_retrieval_batch

        shared_budget = budget if budget is not None else ReadBudget()
        trace = trace_id or uuid4().hex
        try:
            prepared = prepare_retrieval_batch(requests, limit=limit)
        except ValueError:
            raise
        allocated = tuple(replace(request, limit=item.selection.limit)
                          for request, item in zip(requests, prepared))
        results = []
        for request in allocated:
            if shared_budget.requests >= MAX_REQUESTS or monotonic() >= shared_budget.deadline:
                results.append(self._retrieval_failure("partial_retrieval", request, trace, shared_budget,
                                                       "budget", "budget", started=monotonic(),
                                                       prepared_request=request))
                continue
            results.append(self.retrieve(request, budget=shared_budget, trace_id=trace))
        return tuple(results)

    def retrieve_context(self, question, requests, *, limit, budget: ReadBudget | None = None, trace_id=None):
        """Prepare turn-local evidence only from results produced in this call."""
        from tools.retrieval_context import prepare_retrieval_context

        trace = trace_id or uuid4().hex
        results = self.retrieve_many(requests, limit=limit, budget=budget, trace_id=trace)
        backings = {}
        for result in results:
            if result.trace_id != trace:
                raise ValueError("Retrieval result belongs to another execution trace.")
            if result.source and result.provenance.get("verified_backings"):
                backings[result.source] = frozenset(result.provenance["verified_backings"])
        return prepare_retrieval_context(
            question, requests, results, trace_id=trace, alias_backings=backings, result_limit=limit,
        )

    @staticmethod
    def _retrieval_failure(status, request, trace, budget, error, code=None, *, started=None,
                           prepared_request=None):
        from time import monotonic

        dataset = getattr(request, "dataset", None)
        source = None
        classification = getattr(request, "classification", None)
        filters = ()
        projection = ()
        limit = getattr(request, "limit", None)
        if prepared_request is not None:
            try:
                from tools.retrieval_contract import prepare_retrieval
                prepared = prepare_retrieval(request)
                source, classification = prepared.alias, prepared.classification
                filters = tuple(item.to_dict() for item in request.filters)
                projection = prepared.selection.fields
                limit = prepared.selection.limit
            except ValueError:
                pass
        return ReadResult(
            status=status, operation="retrieve", dataset=dataset, source=source, scope="operational",
            classification=classification, grain={}, count_unit="documents",
            data={"records": [], "limit": limit} if limit is not None else {"records": []},
            filters=filters, complete=False,
            provenance={"alias": source, "projected_fields": projection,
                        "verified_backings": (), "raw_hit_count": None,
                        "normalized_record_count": 0} if source else {},
            duration_ms=(monotonic() - (started or monotonic())) * 1000,
            trace_id=trace, requests=budget.requests,
            error={"code": code or "invalid_request", "message": "Retrieval source failed."},
        )

    def _execute(self, request, budget, trace):
        started = monotonic()
        contract = {}
        data = {}
        error = None
        status = "success"
        filters = ()
        if not isinstance(request, ReadRequest):
            return ReadResult(
                "invalid", "invalid", None, None, "operational", None, {}, "documents", {}, (), False,
                {"alias": None, "record_fields": ()}, (monotonic() - started) * 1000, trace, budget.requests,
                error={"code": "invalid_request", "message": "Provide a structured request with one logical dataset."},
            )
        try:
            if not isinstance(request.dataset, str):
                raise ValueError("Provide a structured request with one logical dataset.")
            contract = _contract(request, client=getattr(self.adapter, "client", None))
            plan = _plan(request, contract)
            filters = tuple(plan["filters"]["children"]) if plan["filters"] else ()
            if request.scope == "reference" and request.operation != "discover":
                mapped = self.adapter.execute_read({**plan, "operation": "discover"}, budget)["properties"]
                spec = mapped.get("data_classification", {})
                if (spec.get("type") != "keyword" or spec.get("index") is False
                        or "null_value" in spec or "normalizer" in spec or spec.get("ignore_above", 1024) < 9):
                    raise ElasticsearchAdapterError("Reference mapping cannot isolate classification.",
                                                    details={"code": "schema"})
            data = self.adapter.execute_read(plan, budget)
            budget.check()
            if request.operation == "discover":
                mapped = data["properties"]
                expected = {key: value["type"] for key, value in contract["fields"].items()}
                if any(mapped.get(key, {}).get("type") != kind for key, kind in expected.items()):
                    raise ElasticsearchAdapterError("Mapped fields differ from the registry.", details={"code": "schema"})
                data["contract"] = contract
        except (ValueError, TypeError, KeyError) as exc:
            status, error, data = "invalid", {"code": "invalid_request", "message": str(exc)}, {}
        except DynamicDatasetRegistryError as exc:
            status, error, data = "failed", {"code": "registry_contract", "message": str(exc)}, {}
        except ElasticsearchAdapterError as exc:
            code = exc.details.get("code", "backend")
            status = {
                "partial": "partial", "unavailable": "unavailable",
                "authorization": "forbidden", "alias_binding": "forbidden",
            }.get(code, "failed")
            error, data = {"code": code, "message": str(exc)}, {}
        grain = contract.get("record_types", {})
        if contract.get("dynamic_contract"):
            grain = {"record": contract["grain_description"]}
        if isinstance(request.record_type, str) and request.record_type in grain:
            grain = {request.record_type: grain[request.record_type]}
        count_unit = {"distinct": "distinct keys", "group": "group buckets",
                      "calendar": "calendar buckets", "discover": "fields"}.get(
                          request.operation if isinstance(request.operation, str) else "", "documents")
        return ReadResult(
            status, request.operation, request.dataset, contract.get("alias"), request.scope,
            contract.get("classification"), grain, count_unit, data, filters,
            status == "success" and data.get("next") is None and not data.get("window_exhausted"),
            {"alias": contract.get("alias"), "record_fields": contract.get("provenance_fields", ())},
            (monotonic() - started) * 1000, trace, budget.requests,
            warnings=("Select window exhausted; additional documents exist.",) if data.get("window_exhausted") else (),
            limitations=("Pages read the current alias view.",) if request.operation in ("select", "group", "distinct", "calendar") else (),
            error=error,
        )
