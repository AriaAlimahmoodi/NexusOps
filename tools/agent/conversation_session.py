"""Internal Phase 4 dialogue/execution boundary; no production route or new analytics."""
from collections import deque
from copy import deepcopy
from dataclasses import dataclass, replace
import asyncio
import json
import sqlite3
from time import monotonic
from uuid import uuid4

from tools.agent.semantic_execution import ExecutionOutcome, SemanticExecution
from tools.conversation import Conversation, Message, Turn, _boundary_response


_RECALL_PHRASES = frozenset({
    "show the previous result again", "show previous result again",
    "repeat the previous result", "repeat my last result",
    "show my last result again", "show the last result again",
    "نتیجه قبلی را دوباره نشان بده", "نتیجه قبلی را دوباره نمایش بده",
    "نتیجه آخر را دوباره نشان بده", "نتیجه آخر را دوباره نمایش بده",
})


@dataclass(frozen=True)
class SessionReply:
    turn: Turn
    execution: ExecutionOutcome | None = None
    source_request_id: str | None = None
    retrieval_context: object | None = None
    generation: tuple[dict, ...] = ()


class ConversationSession:
    """One trusted caller owns one session. Evidence stays local and transient."""

    def __init__(self, conversation: Conversation, *, analysis_gateway=None, evidence_ttl=300, clock=monotonic):
        self.conversation = conversation
        self.analysis_gateway = analysis_gateway or conversation.gateway
        self._last_verified: SessionReply | None = None
        self._clock = clock
        self._evidence_ttl = evidence_ttl
        self._verified_at: float | None = None
        self._recent_results: deque[tuple[float, SessionReply]] = deque(maxlen=8)
        self._turn_history: deque[tuple[str, str, str]] = deque(maxlen=32)
        self._transcript: deque[dict] = deque(maxlen=32)

    @property
    def turn_history(self) -> tuple[tuple[str, str, str], ...]:
        """Local request ID, intent and status, without storing user text."""
        return tuple(self._turn_history)

    def transcript_snapshot(self) -> tuple[dict, ...]:
        """Local, bounded dialogue text only; never copied into a model prompt."""
        return tuple(deepcopy(self._transcript))

    def recent_verified(self, request_id: str) -> SessionReply | None:
        """Retrieve an unexpired result in this session by its original request ID."""
        now = self._clock()
        for recorded, reply in reversed(self._recent_results):
            if now - recorded < self._evidence_ttl and reply.turn.request_id == request_id:
                return deepcopy(reply)
        return None

    def _record_verified(self, reply):
        recorded = self._clock()
        # RAG context is returned only with its current HTTP turn; explicit
        # result recall keeps the rendered reply, never a reusable evidence packet.
        retained = replace(reply, retrieval_context=None)
        self._last_verified = deepcopy(retained)
        self._verified_at = recorded
        self._recent_results.append((recorded, self._last_verified))

    def recall_last_verified(self) -> SessionReply | None:
        """Explicit local recall, not a fresh read or an external model prompt."""
        if self._verified_at is not None and self._clock() - self._verified_at >= self._evidence_ttl:
            self.clear()
        return deepcopy(self._last_verified)

    def archive_last_verified(self, request_id: str | None = None) -> str:
        """Explicit owner action. Recalling it later never initiates a read."""
        memory = self.conversation.memory
        if memory is None:
            raise PermissionError("Authentication required.")
        reply = self.recent_verified(request_id) if request_id else self.recall_last_verified()
        if reply is None:
            raise LookupError("No current verified result.")
        results = (reply.turn.evidence,) if reply.turn.evidence else tuple(
            step.read for step in reply.execution.steps) if reply.execution else ()
        memory.archive_evidence(reply.turn.request_id, reply.turn.conversation_id, results)
        return reply.turn.request_id

    def clear(self) -> None:
        self._last_verified = None
        self._verified_at = None
        self.conversation.state.result_trace = None

    def _recall_turn(self, message: Message) -> SessionReply:
        previous = self.recall_last_verified()
        if previous is None:
            answer = ("هنوز نتیجهٔ تأییدشده‌ای در این گفتگو ندارم." if message.language == "fa"
                      else "There is no verified result to recall in this conversation yet.")
            return SessionReply(Turn(self.conversation.conversation_id, message, "recall", "empty_memory",
                                     answer, request_id=uuid4().hex))
        prefix = ("نتیجهٔ تأییدشدهٔ قبلی:" if message.language == "fa" else "Previous verified result:")
        turn = replace(previous.turn, message=message, intent="recall", status="verified",
                       response=prefix + "\n" + previous.turn.response, request_id=uuid4().hex)
        return SessionReply(turn, deepcopy(previous.execution), previous.turn.request_id)

    def _stored_style(self) -> str | None:
        memory = self.conversation.memory
        if memory is None:
            return None
        try:
            preference = memory.inspect()
        except sqlite3.Error:
            return None
        return preference.get("style") if preference else None

    def respond(self, text: str) -> SessionReply:
        reply = self._respond(text)
        return self._record_turn(reply)

    def respond_with_proposal(self, text: str, proposal: str) -> SessionReply:
        """Validate and consume an external proposal through this same session path."""
        reply = self._respond(text, proposal=proposal)
        return self._record_turn(reply)

    def _record_turn(self, reply: SessionReply) -> SessionReply:
        self._turn_history.append((reply.turn.request_id, reply.turn.intent, reply.turn.status))
        turn = reply.turn
        if turn.intent == "memory" and self.conversation.memory is not None and not self.conversation.memory.enabled():
            self._transcript.clear()
        # Never retain rejected private lookups, provider failures or memory
        # management commands in an explicitly archivable transcript.
        if turn.intent != "memory" and turn.status not in {"unauthorized", "infrastructure_failure", "rejected"}:
            self._transcript.append(dict(request_id=turn.request_id, intent=turn.intent,
                                         status=turn.status, user=turn.message.original,
                                         assistant=turn.response, source_request_id=reply.source_request_id))
        return reply

    def _respond(self, text: str, *, proposal=None) -> SessionReply:
        message = Message.parse(text)
        key = message.normalized.casefold().rstrip("؟?!.,، ").strip()
        if key in _RECALL_PHRASES:
            return self._recall_turn(message)
        previous = self.recall_last_verified()
        goal = None
        if previous and previous.turn.semantic:
            from tools.analytics_engine.models import FilterCondition
            goals = previous.turn.semantic.resolved_goals
            if (len(goals) == 1 and goals[0].read and goals[0].read.scope == "operational"
                    and goals[0].read.operation == "count"
                    and all(isinstance(item, FilterCondition) for item in goals[0].read.filters)):
                goal = goals[0]
        if proposal is not None:
            turn = self.conversation.respond_with_proposal(text, proposal, previous_goal=goal)
        else:
            turn = self.conversation.respond(text, previous_goal=goal) if goal else self.conversation.respond(text)
        if turn.intent == "cancel" or turn.semantic and "cancel" in turn.semantic.intents:
            self.clear()
            return SessionReply(turn)
        retrieval_goals = tuple(goal for goal in (turn.semantic.resolved_goals if turn.semantic else ())
                                if goal.operation == "retrieve")
        if retrieval_goals:
            if (len(retrieval_goals) != len(turn.semantic.resolved_goals)
                    or turn.status != "ready"
                    or any(goal.retrieval_request is None for goal in retrieval_goals)):
                self.clear()
                rejected = replace(turn, status="invalid_request",
                                   response=("درخواست بازیابی شواهد مبهم یا ناسازگار است."
                                             if turn.message.language == "fa" else
                                             "The evidence retrieval request is ambiguous or incompatible."))
                return SessionReply(rejected)
            return self._respond_retrieval(turn, retrieval_goals)
        if turn.status == "verified" and turn.evidence is not None:
            style = self._stored_style()
            if style:
                fa = turn.message.language == "fa"
                heading = {
                    "formal": ("نتیجهٔ تأییدشده:" if fa else "Verified result:"),
                    "academic": ("یافته بر اساس دادهٔ خوانده‌شده:" if fa else "Finding from retrieved data:"),
                    "educational": ("نتیجهٔ تأییدشده:" if fa else "Verified result:"),
                    "concise": ("تأیید شد:" if fa else "Verified:"),
                    "detailed": ("گزارش نتیجهٔ تأییدشده:" if fa else "Verified result report:"),
                    "conversational": ("نتیجهٔ تأییدشده:" if fa else "Verified result:"),
                }.get(style)
                response = heading + "\n" + turn.response if heading else turn.response
                if style in {"educational", "detailed"} and turn.evidence.count_unit:
                    unit = turn.evidence.count_unit
                    unit = ({"documents": "اسناد", "group buckets": "گروه‌های متمایز"}.get(unit, unit)
                            if fa else unit)
                    response += (f"\nواحد شمارش: {unit}." if fa else f"\nCounting unit: {unit}.")
                if style == "detailed":
                    response += (f"\nردیابی: {turn.evidence.trace_id}." if fa else
                                 f"\nTrace: {turn.evidence.trace_id}.")
                turn = replace(turn, response=response)
            reply = SessionReply(turn)
            self._record_verified(reply)
            return reply
        if turn.status not in {"ready", "deferred"} or turn.semantic is None:
            if turn.semantic and turn.semantic.analytical_goals:
                self.clear()
            return SessionReply(turn)
        self.clear()
        if self.conversation.access is None:
            return SessionReply(turn)
        outcome = SemanticExecution(self.conversation.access).execute(turn.semantic)
        if not outcome.steps and outcome.status == "deferred":
            return SessionReply(turn, outcome)
        from tools.agent.evidence_presentation import render_outcome
        verified = outcome.status == "success" and outcome.complete
        status = "verified" if verified else outcome.status
        if outcome.status in {"unavailable", "failed", "error"}:
            status = "backend_failure"
        elif outcome.status in {"forbidden", "unauthorized"}:
            status = "unauthorized"
        elif outcome.status == "invalid":
            status = "invalid_request"
        elif verified and outcome.steps and all(
            step.read.operation == "select" and step.read.data.get("records") == []
            for step in outcome.steps
        ):
            status = "insufficient_data"
        response = (_boundary_response(status, turn.message.language)
                    if status in {"backend_failure", "unauthorized", "invalid_request", "insufficient_data"}
                    else render_outcome(outcome, language=turn.message.language, style=self._stored_style()))
        reply = SessionReply(replace(turn, status=status,
                                    response=response), outcome)
        if status == "verified":
            self._record_verified(reply)
            self.conversation.state.result_trace = outcome.trace_id
        return reply

    def _respond_retrieval(self, turn, goals):
        from tools.analytical_access import ReadBudget
        from tools.agent.analysis_reasoning import (
            retrieval_analysis_response_format, critic_response_format, run_analysis_loop,
        )
        from tools.conversation_gateway import ModelRateLimitError, ModelTransportUnavailable
        from tools.retrieval_context import validate_retrieval_candidate
        from tools.retrieval_contract import RetrievalRequest

        gateway = self.conversation.gateway
        access = self.conversation.access
        requests = tuple(goal.retrieval_request for goal in goals)
        if (access is None or gateway is None or any(not isinstance(item, RetrievalRequest) for item in requests)
                or not hasattr(gateway, "generate_structured")):
            self.clear()
            response = ("سرویس بازیابی یا تولید پاسخ در دسترس نیست؛ نتیجه‌ای تأیید نشد."
                        if turn.message.language == "fa" else
                        "Retrieval or answer generation is unavailable; no result was verified.")
            return SessionReply(replace(turn, status="backend_failure", response=response))
        try:
            # The trace is generated inside AnalyticalAccess and is never accepted from the request.
            context = access.retrieve_context(turn.message.original, requests,
                                              limit=min(100, sum(item.limit for item in requests)),
                                              budget=ReadBudget())
        except (ValueError, PermissionError):
            self.clear()
            response = ("درخواست بازیابی مجاز نیست؛ نتیجه‌ای تأیید نشد."
                        if turn.message.language == "fa" else
                        "The retrieval request is not authorized; no result was verified.")
            return SessionReply(replace(turn, status="invalid_request", response=response))
        except Exception:
            self.clear()
            response = ("بازیابی شواهد انجام نشد؛ نتیجه‌ای تأیید نشد."
                        if turn.message.language == "fa" else
                        "Evidence retrieval failed; no result was verified.")
            return SessionReply(replace(turn, status="backend_failure", response=response))
        if context.status != "ready" or not context.citations:
            self.clear()
            status = "insufficient_data" if context.status in {
                "no_matches", "no_eligible_evidence", "context_budget_exhausted"} else "backend_failure"
            response = ("شواهد واجد شرایط کافی در این بازیابی در دسترس نیست."
                        if turn.message.language == "fa" else
                        "No eligible evidence is available for a grounded answer.")
            return SessionReply(replace(turn, status=status, response=response), retrieval_context=context)

        gateway = self.analysis_gateway
        settings = getattr(gateway, "settings", None)
        if settings is None:
            self.clear()
            return SessionReply(replace(turn, status="backend_failure",
                                        response="Structured model settings are unavailable."),
                                retrieval_context=context)
        analyst_format = retrieval_analysis_response_format(
            settings.provider, settings.model, [identifier for identifier, _ in context.citations],
        )
        critic_format = critic_response_format(settings.provider, settings.model)

        generation_calls = []

        async def call_model(messages, response_format, role):
            call = gateway.generate_structured_with_metadata
            content, metadata = await asyncio.to_thread(call, messages, response_format)
            generation_calls.extend({**item, "task": "reasoning", "role": role} for item in metadata)
            return content

        async def analyst(messages):
            return await call_model(messages, analyst_format, "analyst")

        async def critic(messages):
            return await call_model(messages, critic_format, "critic")

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            try:
                result = asyncio.run(run_analysis_loop(
                    turn.message.original, context, analyst, review=critic,
                    max_repairs=1, require_classification=True,
                    validated_goals=goals,
                ))
            except ModelRateLimitError as exc:
                self.clear()
                response = ("سهمیهٔ مدل برای تأیید پاسخ کافی نیست؛ نتیجه‌ای ارائه نشد."
                            if turn.message.language == "fa" else
                            "The model quota is exhausted; no answer was verified.")
                return SessionReply(replace(turn, status="infrastructure_failure", response=response,
                                            rate_limited=True, retry_after_seconds=exc.retry_after),
                                    retrieval_context=context)
            except ModelTransportUnavailable:
                self.clear()
                response = ("مدل پاسخ‌گویی در دسترس نیست؛ نتیجه‌ای ارائه نشد."
                            if turn.message.language == "fa" else
                            "The model provider is unavailable; no answer was verified.")
                return SessionReply(replace(turn, status="backend_failure", response=response),
                                    retrieval_context=context)
            except Exception:
                result = {"status": "rejected", "issues": ["model_generation_failed"]}
        else:
            result = {"status": "rejected", "issues": ["nested_event_loop_not_allowed"]}
        candidate = result.get("candidate")
        issues = validate_retrieval_candidate(candidate, context) if result.get("status") == "verified" else [
            "analysis_validation_failed"]
        if result.get("status") == "verified" and not issues:
            answer = result["answer"]
            reply = SessionReply(replace(turn, status="verified", response=answer),
                                 retrieval_context=context, generation=tuple(generation_calls))
            self._record_verified(reply)
            self.conversation.state.result_trace = json.loads(context.data_json)["trace_id"]
            return reply
        self.clear()
        response = ("نتوانستم پاسخ را با شواهد همین نوبت تأیید کنم؛ از ارائهٔ نتیجهٔ تأییدنشده خودداری می‌کنم."
                    if turn.message.language == "fa" else
                    "I could not verify the response against this turn's evidence, so I am withholding it.")
        return SessionReply(replace(turn, status="rejected", response=response), retrieval_context=context,
                            generation=tuple(generation_calls))
