"""Service-only adapter for the existing V1 semantic controllers."""
from dataclasses import asdict
from datetime import date
from collections.abc import Mapping
import hmac
import json
from typing import Any
from uuid import uuid4

from tools.agent.semantic_execution import SemanticExecution
from tools.agent.v1_mcp_access import MAX_PAYLOAD, MAX_RESULT, RemoteBudget, parse_read_request
from tools.analytical_access import AnalyticalAccess
from tools.analytics_engine.models import FilterCondition, FilterOperator
from tools.computational_engine.skill_ids import canonical
from tools.conversation_semantics import GroundedEntity, Period, SemanticRequest, ValidatedGoal
from tools.dataset_registry import get_operational_contract
from tools.metric_registry import get_metric
from tools.relationship_access import RelationshipAccess, RelationshipRequest
from tools.semantic_relationships import get_relationship


def _wire_value(value):
    """Keep tuple-keyed controller evidence lossless on the JSON boundary."""
    if isinstance(value, Mapping):
        if any(isinstance(key, tuple) for key in value):
            return [{"key": _wire_value(key), "value": _wire_value(item)}
                    for key, item in value.items()]
        return {key: _wire_value(item) for key, item in value.items()}
    if isinstance(value, (tuple, list)):
        return [_wire_value(item) for item in value]
    return value


def _compact_metric_evidence(value):
    """Keep controller provenance without returning entire intermediate joins."""
    if isinstance(value, dict):
        if value.get("operation") == "relationship" and "trace_id" in value:
            data = value.get("data", {})
            return {**{key: item for key, item in value.items() if key != "data"},
                    "data": {key: data[key] for key in ("total_documents", "next") if key in data}}
        return {key: _compact_metric_evidence(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_compact_metric_evidence(item) for item in value]
    return value


def controller_request(payload):
    if not isinstance(payload, str) or len(payload.encode("utf-8")) > MAX_PAYLOAD:
        raise ValueError("Invalid controller payload.")
    value = json.loads(payload)
    if not isinstance(value, dict) or set(value) != {"operation", "id", "version", "read", "periods"}:
        raise ValueError("Invalid controller request shape.")
    operation = value["operation"]
    if operation not in ("metric", "relationship"):
        raise ValueError("Unsupported controller operation.")
    read = parse_read_request(json.dumps(value["read"]))
    if (read.scope != "operational" or read.classification is not None
            or read.operation != "count" or read.record_type or read.fields or read.keys
            or read.sort or read.metrics or read.facets or read.calendar
            or read.after is not None or read.offset or not 1 <= read.limit <= 50):
        raise ValueError("Unsupported controller anchor.")

    identifier = value["id"]
    version = value["version"]
    windows = value["periods"]
    if not isinstance(windows, list) or len(windows) > 2:
        raise ValueError("Invalid controller periods.")
    periods = []
    for window in windows:
        if not isinstance(window, list) or len(window) != 2:
            raise ValueError("Invalid period.")
        start, end = [date.fromisoformat(d) if d is not None else None for d in window]
        if end is None or start is not None and start >= end:
            raise ValueError("Invalid period bounds.")
        periods.append(Period(start, end))

    if operation == "relationship" and version is not None:
        if (not isinstance(identifier, str) or not identifier
                or not isinstance(version, str) or not version or periods
                or not isinstance(read.dataset, str) or not read.dataset
                or identifier in {"course_witness", "witness_market_skill"}):
            raise ValueError("Invalid versioned relationship request.")
        return RelationshipRequest(
            identifier, filters=read.filters, limit=read.limit,
            expected_version=version, anchor_dataset=read.dataset,
        )

    request_id = uuid4().hex
    entities = []
    for condition in read.filters:
        if (not isinstance(condition, FilterCondition) or condition.operator != FilterOperator.EQ
                or condition.field not in {"skills", "skill_id", "program_id", "course_id"}):
            continue
        token = condition.value
        if not isinstance(token, str) or not token or len(token) > 256 or token != token.strip():
            raise ValueError("Invalid structured identifier.")
        if condition.field in {"skills", "skill_id"} and canonical(token) != token:
            raise ValueError("Use a canonical skill identifier.")
        # Structured callers supply exact registered-field values. This marker
        # identifies the validated input, rather than inventing a grounding read.
        entities.append(GroundedEntity(token, token, read.dataset, condition.field, request_id))

    params = {}
    if operation == "metric":
        if not isinstance(version, str) or not version:
            raise ValueError("A metric version is required.")
        metric = get_metric(identifier, version)
        if metric.scope != "operational":
            raise ValueError("Reference controllers are outside this interface.")
        params.update(metrics=((identifier, version),), metric_inputs=metric.required_fields)
    else:
        if version is not None or identifier not in {"course_witness", "witness_market_skill"}:
            raise ValueError("Unsupported public relationship.")
        relationship = get_relationship(identifier)
        params.update(relationship=identifier, relationship_keys=tuple(
            (endpoint.dataset, endpoint.fields) for endpoint in (relationship.left, relationship.right)))
    goal = ValidatedGoal("analysis", operation, read.dataset,
                         get_operational_contract(read.dataset)["classification"],
                         read=read, entities=tuple(entities), periods=tuple(periods),
                         status="deferred", **params)
    return SemanticRequest("1.0", "structured-service", request_id, "en", ("analysis",),
                           "deferred", read.scope, read.dataset, (), (), (), (), (), (),
                           resolved_goals=(goal,))


def register_v1_controller(server, secret, *, access_factory=AnalyticalAccess):
    from mcp.server.mcpserver.context import Context

    @server.tool(name="nexusops_v1_controller", description="Service-only registered V1 metric or public relationship.", structured_output=True)
    async def controller(payload: str, ctx: Context, remaining: int = 60, seconds: float = 30) -> dict[str, Any]:
        from starlette.concurrency import run_in_threadpool

        request = ctx.request_context.request
        authorization = request.headers.get("authorization", "") if request is not None else ""
        if not hmac.compare_digest(authorization.encode(), ("Bearer " + secret).encode()):
            return {"transport_error": "forbidden"}
        if not 1 <= remaining <= 60 or not 0 < seconds <= 30:
            return {"transport_error": "invalid_budget"}
        try:
            semantic = controller_request(payload)
        except (ValueError, KeyError, TypeError, PermissionError, OverflowError):
            return {"transport_error": "invalid_request"}

        def execute():
            with access_factory() as access:
                budget = RemoteBudget(remaining, seconds)
                if isinstance(semantic, RelationshipRequest):
                    outcome = RelationshipAccess(access).execute(semantic, budget=budget)
                else:
                    outcome = SemanticExecution(access).execute(semantic, budget=budget)
                raw = asdict(outcome)
                if not isinstance(semantic, RelationshipRequest):
                    raw = _compact_metric_evidence(raw)
                result = _wire_value(raw)
            if not isinstance(result, dict):
                return {"transport_error": "invalid_result"}
            if len(json.dumps(result, ensure_ascii=False, default=str).encode()) > MAX_RESULT:
                return {"transport_error": "result_size"}
            return result

        return await run_in_threadpool(execute)
