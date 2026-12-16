"""Service-authenticated MCP transport for registry-validated V1 reads."""
import asyncio
from dataclasses import asdict, fields
import hmac
import json
from time import monotonic
from typing import Any
from urllib.parse import urlsplit

from tools.analytical_access import AnalyticalAccess, ReadBudget, ReadRequest, ReadResult, validate_read_request
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapterError
from tools.analytics_engine.models import FilterCondition, FilterGroup, MetricSpec, SortSpec
from tools.conversation_semantics import PROTECTED_IDENTITY_FIELDS

TOOL_NAME = "nexusops_v1_read"
MAX_PAYLOAD = 32768
MAX_RESULT = 1048576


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

    if not isinstance(secret, str) or len(secret) < 32 or not secret.isascii() or any(c.isspace() for c in secret):
        raise ValueError("Configure a dedicated ASCII MCP service credential of at least 32 characters.")

    @server.tool(name=TOOL_NAME, description="Service-only registered Phase 3 read request.", structured_output=True)
    async def v1_read(payload: str, remaining: int, seconds: float, ctx: Context) -> dict[str, Any]:
        from starlette.concurrency import run_in_threadpool

        request = ctx.request_context.request
        presented = request.headers.get("authorization", "") if request is not None else ""
        if not hmac.compare_digest(presented.encode("utf-8"), ("Bearer " + secret).encode("ascii")):
            return {"transport_error": "forbidden"}
        if not 1 <= remaining <= 60 or not 0 < seconds <= 30:
            return {"transport_error": "invalid_budget"}
        try:
            read = parse_read_request(payload)
        except (ValueError, KeyError, TypeError, PermissionError):
            return {"transport_error": "invalid_request"}

        def execute():
            with access_factory() as access:
                result = asdict(access.execute(read, budget=RemoteBudget(remaining, seconds)))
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

    async def call(self, payload, remaining, seconds):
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
                        answer = await session.call_tool(TOOL_NAME, {"payload": payload, "remaining": remaining,
                                                                    "seconds": seconds})
                        if answer.is_error or not isinstance(answer.structured_content, dict):
                            raise RuntimeError("MCP returned no verified read.")
                        return answer.structured_content

    def _execute(self, request, budget, trace):
        started = monotonic()
        remaining = 60 - budget.requests
        seconds = min(30, budget.deadline - started)
        fallback = dict(operation=request.operation, dataset=request.dataset, scope=request.scope,
                        source=None, classification=request.classification, grain={}, count_unit="documents",
                        data={}, filters=(), complete=False, provenance={}, duration_ms=0, trace_id=trace)
        if remaining <= 0 or seconds <= 0:
            return ReadResult(status="failed", requests=budget.requests, error={"code": "budget"}, **fallback)
        try:
            payload = json.dumps(asdict(request), ensure_ascii=False)
            local = parse_read_request(payload)
        except (ValueError, KeyError, TypeError, PermissionError):
            return ReadResult(status="invalid", requests=budget.requests, error={"code": "invalid_request"}, **fallback)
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
            return ReadResult(**(remote | {"trace_id": trace, "requests": budget.requests}))
        except Exception:
            # Unknown transport outcomes cannot safely restore the remaining budget.
            budget.requests = 60
            return ReadResult(status="unavailable", requests=budget.requests, error={"code": "mcp_transport"}, **fallback)
