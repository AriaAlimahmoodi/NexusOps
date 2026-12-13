"""Run a fixture-only native tool loop through the existing conversation session."""
import argparse
from dataclasses import asdict, replace
from datetime import datetime, timezone
import json
from pathlib import Path
import time

from scripts.phase4a_model_evaluation import RuntimeGateway
from scripts.phase4r_b_semantic_compare import FixtureAccess, _goal_view
from scripts.resume_phase4a import exclusive_run
from tools.agent.conversation_session import ConversationSession
from tools.agent.llm_settings import LLMSettings, GROQ_OPENAI_BASE_URL, load_v1_fallback_settings
from tools.agent.model_quota import QuotaSchedule
from tools.conversation import Conversation
from tools.conversation_gateway import ModelGateway, ModelRateLimitError

READ_OPS = ("count", "select", "group", "rank", "relationship", "compare")
MAX_GOALS = 4


class BoundedFixtureAccess(FixtureAccess):
    """Fixed synthetic evidence with a turn-wide cap across tool batches."""

    def __init__(self):
        self.requests = 0

    def execute(self, request, *, budget=None):
        from tools.analytical_access import MAX_REQUESTS

        if self.requests >= MAX_REQUESTS:
            raise ValueError("Fixture request budget exhausted.")
        self.requests += 1
        result = super().execute(request, budget=budget)
        if request.operation == "counts":
            result = replace(result, data={
                "total_documents": 1,
                "counts": {name: 1 for name, _ in request.facets},
            })
        return result


def functions(schema):
    goal = schema["properties"]["goals"]["items"]
    properties = goal["properties"]
    tools = []
    for name, operations in (("read_data", READ_OPS), ("compute_metric", ("metric",)),
                             ("retrieve_evidence", ("retrieve",))):
        common = ("dataset", "scope", "goal_span", "source", "scope_span", "classification",
                  "classification_span", "filters", "logic", "date_field", "date_span")
        specific = {
            "read_data": ("fields", "keys", "sort", "order", "limit", "limit_span",
                          "relationship", "continuation", "format", "rank_by"),
            "compute_metric": ("metric",),
            "retrieve_evidence": ("limit", "limit_span"),
        }
        allowed = {key: value for key, value in properties.items() if key in common + specific[name]}
        for key in ("fields", "keys"):
            if key in allowed:
                allowed[key] = {"type": "array", "items": {"type": "string"}, "maxItems": 8}
        for key in ("sort", "date_field"):
            if key in allowed:
                allowed[key] = {"type": "string"}
        if "filters" in allowed:
            filter_properties = allowed["filters"]["items"]["properties"]
            allowed["filters"] = {**allowed["filters"], "items": {
                **allowed["filters"]["items"], "properties": {
                    **filter_properties, "field": {"type": "string"}}}}
        if name == "read_data":
            allowed["operation"] = {"type": "string", "enum": list(operations)}
        required = [key for key in goal["required"] if key in allowed]
        if name == "compute_metric":
            required.append("metric")
        tools.append({"type": "function", "function": {"name": name,
            "description": {
                "read_data": "Count documents, list fields, group, rank or relate registered data. Use this for ordinary totals.",
                "compute_metric": "Compute one requested registered indicator, such as a share or rate. Put skill constraints in filters on skills and quote the original wording.",
                "retrieve_evidence": "Retrieve registered evidence for an objective.",
            }[name], "parameters": {key: value for key, value in {**goal, "properties": allowed, "required": required}.items()
                           if key != "dependentRequired" or "limit" in allowed}}})
    return tools


def call_key(call):
    function = call["function"]
    args = function["arguments"]
    if isinstance(args, str):
        args = json.loads(args)
    return json.dumps([function["name"], args], sort_keys=True)


