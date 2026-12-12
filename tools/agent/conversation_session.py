"""Internal Phase 4 dialogue/execution boundary; no production route or new analytics."""
from copy import deepcopy
from dataclasses import dataclass, replace
import sqlite3
from time import monotonic
from uuid import uuid4

from tools.agent.semantic_execution import ExecutionOutcome, SemanticExecution
from tools.conversation import Conversation, Message, Turn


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

    def recall_last_verified(self) -> SessionReply | None:
        """Explicit local recall, not a fresh read or an external model prompt."""
        if self._verified_at is not None and self._clock() - self._verified_at >= self._evidence_ttl:
            self.clear()
        return deepcopy(self._last_verified)

    def archive_last_verified(self) -> str:
        """Explicit owner action. Recalling it later never initiates a read."""
        memory = self.conversation.memory
        if memory is None:
            raise PermissionError("Authentication required.")
        reply = self.recall_last_verified()
        if reply is None:
            raise LookupError("No current verified result.")
        results = (reply.turn.evidence,) if reply.turn.evidence else tuple(
            step.read for step in reply.execution.steps) if reply.execution else ()
        memory.archive_counts(reply.turn.request_id, reply.turn.conversation_id, results)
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
            self._last_verified = deepcopy(reply)
            self._verified_at = self._clock()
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
        fa = turn.message.language == "fa"
        lines = []
        for step in outcome.steps:
            evidence = step.read
            prefix = f"{step.goal_position + 1}. {evidence.dataset} [{evidence.scope}; {evidence.classification}]"
            if evidence.status != "success":
                lines.append(prefix + (": خواندن ناموفق." if fa else ": read failed."))
            elif evidence.operation == "count" and type(evidence.data.get("total_documents")) is int:
                lines.append(prefix + f": {evidence.data['total_documents']}" +
                             (" سند." if fa else " documents."))
            else:
                lines.append(prefix + (": شواهد ساختاریافته پیوست شده است." if fa else
                                       ": structured evidence attached."))
            if evidence.status == "success" and not evidence.complete:
                lines.append("نتیجه محدود و ناقص است." if fa else "Result is bounded and incomplete.")
        verified = outcome.status == "success" and outcome.complete
        style = self._stored_style()
        if fa:
            headings = {
                "formal": ("نتیجهٔ تأییدشده بر اساس داده‌های خوانده‌شده:" if verified else "نتیجهٔ کامل تأیید نشد:"),
                "academic": ("یافتهٔ حاصل از خوانش داده‌ها (با حفظ دامنه و طبقه‌بندی):" if verified else "یافته کامل تأیید نشد:"),
                "educational": ("نتیجهٔ تأییدشده و واحد شمارش:" if verified else "نتیجهٔ کامل تأیید نشد:"),
                "concise": ("نتیجهٔ تأییدشده:" if verified else "تأیید کامل نشد:"),
                "detailed": ("گزارش نتیجهٔ تأییدشده:" if verified else "گزارش: نتیجهٔ کامل تأیید نشد:"),
                "conversational": ("نتیجهٔ تأییدشده:" if verified else "نتیجهٔ کامل تأیید نشد:"),
            }
        else:
            headings = {
                "formal": ("Verified result based on retrieved data:" if verified else "Complete result not verified:"),
                "academic": ("Finding from the retrieved data (scope and classification retained):" if verified else "Finding not fully verified:"),
                "educational": ("Verified result and its counting unit:" if verified else "Complete result not verified:"),
                "concise": ("Verified:" if verified else "Not fully verified:"),
                "detailed": ("Verified result report:" if verified else "Report: complete result not verified:"),
                "conversational": ("Verified result:" if verified else "No complete verified result:"),
            }
        heading = headings.get(style, headings["conversational"])
        if style == "academic":
            sources = tuple(dict.fromkeys(step.read.source for step in outcome.steps if step.read.source))
            if sources:
                lines.append(("منابع: " if fa else "Sources: ") + ", ".join(sources) + ".")
            if any(step.read.classification == "synthetic" for step in outcome.steps):
                lines.append("دامنهٔ یافته‌های مصنوعی، سناریوی ثبت‌شده است." if fa else
                             "Synthetic findings apply to the stored scenario.")
        if style == "detailed":
            lines.append((f"درخواست‌های خواندن: {outcome.requests}." if fa else
                          f"Backend reads: {outcome.requests}."))
        if style in {"educational", "detailed"}:
            for step in outcome.steps:
                evidence = step.read
                if evidence.status != "success":
                    continue
                unit = evidence.count_unit
                if unit:
                    if fa:
                        unit_label = {"documents": "اسناد", "group buckets": "گروه‌های متمایز"}.get(unit, unit)
                        lines.append(f"واحد شمارش: {unit_label}.")
                    else:
                        lines.append(f"Counting unit: {unit}.")
                if style == "detailed":
                    lines.append((f"ردیابی: {evidence.trace_id}." if fa else
                                  f"Trace: {evidence.trace_id}."))
        reply = SessionReply(replace(turn, status="verified" if verified else outcome.status,
                                    response="\n".join([heading, *lines])), outcome)
        if verified:
            self._last_verified = deepcopy(reply)
            self._verified_at = self._clock()
            self.conversation.state.result_trace = outcome.trace_id
        return reply
