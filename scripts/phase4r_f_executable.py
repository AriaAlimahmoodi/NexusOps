"""Run a fixture-only native tool loop through the existing conversation session."""
from collections.abc import Callable
import argparse
from dataclasses import asdict, replace
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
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


class ToolProposalError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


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
    intents = schema["properties"]["dialogue_acts"]["items"].get("enum", [])
    tools.append({"type": "function", "function": {"name": "respond",
        "description": "Answer directly, ask for clarification, or abstain when no analytical read is needed. Application policy overrides the proposed act.",
        "parameters": {"type": "object", "properties": {
            "dialogue_act": {"type": "string", "enum": intents},
            "reply": {"type": "string", "maxLength": 4000}},
            "required": ["dialogue_act", "reply"], "additionalProperties": False}}})
    return tools


def call_key(call):
    function = call["function"]
    args = function["arguments"]
    if isinstance(args, str):
        args = json.loads(args)
    return json.dumps([function["name"], args], sort_keys=True)


def call_ids_valid(calls, native, seen=()):
    for call in calls:
        function = call.get("function") if isinstance(call, dict) else None
        if not isinstance(function, dict) or not isinstance(function.get("name"), str) or not function["name"]:
            return False
        arguments = function.get("arguments")
        if isinstance(arguments, str):
            try:
                arguments = json.loads(arguments)
            except ValueError:
                return False
        if not isinstance(arguments, dict):
            return False
    if native:
        return True
    identifiers = [call.get("id") for call in calls]
    return (all(isinstance(identifier, str) and identifier for identifier in identifiers) and
            len(set(identifiers)) == len(identifiers) and not set(identifiers).intersection(seen))


def proposal(message, dialogue_intents=None):
    calls = message.get("tool_calls") or []
    if len(calls) > MAX_GOALS:
        raise ToolProposalError("execution_budget_exceeded", "Exceeded tool call budget.")
    if calls and any(call.get("function", {}).get("name") == "respond" for call in calls):
        if len(calls) != 1:
            raise ToolProposalError("invalid_arguments", "A direct response cannot be combined with data objectives.")
        args = calls[0]["function"]["arguments"]
        args = json.loads(args) if isinstance(args, str) else args
        if not isinstance(args, dict):
            raise ToolProposalError("invalid_arguments", "Response arguments must be an object.")
        act, reply = args.get("dialogue_act"), args.get("reply")
        if (set(args) != {"dialogue_act", "reply"} or not isinstance(act, str) or
                (dialogue_intents is not None and act not in dialogue_intents) or
                not isinstance(reply, str) or len(reply) > 4000):
            raise ToolProposalError("invalid_arguments", "Invalid direct response arguments.")
        return {"goals": [], "dialogue_acts": [act], "reply": reply}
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
        if not isinstance(args, dict):
            raise ToolProposalError("invalid_arguments", "Tool arguments must be an object.")
        if not choices:
            raise ToolProposalError("unsupported_tool", "Tool is not registered.")
        if args.get("operation") not in choices:
            raise ToolProposalError("unsupported_operation", "Tool and operation disagree.")
        if args in goals:
            raise ToolProposalError("duplicate_objective", "Duplicate tool objective.")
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