def proposal(message):
    calls = message.get("tool_calls") or []
    if len(calls) > MAX_GOALS:
        raise ValueError("Exceeded tool call budget.")
    goals = []
    for call in calls:
        function = call["function"]
        args = function["arguments"]
        args = json.loads(args) if isinstance(args, str) else args
        operations = {"read_data": READ_OPS, "compute_metric": ("metric",),
                      "retrieve_evidence": ("retrieve",)}
        choices = operations.get(function["name"], ())
        if isinstance(args, dict) and len(choices) == 1 and "operation" not in args:
            args = {**args, "operation": choices[0]}
        if not isinstance(args, dict) or args.get("operation") not in choices:
            raise ValueError("Tool and operation disagree.")
        if args in goals:
            raise ValueError("Duplicate tool objective.")
        goals.append(args)
    content = message.get("content") or ""
    if not calls:
        # The provider may return ordinary prose for dialogue. A structured
        # dialogue envelope preserves explicit clarification and refusal labels.
        try:
            dialogue = json.loads(content)
            acts = dialogue["dialogue_acts"]
            reply = dialogue["reply"]
        except (ValueError, KeyError, TypeError):
            acts, reply = ["general"], content or None
    else:
        acts, reply = [], None
    return {"goals": goals, "dialogue_acts": acts, "reply": reply}


