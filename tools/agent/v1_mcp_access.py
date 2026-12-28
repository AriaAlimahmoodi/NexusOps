"""Service-authenticated MCP transport for registry-validated V1 reads."""
import asyncio
from dataclasses import asdict, fields, replace
import hmac
import json
import os
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from tools.analytical_access import AnalyticalAccess, ReadBudget, ReadRequest, ReadResult, validate_read_request
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapterError
from tools.analytics_engine.models import FilterCondition, FilterGroup, MetricSpec, SortSpec
from tools.conversation_semantics import PROTECTED_IDENTITY_FIELDS

TOOL_NAME = "nexusops_v1_read"
MAX_PAYLOAD = 32768
MAX_RESULT = 1048576
SERVICE_TOKEN_ENV = "NEXUSOPS_V1_MCP_SERVICE_TOKEN"
SERVICE_TOKEN_FILE_ENV = "NEXUSOPS_V1_MCP_SERVICE_TOKEN_FILE"


def load_v1_mcp_service_token(environ=None) -> str | None:
    """Load the dedicated service token, preferring a fail-closed secret file.

    A direct environment value remains supported for compatibility, but the
    runtime Compose path uses the read-only file mount. Ambiguous dual
    configuration and malformed/missing configured files fail startup.
    """
    environ = os.environ if environ is None else environ
    direct = environ.get(SERVICE_TOKEN_ENV, "")
    file_name = environ.get(SERVICE_TOKEN_FILE_ENV, "")
    if direct and file_name:
        raise ValueError("Configure the MCP service token through one secret source only.")
    if file_name:
        path = Path(file_name)
        try:
            if not path.is_file():
                raise OSError("not a regular file")
            raw = path.read_bytes()
            token = raw.decode("ascii")
        except (OSError, UnicodeError):
            raise ValueError("The configured MCP service-token file is unavailable or invalid.") from None
        if not token or len(token) < 32 or any(char.isspace() for char in token):
            raise ValueError("The configured MCP service-token file is unavailable or invalid.")
        return token
    if direct:
        if len(direct) < 32 or not direct.isascii() or any(char.isspace() for char in direct):
            raise ValueError("The configured MCP service token is invalid.")
        return direct
    return None


def parse_read_request(payload: str) -> ReadRequest:
    if len(payload.encode("utf-8")) > MAX_PAYLOAD:
        raise ValueError("Read request is too large.")
    value = json.loads(payload)
    if not isinstance(value, dict) or set(value) != {item.name for item in fields(ReadRequest)}:
        raise ValueError("Invalid read request shape.")

    def filter_node(item, depth=0):
        if not isinstance(item, dict) or depth > 3:
            raise ValueError("Invalid filter.")
        if "conditions" in item:
            children = item["conditions"]
            if not isinstance(children, list) or not 1 <= len(children) <= 32:
                raise ValueError("Invalid filter group.")
            for child in children:
                filter_node(child, depth + 1)
            return FilterGroup.from_dict(item)
        condition = FilterCondition.from_dict(item)
        if condition.field in PROTECTED_IDENTITY_FIELDS:
            raise PermissionError("Protected field is unavailable through this transport.")
        return condition

    value["filters"] = tuple(filter_node(item) for item in value["filters"])
    value["sort"] = tuple(SortSpec.from_dict(item) for item in value["sort"])
    value["metrics"] = tuple(MetricSpec.from_dict(item) for item in value["metrics"])
    facets = []
    for label, item in value["facets"]:
        parsed = filter_node(item)
        if not isinstance(parsed, FilterCondition):
            raise ValueError("A facet requires one filter condition.")
        facets.append((label, parsed))
    value["facets"] = tuple(facets)
    for name in ("fields", "keys", "calendar", "after"):
        if value[name] is not None:
            value[name] = tuple(value[name])
    request = ReadRequest(**value)
    selected = {*request.fields, *request.keys, *(s.field for s in request.sort),
                *(m.field for m in request.metrics)}
    if request.calendar:
        selected.add(request.calendar[0])
    if selected & PROTECTED_IDENTITY_FIELDS:
        raise PermissionError("Protected field is unavailable through this transport.")
    validate_read_request(request)
    return request