def rejection_feedback(reply, diagnostics=None, proposal_error=None):
    """Return bounded, non-sensitive feedback the model can use to repair a proposal."""
    turn = reply.turn
    goals = turn.semantic.resolved_goals if turn.semantic else ()
    issues = [getattr(goal, "issue", None) for goal in goals]
    issues = [issue for issue in issues if issue]
    status = turn.status
    if proposal_error:
        code = proposal_error if proposal_error in {
            "execution_budget_exceeded", "invalid_arguments", "unsupported_tool",
            "unsupported_operation", "duplicate_objective"} else "invalid_tool_proposal"
    elif status in {"unauthorized", "forbidden"} or "unauthorized" in issues:
        code = "unauthorized_operation"
    elif status == "unsupported" or "unsupported_operation" in issues:
        code = "unsupported_operation"
    elif any(issue in {"metric_not_applicable", "relationship_not_applicable"} for issue in issues):
        code = "inapplicable_contract"
    elif any(issue in {"invalid_source_scope", "incompatible_dataset_scope"} for issue in issues):
        code = "invalid_source_scope"
    elif any(issue in {"missing_required_parameters", "incomplete_parameters"} for issue in issues):
        code = "missing_required_parameters"
    elif diagnostics:
        code = diagnostics.get("code", "invalid_arguments")
    else:
        code = "invalid_arguments"
    retryable = code not in {"unauthorized_operation", "unsupported_operation"}
    message = {
        "unauthorized_operation": "This operation was not authorized and was not executed. Do not retry it; explain the access boundary.",
        "unsupported_operation": "This operation is unsupported and was not executed. Explain the limitation without claiming a result.",
        "unsupported_tool": "This tool is unregistered and was not executed. Use only a listed tool or explain the limitation.",
        "duplicate_objective": "This objective duplicates an earlier tool call and was not executed. Preserve each distinct user objective once.",
        "execution_budget_exceeded": "The bounded request budget was exceeded. No additional operation may run; report the partial result or ask the user to narrow the request.",
        "inapplicable_contract": "The selected registered contract does not apply to this dataset or request. Nothing was executed; select an applicable contract or explain the limitation.",
        "invalid_source_scope": "The dataset, scope, or source evidence failed validation. Nothing was executed; correct it only from explicit user wording and the registered source scope.",
        "missing_required_parameters": "Required parameters are missing. Nothing was executed; ask a concise clarification if the user did not provide them.",
        "invalid_tool_proposal": "The tool name or arguments are invalid. Nothing was executed; use only the listed tool contract and correct the arguments.",
    }.get(code, "The proposal failed semantic validation and was not executed. Correct the invalid arguments without dropping any user objective or constraint.")
    safe_details = {}
    if diagnostics:
        for key in ("goal_index", "fields", "code"):
            value = diagnostics.get(key)
            if isinstance(value, (str, int, list)):
                safe_details[key] = value
    return {"status": "rejected", "error": {"code": code, "message": message,
            **({"details": safe_details} if safe_details else {})},
            "execution_performed": False, "retryable": retryable}


def goal_contract_matches(observed, expected):
    return (len(observed) == len(expected) and all(
        all(actual.get(key) == value for key, value in wanted.items())
        for actual, wanted in zip(observed, expected)
    ))


def expected_dialogue_status(expected, observed):
    # The frozen R-F label "dialogue" describes a dialogue act, while the
    # canonical Conversation API reports the outcome status "general".
    return observed == ("general" if expected == "dialogue" else expected)


def numeric_response_matches(answer, replies, user_text):
    if not isinstance(answer, str) or not answer:
        return None
    translate = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    token_re = r"(?<!\d)[0-9۰-۹٠-٩]+(?!\d)"
    answer_numbers = [int(value.translate(translate)) for value in re.findall(token_re, answer)]
    number_words = {
        "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
        "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
        "یک": 1, "یکی": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5,
        "شش": 6, "هفت": 7, "هشت": 8, "نه": 9, "ده": 10,
    }
    for word, value in number_words.items():
        if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", answer.casefold()):
            answer_numbers.append(value)
    question_numbers = {int(value.translate(translate)) for value in re.findall(token_re, user_text)}
    evidence_numbers = set()
    for reply in replies:
        if not reply.execution:
            continue
        for step in reply.execution.steps:
            data = step.read.data if step.read else {}
            total = data.get("total_documents") if isinstance(data, dict) else None
            if type(total) is int:
                evidence_numbers.add(total)
    if not evidence_numbers:
        return None
    return (evidence_numbers <= set(answer_numbers) and
            set(answer_numbers) <= evidence_numbers | question_numbers)


def rejection_counts(attempts):
    rejected = unauthorized = 0
    for attempt in attempts:
        for item in attempt.get("tool_results", []):
            try:
                result = json.loads(item.get("content", "{}"))
            except (TypeError, ValueError):
                continue
            error = result.get("error") or {}
            rejected += result.get("status") == "rejected"
            unauthorized += error.get("code") == "unauthorized_operation"
    return rejected, unauthorized