class Capture:
    def __init__(self, gateway, compact):
        self.gateway, self.compact = gateway, compact
        self.attempts = []
        self.pending = None
        self.original_payload = None
        self.latest = None

    def send(self, url, payload, *, metered_by_classifier):
        gateway = self.gateway
        started = time.monotonic()
        row = {"provider": gateway.settings.provider, "model": gateway.settings.model,
               "cooldown_seconds": gateway.retry_after_seconds,
               "tool_results": [item for item in payload["messages"] if item["role"] == "tool"]}
        self.attempts.append(row)
        try:
            deadline = time.monotonic() + 60
            while gateway.retry_after_seconds > 0:
                delay = gateway.retry_after_seconds
                if time.monotonic() + delay > deadline:
                    raise ModelRateLimitError(delay)
                time.sleep(min(delay, 30))
            row["http_attempted"] = True
            raw = self.transport(url, payload)
            result = json.loads(raw)
            row["actual_model"] = result.get("model")
            usage = result.get("usage") or {}
            row["input_tokens"] = usage.get("prompt_tokens", result.get("prompt_eval_count", 0))
            row["output_tokens"] = usage.get("completion_tokens", result.get("eval_count", 0))
            if gateway.quota and not metered_by_classifier:
                gateway.quota.observe(gateway.quota_headers, used_tokens=row["input_tokens"] + row["output_tokens"])
            if row["actual_model"] != row["model"]:
                raise ValueError("Unexpected provider model identity.")
            message = result["message"] if self.native else result["choices"][0]["message"]
            message.pop("thinking", None)
            message.pop("reasoning", None)
            row["response"] = message
            return result, message
        except Exception as exc:
            row.update(error=type(exc).__name__, detail=str(exc),
                       retry_after=getattr(exc, "retry_after", None))
            if isinstance(exc, ModelRateLimitError) and gateway.quota and not metered_by_classifier:
                gateway.quota.observe(gateway.quota_headers, limited=True, retry_after=exc.retry_after,
                                      dimension=gateway.quota_dimension)
            raise
        finally:
            row.update(http_status=getattr(gateway, "last_http_status", None) if row.get("http_attempted") else None,
                       quota_headers=gateway.quota_headers,
                       elapsed_ms=round((time.monotonic() - started) * 1000, 1))

    def classify_transport(self, url, payload):
        self.native = "format" in payload
        self.url = url
        self.original_payload = payload
        if not self.compact:
            result, _ = self.send(url, payload, metered_by_classifier=True)
            return json.dumps(result).encode()
        revised = dict(payload)
        schema = revised.pop("format") if self.native else revised.pop("response_format")["json_schema"]["schema"]
        revised["tools"] = functions(schema)
        system, user = payload["messages"]
        prompt = (
            "For analytical requests use the listed tools. Call one tool per objective. "
            "Copy goal_span and filter evidence from the user. For exclusions include the "
            "exclusion phrase in the evidence. Use operational scope unless reference data "
            "is explicitly requested. Use published_at for publication dates. "
            "If a request is ambiguous, unsupported, or social, reply without tools using "
            "a JSON object with dialogue_acts and reply."
        )
        from tools.dataset_registry import get_operational_contract, operational_dataset_ids

        operational = {name: get_operational_contract(name)["description"]
                       for name in operational_dataset_ids()}
        prompt += (" Use an operational dataset ID from this catalog for operational scope. "
                   "Other dataset IDs are reference-only. "
                   + json.dumps(operational, ensure_ascii=False, separators=(",", ":")))
        if "Prior query shape: " in system["content"]:
            prior = system["content"].split("Prior query shape: ", 1)[1]
            context, _ = json.JSONDecoder().raw_decode(prior)
            prompt += (" For a refinement use continuation=refine and propose only changed "
                       "filters. Previous verified query: " + json.dumps(context))
        revised["messages"] = [{**system, "content": prompt}, user]
        self.tool_payload = revised
        result, message = self.send(url, revised, metered_by_classifier=True)
        self.latest = message
        return self.normalized(result, message)

    def normalized(self, result, message):
        normalized = {"content": json.dumps(proposal(message), ensure_ascii=False)}
        if self.native:
            return json.dumps({**result, "message": normalized}).encode()
        return json.dumps({**result, "choices": [{**result["choices"][0], "message": normalized}]}).encode()

    def reply(self, session, text):
        if self.pending is not None:
            from scripts.phase4r_d_score import Replay

            replay = Replay(self.gateway.settings)
            replay.response, self.pending = self.pending, None
            session.conversation.gateway = replay
            try:
                return session.respond(text)
            finally:
                session.conversation.gateway = self.gateway
        self.gateway._send = self.classify_transport
        try:
            return session.respond(text)
        finally:
            self.gateway._send = self.transport

    def run(self, session, text):
        self.latest = None
        reply = self.reply(session, text)
        rounds = [reply]
        if not self.compact or not self.latest or not self.latest.get("tool_calls"):
            return rounds, None
        messages = list(self.tool_payload["messages"])
        current = self.latest
        remaining = MAX_GOALS
        seen = set()
        for _ in range(MAX_GOALS):
            calls = current.get("tool_calls") or []
            if not calls:
                return rounds, current.get("content")
            keys = [call_key(call) for call in calls]
            if len(calls) > remaining or len(set(keys)) != len(keys) or seen.intersection(keys):
                return rounds, None
            seen.update(keys)
            remaining -= len(calls)
            messages.append(current)
            for index, call in enumerate(calls):
                steps = reply.execution.steps if reply.execution else ()
                read = next((step.read for step in steps if step.goal_position == index), None)
                data = {"status": reply.turn.status} if read is None else asdict(read)
                identity = {"tool_name": call["function"]["name"]} if self.native else {"tool_call_id": call["id"]}
                messages.append({"role": "tool", **identity, "content": json.dumps(data, default=str)})
            payload = {**self.tool_payload, "messages": messages}
            if remaining == 0:
                payload.pop("tools")
            result, current = self.send(self.url, payload, metered_by_classifier=False)
            if not current.get("tool_calls"):
                return rounds, current.get("content")
            if len(current["tool_calls"]) > remaining:
                return rounds, None
            # Reuse the same classifier validation for each proposed next batch.
            next_keys = [call_key(call) for call in current["tool_calls"]]
            if len(set(next_keys)) != len(next_keys) or seen.intersection(next_keys):
                return rounds, None
            self.pending = json.loads(self.normalized(result, current))
            # The live transport already accounted for this response.
            self.pending.pop("usage", None)
            self.pending.pop("prompt_eval_count", None)
            self.pending.pop("eval_count", None)
            reply = self.reply(session, text)
            rounds.append(reply)
        return rounds, None


def gateway_for(provider):
    if provider == "groq":
        return RuntimeGateway(LLMSettings("groq", GROQ_OPENAI_BASE_URL, "qwen/qwen3.8-27b", "", 40),
                              quota=QuotaSchedule(Path("reports/phase4-hybrid/groq-phase4-quota.json")))
    settings = load_v1_fallback_settings()
    if settings.model != "qwen3:8b":
        raise ValueError("Approved Ollama model required.")
    return ModelGateway(settings)