def parse_retrieval_request(payload: str):
    """Parse the explicit lexical-retrieval variant carried by the same MCP tool."""
    from dataclasses import fields as dataclass_fields
    from tools.retrieval_contract import RetrievalRequest, prepare_retrieval

    if len(payload.encode("utf-8")) > MAX_PAYLOAD:
        raise ValueError("Read request is too large.")
    value = json.loads(payload)
    expected = {item.name for item in dataclass_fields(RetrievalRequest)} | {"kind"}
    if not isinstance(value, dict) or set(value) != expected or value.get("kind") != "retrieval":
        raise ValueError("Invalid retrieval request shape.")

    def filter_node(item, depth=0):
        if not isinstance(item, dict) or depth > 3:
            raise ValueError("Invalid filter.")
        if "conditions" in item:
            children = item["conditions"]
            if not isinstance(children, list) or not 1 <= len(children) <= 32:
                raise ValueError("Invalid filter group.")
            for child in children:
                filter_node(child, depth + 1)
            return FilterGroup.from_dict(item)
        condition = FilterCondition.from_dict(item)
        if condition.field in PROTECTED_IDENTITY_FIELDS:
            raise PermissionError("Protected field is unavailable through this transport.")
        return condition

    value.pop("kind")
    if not isinstance(value["filters"], list) or not isinstance(value["fields"], list):
        raise ValueError("Retrieval filters and fields must be arrays.")
    value["filters"] = tuple(filter_node(item) for item in value["filters"])
    value["fields"] = tuple(value["fields"])
    request = RetrievalRequest(**value)
    prepare_retrieval(request)
    return request


class RemoteBudget(ReadBudget):
    def __init__(self, limit, seconds):
        super().__init__(deadline=monotonic() + seconds)
        self.limit = limit

    def next_timeout(self):
        if self.requests >= self.limit:
            raise ElasticsearchAdapterError("Shared read budget exhausted.", details={"code": "budget"})
        return super().next_timeout()


def register_v1_read(server, secret, *, access_factory=AnalyticalAccess):
    """Register only on explicitly configured MCP instances."""
    from mcp.server.mcpserver.context import Context
    from tools.retrieval_contract import RetrievalRequest

    if not isinstance(secret, str) or len(secret) < 32 or not secret.isascii() or any(c.isspace() for c in secret):
        raise ValueError("Configure a dedicated ASCII MCP service credential of at least 32 characters.")

    @server.tool(name=TOOL_NAME,
                 description="Service-only registered V1 typed read or bounded evidence retrieval request.",
                 structured_output=True)
    async def v1_read(payload: str, remaining: int, seconds: float, ctx: Context) -> dict[str, Any]:
        from starlette.concurrency import run_in_threadpool

        request = ctx.request_context.request
        presented = request.headers.get("authorization", "") if request is not None else ""
        if not hmac.compare_digest(presented.encode("utf-8"), ("Bearer " + secret).encode("ascii")):
            return {"transport_error": "forbidden"}
        if not 1 <= remaining <= 60 or not 0 < seconds <= 30:
            return {"transport_error": "invalid_budget"}
        try:
            raw = json.loads(payload)
            request = (parse_retrieval_request(payload)
                       if isinstance(raw, dict) and raw.get("kind") == "retrieval"
                       else parse_read_request(payload))
        except (ValueError, KeyError, TypeError, PermissionError):
            return {"transport_error": "invalid_request"}

        def execute():
            with access_factory() as access:
                budget = RemoteBudget(remaining, seconds)
                result = asdict(access.retrieve(request, budget=budget)
                                if isinstance(request, RetrievalRequest)
                                else access.execute(request, budget=budget))
            if len(json.dumps(result, ensure_ascii=False).encode("utf-8")) > MAX_RESULT:
                return {"transport_error": "result_size"}
            return result

        return await run_in_threadpool(execute)

    return v1_read