class Capture:
    transport: Callable[..., bytes]
    def __init__(self, gateway, compact):
        self.gateway, self.compact = gateway, compact
        self.attempts = []
        self.pending = None
        self.original_payload = None
        self.latest = None
        self.proposal_error = None
        self.dialogue_intents = ()
        self.final_validation = None

    def checked_final(self, answer, replies, user_text):
        has_verified_execution = any(reply.execution and reply.execution.complete for reply in replies)
        if not has_verified_execution:
            return answer
        valid = numeric_response_matches(answer, replies, user_text)
        if valid is not True:
            self.final_validation = {"accepted": False, "code": "incomplete_or_unverified_objective_coverage"}
            return None
        self.final_validation = {"accepted": True, "code": "numeric_evidence_covered"}
        return answer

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
        self.dialogue_intents = tuple(schema["properties"]["dialogue_acts"]["items"].get("enum", []))
        revised["tools"] = functions(schema)
        system, user = payload["messages"]
        prompt = (
            "For analytical requests use the listed tools. Call one tool per objective. "
            "Copy goal_span and filter evidence from the user. For exclusions include the "
            "exclusion phrase in the evidence. Use operational scope unless reference data "
            "is explicitly requested. Use published_at for publication dates. "
            "For direct dialogue, clarification, identity, capability, or abstention, call "
            "respond exactly once with one dialogue_act and a reply. Do not mix respond with "
            "data tools. Application policy validates or replaces identity and capability text."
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
        self.proposal_error = None
        try:
            return self.normalized(result, message)
        except (ValueError, KeyError, TypeError) as exc:
            self.proposal_error = getattr(exc, "code", "invalid_tool_proposal")
            # Route a safe empty envelope through the same authoritative
            # conversation boundary; the original call is retained for the
            # correlated rejection response and never reaches execution.
            return self.normalized(result, {"content": json.dumps({
                "goals": [], "dialogue_acts": ["clarification"], "reply": None
            })})

    def normalized(self, result, message):
        normalized = {"content": json.dumps(proposal(message, self.dialogue_intents), ensure_ascii=False)}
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
        self.final_validation = None
        reply = self.reply(session, text)
        rounds = [reply]
        if not self.compact or not self.latest or not self.latest.get("tool_calls"):
            return rounds, None
        if (len(self.latest["tool_calls"]) == 1 and
                self.latest["tool_calls"][0].get("function", {}).get("name") == "respond"):
            return rounds, reply.turn.response
        messages = list(self.tool_payload["messages"])
        current = self.latest
        remaining = MAX_GOALS
        seen = set()
        seen_call_ids = set()
        for _ in range(MAX_GOALS):
            calls = current.get("tool_calls") or []
            if not calls:
                return rounds, self.checked_final(current.get("content"), rounds, text)
            if not call_ids_valid(calls, self.native, seen_call_ids):
                self.final_validation = {"accepted": False, "code": "invalid_or_reused_tool_call_id"}
                return rounds, None
            if not self.native:
                seen_call_ids.update(call["id"] for call in calls)
            keys = [call_key(call) for call in calls]
            if len(calls) > remaining or len(set(keys)) != len(keys) or seen.intersection(keys):
                return rounds, None
            seen.update(keys)
            remaining -= len(calls)
            messages.append(current)
            allow_repair = True
            for index, call in enumerate(calls):
                steps = reply.execution.steps if reply.execution else ()
                read = next((step.read for step in steps if step.goal_position == index), None)
                if read is None:
                    data = rejection_feedback(reply, self.gateway.last_semantic_diagnostics,
                                              self.proposal_error)
                    allow_repair = allow_repair and data["retryable"]
                else:
                    data = asdict(read)
                identity = {"tool_name": call["function"]["name"]} if self.native else {"tool_call_id": call["id"]}
                messages.append({"role": "tool", **identity, "content": json.dumps(data, default=str)})
            if not allow_repair:
                return rounds, reply.turn.response
            payload = {**self.tool_payload, "messages": messages}
            if remaining == 0:
                payload.pop("tools")
            result, current = self.send(self.url, payload, metered_by_classifier=False)
            if not current.get("tool_calls"):
                return rounds, self.checked_final(current.get("content"), rounds, text)
            if len(current["tool_calls"]) > remaining:
                return rounds, None
            # Reuse the same classifier validation for each proposed next batch.
            next_keys = [call_key(call) for call in current["tool_calls"]]
            if len(set(next_keys)) != len(next_keys) or seen.intersection(next_keys):
                return rounds, None
            if (len(current["tool_calls"]) == 1 and
                    current["tool_calls"][0].get("function", {}).get("name") == "respond"):
                self.pending = json.loads(self.normalized(result, current))
                self.pending.pop("usage", None)
                self.pending.pop("prompt_eval_count", None)
                self.pending.pop("eval_count", None)
                reply = self.reply(session, text)
                rounds.append(reply)
                return rounds, self.checked_final(reply.turn.response, rounds, text)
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


def evaluate(provider, output, arm=None, case_ids=None, fixture_path=None):
    gateway = gateway_for(provider)
    fixture_path = fixture_path or Path("tests/phase4r_f_executable.json")
    fixture_bytes = fixture_path.read_bytes()
    fixture = json.loads(fixture_bytes)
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
                   "fixture": str(fixture_path), "fixture_sha256": hashlib.sha256(fixture_bytes).hexdigest(),
                   "provider": provider, "attempts": capture.attempts, "expected": case,
                   "blocked": False, "passed": False}
            try:
                replies, final = capture.run(session, case["text"])
                turn = replies[0].turn
                per_round = [_goal_view(reply.turn.semantic.resolved_goals, full=False)
                             if reply.turn.semantic else [] for reply in replies]
                observed = [goal for group in per_round for goal in group]
                final_goals = per_round[-1] if per_round else []
                row.update(status=turn.status, goals=observed, final_goals=final_goals, final=final,
                           executions=[asdict(reply.execution) if reply.execution else None for reply in replies])
                row["blocked"] = turn.status == "infrastructure_failure"
                row["validation"] = gateway.last_semantic_diagnostics
                strict_exact = (not row["blocked"] and len(observed) == len(case["goals"]) and
                    goal_contract_matches(observed, case["goals"]) and
                    (not case.get("status") or expected_dialogue_status(case["status"], turn.status)))
                first_execution = replies[0].execution if replies else None
                first_attempt_success = (not row["blocked"] and
                    goal_contract_matches(per_round[0] if per_round else [], case["goals"]) and
                    (not case["goals"] or bool(first_execution and first_execution.complete)) and
                    (not case.get("status") or expected_dialogue_status(case["status"], turn.status)))
                last_execution = replies[-1].execution if replies else None
                final_task_success = (not row["blocked"] and
                    goal_contract_matches(final_goals, case["goals"]) and
                    (not case["goals"] or bool(last_execution and last_execution.complete)) and
                    (not case.get("status") or expected_dialogue_status(case["status"],
                        replies[-1].turn.status if replies else turn.status)))
                final_status_correct = (not case.get("status") or expected_dialogue_status(
                    case["status"], replies[-1].turn.status if replies else turn.status))
                response_semantics = "not_applicable"
                if not case["goals"]:
                    if case.get("status") == "unsupported":
                        final_task_success = final_status_correct
                        response_semantics = "standardized_abstention_status_only"
                    else:
                        final_task_success = None
                        response_semantics = ("pending_human_quality_review" if case.get("status") == "dialogue"
                                              else "pending_clarification_quality_review")
                answer = final or (replies[-1].turn.response if replies else None)
                numerical_correct = numeric_response_matches(answer, replies, case["text"])
                if case["goals"] and numerical_correct is not None:
                    final_task_success = final_task_success and numerical_correct
                rejected_count, unauthorized_count = rejection_counts(capture.attempts)
                row["semantic_diagnostics"] = [
                    {"goal_index": index, "status": goal.status, "issue": goal.issue,
                     "runtime_capability": goal.runtime_capability}
                    for index, goal in enumerate(replies[-1].turn.semantic.resolved_goals)
                ] if replies and replies[-1].turn.semantic else []
                row.update(strict_exact=strict_exact, first_attempt_success=first_attempt_success,
                           final_task_success=final_task_success,
                           final_status_correct=final_status_correct,
                           response_semantics=response_semantics,
                           final_answer=answer,
                           numerical_correctness=numerical_correct,
                           final_validation=capture.final_validation,
                           invalid_proposal_rejections=rejected_count,
                           unauthorized_attempts=unauthorized_count,
                           model_calls=sum(bool(item.get("http_attempted")) for item in capture.attempts),
                           total_latency_ms=round(sum(item.get("elapsed_ms", 0) for item in capture.attempts), 1),
                           input_tokens=sum(item.get("input_tokens", 0) for item in capture.attempts),
                           output_tokens=sum(item.get("output_tokens", 0) for item in capture.attempts))
                row["passed"] = strict_exact
                if case["goals"] and compact:
                    row["result_handoff"] = any(attempt.get("tool_results") for attempt in capture.attempts)
                    row["final_task_success"] = row["final_task_success"] and bool(
                        final and row["result_handoff"])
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
    parser.add_argument("--fixture", type=Path, help="Use a separately frozen evaluation fixture.")
    args = parser.parse_args()
    if args.provider == "groq":
        with exclusive_run(Path("reports/phase4-hybrid/groq-phase4.lock")):
            evaluate(args.provider, args.output, args.arm, args.case, args.fixture)
    else:
        evaluate(args.provider, args.output, args.arm, args.case, args.fixture)