def evaluate(provider, output, arm=None, case_ids=None):
    gateway = gateway_for(provider)
    fixture = json.loads(Path("tests/phase4r_f_executable.json").read_text(encoding="utf-8"))
    rows = json.loads(output.read_text(encoding="utf-8")) if output.exists() else []
    for case in fixture:
        if case_ids and case["id"] not in case_ids:
            continue
        for compact in ((False, True) if arm is None else (arm == "compact",)):
            if any(row["id"] == case["id"] and row["compact"] == compact and not row["blocked"] for row in rows):
                continue
            while gateway.retry_after_seconds:
                print("Cooldown", round(gateway.retry_after_seconds, 1), flush=True)
                time.sleep(min(gateway.retry_after_seconds, 30))
                if gateway.retry_after_seconds > 120:
                    return
            capture = Capture(gateway, compact)
            capture.transport = gateway._send
            session = ConversationSession(Conversation(gateway, BoundedFixtureAccess()))
            if case.get("seed"):
                from scripts.phase4r_d_score import Replay, seeded_session

                session = seeded_session(Replay(load_v1_fallback_settings()), case["seed"])
                session.conversation.gateway = gateway
                session.conversation.access = BoundedFixtureAccess()
            row = {"id": case["id"], "compact": compact, "utc": datetime.now(timezone.utc).isoformat(),
                   "provider": provider, "attempts": capture.attempts, "expected": case,
                   "blocked": False, "passed": False}
            try:
                replies, final = capture.run(session, case["text"])
                turn = replies[0].turn
                goals = [goal for reply in replies for goal in
                         (reply.turn.semantic.resolved_goals if reply.turn.semantic else ())]
                observed = _goal_view(goals, full=False)
                row.update(status=turn.status, goals=observed, final=final,
                           executions=[asdict(reply.execution) if reply.execution else None for reply in replies])
                row["blocked"] = turn.status == "infrastructure_failure"
                row["validation"] = gateway.last_semantic_diagnostics
                row["passed"] = (not row["blocked"] and len(observed) == len(case["goals"]) and
                    all(all(actual.get(key) == value for key, value in expected.items())
                        for actual, expected in zip(observed, case["goals"])) and
                    (not case.get("status") or turn.status == case["status"]))
                if observed and compact:
                    row["result_handoff"] = any(attempt.get("tool_results") for attempt in capture.attempts)
                    row["passed"] = row["passed"] and all(
                        reply.execution and reply.execution.complete for reply in replies
                    ) and bool(final and row["result_handoff"])
                elif observed:
                    row["passed"] = row["passed"] and all(
                        reply.execution and reply.execution.complete for reply in replies
                    )
            except (RuntimeError, ValueError, KeyError, TypeError) as exc:
                row.update(error=type(exc).__name__, detail=str(exc),
                           blocked=isinstance(exc, (RuntimeError, ModelRateLimitError)))
            payload = getattr(capture, "tool_payload", capture.original_payload) or {}
            row["tool_count"] = len(payload.get("tools", []))
            row["schema_bytes"] = len(json.dumps(payload.get("tools") or payload.get("format") or payload.get("response_format")))
            rows.append(row)
            scratch = output.with_suffix(".tmp")
            scratch.write_text(json.dumps(rows, ensure_ascii=False, indent=2, default=str)+"\n", encoding="utf-8")
            scratch.replace(output)
            print(provider, case["id"], compact, row.get("status"), row["passed"], row.get("error"), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("groq", "ollama"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--arm", choices=("baseline", "compact"))
    parser.add_argument("--case", action="append")
    args = parser.parse_args()
    if args.provider == "groq":
        with exclusive_run(Path("reports/phase4-hybrid/groq-phase4.lock")):
            evaluate(args.provider, args.output, args.arm, args.case)
    else:
        evaluate(args.provider, args.output, args.arm, args.case)