class MCPAnalyticalAccess(AnalyticalAccess):
    """Keep the conversation planner and relationship engine above the MCP boundary."""
    def __init__(self, endpoint, secret, *, transport=None, ca_file=None):
        parsed = urlsplit(endpoint)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or
                parsed.password or parsed.path != "/mcp" or parsed.query or parsed.fragment):
            raise ValueError("Configure a trusted MCP /mcp endpoint.")
        if parsed.scheme == "http" and parsed.hostname not in {"localhost", "127.0.0.1", "::1"}:
            raise ValueError("Non-loopback MCP transport requires HTTPS.")
        if not secret or len(secret) < 32 or not secret.isascii() or any(c.isspace() for c in secret):
            raise ValueError("Configure the MCP service credential.")
        self.endpoint = endpoint
        self.secret = secret
        self.transport = transport
        self.verify = True
        if ca_file:
            import ssl
            self.verify = ssl.create_default_context(cafile=ca_file)
        self._client = None

    async def call(self, payload, remaining, seconds, *, tool_name=TOOL_NAME):
        import httpx2
        from mcp import ClientSession
        from mcp.client.streamable_http import streamable_http_client

        async with asyncio.timeout(seconds):
            async with httpx2.AsyncClient(headers={"Authorization": "Bearer " + self.secret},
                                          timeout=seconds, trust_env=False, transport=self.transport,
                                          verify=self.verify) as client:
                async with streamable_http_client(self.endpoint, http_client=client) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        arguments = {"payload": payload, "remaining": remaining, "seconds": seconds}
                        answer = await session.call_tool(tool_name, arguments)
                        if answer.is_error or not isinstance(answer.structured_content, dict):
                            raise RuntimeError("MCP returned no verified read.")
                        return answer.structured_content

    def execute_registered_metric(self, key, read, periods, budget):
        """Run registered metric code at the authenticated MCP controller boundary."""
        from tools.dataset_registry import get_operational_alias, get_operational_contract

        fallback = ReadResult(status="unavailable", operation="metric", dataset=read.dataset,
                              source=None, scope=read.scope, classification=None, grain={},
                              count_unit="documents", data={}, filters=(), complete=False,
                              provenance={}, duration_ms=0, trace_id=uuid4().hex,
                              requests=budget.requests, error={"code": "mcp_controller"})
        remaining = 60 - budget.requests
        seconds = min(30, budget.deadline - monotonic())
        if remaining <= 0 or seconds <= 0:
            return replace(fallback, error={"code": "budget"})
        try:
            payload = json.dumps({"operation": "metric", "id": key[0], "version": key[1],
                "read": asdict(read), "periods": [
                    [p.start.isoformat() if p.start else None, p.end_exclusive.isoformat() if p.end_exclusive else None]
                    for p in periods]}, ensure_ascii=False)
            remote = asyncio.run(self.call(payload, remaining, seconds, tool_name="nexusops_v1_controller"))
            steps = remote.get("steps")
            used = remote.get("requests")
            if (not isinstance(steps, list) or len(steps) != 1 or type(used) is not int
                    or not 0 <= used <= remaining or not isinstance(steps[0].get("read"), dict)):
                raise ValueError("Invalid controller response.")
            value = steps[0]["read"]
            if ((value.get("operation"), value.get("dataset"), value.get("scope"))
                    != ("metric", read.dataset, "operational")
                    or value.get("classification") != get_operational_contract(read.dataset)["classification"]
                    or value.get("source") != get_operational_alias(read.dataset)
                    or not isinstance(value.get("data"), dict)
                    or (value["data"].get("computation_id"), value["data"].get("metric_version")) != key):
                raise ValueError("Controller provenance mismatch.")
            budget.requests += used
            return ReadResult(**(value | {"requests": budget.requests}))
        except Exception:
            budget.requests = 60
            return replace(fallback, requests=budget.requests)

    def _execute(self, request, budget, trace):
        started = monotonic()
        remaining = 60 - budget.requests
        seconds = min(30, budget.deadline - started)
        fallback = ReadResult(status="failed", requests=budget.requests,
                        operation=request.operation, dataset=request.dataset, scope=request.scope,
                        source=None, classification=request.classification, grain={}, count_unit="documents",
                        data={}, filters=(), complete=False, provenance={}, duration_ms=0, trace_id=trace)
        if remaining <= 0 or seconds <= 0:
            return replace(fallback, error={"code": "budget"})
        try:
            payload = json.dumps(asdict(request), ensure_ascii=False)
            local = parse_read_request(payload)
        except (ValueError, KeyError, TypeError, PermissionError):
            return replace(fallback, status="invalid", error={"code": "invalid_request"})
        try:
            remote = asyncio.run(self.call(payload, remaining, seconds))
            if "transport_error" in remote:
                raise RuntimeError("MCP denied the read.")
            if (remote.get("operation"), remote.get("dataset"), remote.get("scope")) != (
                    local.operation, local.dataset, local.scope):
                raise ValueError("MCP response does not match the requested read.")
            if remote["status"] == "success":
                from tools.dataset_registry import get_operational_contract, resolve_scope
                expected_classification = (get_operational_contract(local.dataset)["classification"]
                                           if local.scope == "operational" else local.classification)
                targets = resolve_scope(local.scope, dataset_id=local.dataset, classification=local.classification)
                if remote["classification"] != expected_classification or remote["source"] not in targets:
                    raise ValueError("MCP response has different provenance.")
            requests = remote["requests"]
            if type(requests) is not int or not 0 <= requests <= remaining:
                raise ValueError("Unverified remote read count.")
            budget.requests += requests
            if remote["status"] == "success" and local.operation == "group":
                # JSON transports tuples as arrays. Restore the typed composite
                # keys expected by ranking and calculation consumers.
                data = remote.get("data")
                if not isinstance(data, dict) or not isinstance(data.get("buckets"), list):
                    raise ValueError("Invalid group response.")
                buckets = []
                for bucket in data["buckets"]:
                    key = bucket.get("key") if isinstance(bucket, dict) else None
                    if (not isinstance(key, (list, tuple)) or len(key) != len(local.keys)
                            or any(part is not None and type(part) not in {str, int, float, bool} for part in key)):
                        raise ValueError("Invalid composite group key.")
                    buckets.append({**bucket, "key": tuple(key)})
                remote = {**remote, "data": {**data, "buckets": buckets}}
            return ReadResult(**(remote | {"trace_id": trace, "requests": budget.requests}))
        except Exception:
            # Unknown transport outcomes cannot safely restore the remaining budget.
            budget.requests = 60
            return replace(fallback, status="unavailable", requests=budget.requests, error={"code": "mcp_transport"})

    def retrieve(self, request, *, budget=None, trace_id=None):
        """Build turn-local retrieval evidence from bounded typed MCP reads.

        MCP exposes bounded typed reads, including its explicit retrieval
        request variant. Lexical requests use that same authenticated tool and
        return a validated ReadResult; structured-filter requests use bounded
        selection plus before/after alias verification. The adapter never
        falls back to a direct Elasticsearch connection.
        """
        from hashlib import sha256
        from time import monotonic
        from tools.analytical_access import ReadBudget
        from tools.retrieval_contract import RetrievalRequest, prepare_retrieval
        from tools.retrieval_search import normalize_retrieval_result

        trace = trace_id or uuid4().hex
        shared_budget = budget if budget is not None else ReadBudget()
        started = monotonic()
        prepared = None
        try:
            if not isinstance(request, RetrievalRequest):
                raise ValueError("Provide a typed retrieval request.")
            prepared = prepare_retrieval(request)
            if prepared.text_query is not None:
                remaining = 60 - shared_budget.requests
                seconds = min(30, shared_budget.deadline - started)
                if remaining <= 0 or seconds <= 0:
                    return self._retrieval_failure("partial_retrieval", request, trace, shared_budget,
                                                   "budget", "budget", started=started,
                                                   prepared_request=prepared)
                payload = json.dumps({"kind": "retrieval", **asdict(request)},
                                     ensure_ascii=False, separators=(",", ":"))
                try:
                    remote = asyncio.run(self.call(payload, remaining, seconds))
                    if "transport_error" in remote:
                        raise RuntimeError("MCP denied the retrieval.")
                    if (remote.get("operation"), remote.get("dataset"), remote.get("scope")) != (
                            "retrieve", request.dataset, request.scope):
                        raise ValueError("MCP retrieval response does not match the request.")
                    if remote.get("source") != prepared.alias or remote.get("classification") != prepared.classification:
                        raise ValueError("MCP retrieval provenance differs from the registered source.")
                    used = remote.get("requests")
                    if type(used) is not int or not 0 <= used <= remaining:
                        raise ValueError("MCP returned an invalid retrieval budget.")
                    provenance = remote.get("provenance")
                    if not isinstance(provenance, dict):
                        raise ValueError("MCP returned invalid retrieval provenance.")
                    backings = provenance.get("verified_backings", ())
                    if not isinstance(backings, (list, tuple)) or any(
                            not isinstance(item, str) or not item or item == prepared.alias
                            or any(char.isspace() or char in "*,?" for char in item) for item in backings):
                        raise ValueError("MCP returned invalid verified alias targets.")
                    data = remote.get("data")
                    if not isinstance(data, dict) or not isinstance(data.get("records"), list):
                        raise ValueError("MCP returned invalid retrieval data.")
                    if len(data["records"]) > request.limit or any(
                            not isinstance(item, dict) or item.get("index") not in backings
                            for item in data["records"]):
                        raise ValueError("MCP returned records outside its verified bounded window.")
                    if remote.get("status") in {"success_bounded", "no_matches"} and not backings:
                        raise ValueError("MCP did not verify a physical alias target.")
                    shared_budget.requests += used
                    # MCP structured output uses JSON arrays for tuple fields.
                    # Restore the local ReadResult contract before the result is
                    # consumed by retrieval_context._read_rows, which compares
                    # these values to registry-derived tuples.
                    filters = remote.get("filters")
                    limitations = remote.get("limitations")
                    if not isinstance(filters, list) or not isinstance(limitations, list):
                        raise ValueError("MCP returned invalid retrieval sequence fields.")
                    provenance = dict(provenance)
                    for name in ("projected_fields", "verified_backings", "identity_fields"):
                        value = provenance.get(name)
                        if value is not None:
                            if not isinstance(value, list):
                                raise ValueError("MCP returned invalid retrieval provenance sequence.")
                            provenance[name] = tuple(value)
                    return ReadResult(**(remote | {
                        "trace_id": trace,
                        "requests": shared_budget.requests,
                        "filters": tuple(filters),
                        "limitations": tuple(limitations),
                        "provenance": provenance,
                    }))
                except ValueError as exc:
                    return self._retrieval_failure("partial_retrieval", request, trace, shared_budget, exc,
                                                   "invalid_response", started=started,
                                                   prepared_request=prepared)
                except Exception:
                    shared_budget.requests = 60
                    return self._retrieval_failure("backend_unavailable", request, trace, shared_budget,
                                                   "mcp_transport", "mcp_transport", started=started,
                                                   prepared_request=prepared)

            from tools.dataset_registry import get_operational_contract
            contract = get_operational_contract(request.dataset)
            identity_fields = tuple(contract.get("identity_fields", ()))
            if (not identity_fields or any(field not in prepared.selection.fields for field in identity_fields)
                    or any(field in PROTECTED_IDENTITY_FIELDS for field in identity_fields)):
                return self._retrieval_failure(
                    "backend_unavailable", request, trace, shared_budget, "identity_unavailable", "unsupported",
                    started=started, prepared_request=prepared,
                )

            discovery = ReadRequest(
                dataset=request.dataset, operation="discover", scope=request.scope,
                classification=request.classification,
            )
            before = self._execute(discovery, shared_budget, trace)
            target = before.data.get("target") if isinstance(before.data, dict) else None
            if (before.status != "success" or before.source != prepared.alias
                    or not isinstance(target, str) or not target or target == prepared.alias):
                code = (before.error or {}).get("code", "alias_binding")
                status = "unauthorized_scope" if code in {"authorization", "alias_binding"} else "backend_unavailable"
                return self._retrieval_failure(status, request, trace, shared_budget, code, code,
                                               started=started, prepared_request=prepared)

            selected = self._execute(prepared.selection, shared_budget, trace)
            after = self._execute(discovery, shared_budget, trace)
            after_target = after.data.get("target") if isinstance(after.data, dict) else None
            if (after.status != "success" or after.source != prepared.alias or after_target != target
                    or before.data.get("properties") != after.data.get("properties")):
                code = (after.error or {}).get("code", "alias_binding")
                status = ("unauthorized_scope" if code == "authorization" else "partial_retrieval")
                return self._retrieval_failure(status, request, trace, shared_budget, code, code,
                                               started=started, prepared_request=prepared)
            if selected.status != "success" or selected.source != prepared.alias:
                code = (selected.error or {}).get("code", "backend")
                status = ("unauthorized_scope" if code in {"authorization", "alias_binding"} else
                          "partial_retrieval" if code in {"partial", "timeout", "budget"} else
                          "backend_unavailable")
                return self._retrieval_failure(status, request, trace, shared_budget, code, code,
                                               started=started, prepared_request=prepared)

            rows = selected.data.get("records") if isinstance(selected.data, dict) else None
            total = selected.data.get("total_documents") if isinstance(selected.data, dict) else None
            if (not isinstance(rows, list) or type(total) is not int or total < len(rows)
                    or len(rows) > prepared.selection.limit
                    or (selected.complete and total != len(rows))):
                return self._retrieval_failure(
                    "partial_retrieval", request, trace, shared_budget, "invalid_response", "invalid_response",
                    started=started, prepared_request=prepared,
                )

            hits = []
            seen = set()
            for row in rows:
                if not isinstance(row, dict) or any(field not in row for field in identity_fields):
                    return self._retrieval_failure(
                        "partial_retrieval", request, trace, shared_budget, "missing_identity", "invalid_response",
                        started=started, prepared_request=prepared,
                    )
                identity = [row[field] for field in identity_fields]
                if any(value is None or value == "" for value in identity):
                    return self._retrieval_failure(
                        "partial_retrieval", request, trace, shared_budget, "missing_identity", "invalid_response",
                        started=started, prepared_request=prepared,
                    )
                identity_json = json.dumps(identity, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
                identifier = sha256(identity_json.encode("utf-8")).hexdigest()
                if identifier in seen:
                    return self._retrieval_failure(
                        "partial_retrieval", request, trace, shared_budget, "duplicate_identity", "invalid_response",
                        started=started, prepared_request=prepared,
                    )
                seen.add(identifier)
                hits.append({"_id": identifier, "_index": target, "_score": None, "_source": row})

            body = {
                "timed_out": False, "terminated_early": False,
                "_shards": {"total": 1, "successful": 1, "failed": 0},
                "hits": {"total": {"value": total, "relation": "eq"}, "hits": hits},
            }
            result = normalize_retrieval_result(
                prepared, body, trace_id=trace, duration_ms=(monotonic() - started) * 1000,
                requests=shared_budget.requests, verified_backings=frozenset({target}),
            )
            from dataclasses import replace
            return replace(result, provenance={
                **result.provenance, "verified_backings": (target,),
                "identity_fields": identity_fields, "identity_method": "registered_composite_sha256",
            }, limitations=tuple(dict.fromkeys((
                *result.limitations,
                "Evidence was selected by an explicit structured filter through the authenticated typed MCP reader.",
                "Physical alias target was verified before and after the bounded read.",
            ))))
        except ValueError as exc:
            return self._retrieval_failure("invalid_request", request, trace, shared_budget, exc,
                                           "invalid_request", started=started, prepared_request=prepared)
        except Exception:
            return self._retrieval_failure("backend_unavailable", request, trace, shared_budget,
                                           "mcp_retrieval", "backend", started=started,
                                           prepared_request=prepared)
