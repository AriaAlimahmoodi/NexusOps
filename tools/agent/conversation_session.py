"""Internal Phase 4 dialogue/execution boundary; no production route or new analytics."""
from collections import deque
from copy import deepcopy
from dataclasses import dataclass, replace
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


class ConversationSession:
    """One trusted caller owns one session. Evidence stays local and transient."""

    def __init__(self, conversation: Conversation, *, evidence_ttl=300, clock=monotonic):
        self.conversation = conversation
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
        self._last_verified = deepcopy(reply)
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

    def _respond(self, text: str) -> SessionReply:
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
        turn = self.conversation.respond(text, previous_goal=goal) if goal else self.conversation.respond(text)
        if turn.intent == "cancel" or turn.semantic and "cancel" in turn.semantic.intents:
            self.clear()
            return SessionReply(turn)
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
