"""Internal Phase 4 dialogue/execution boundary; no production route or new analytics."""
from collections import deque
from copy import deepcopy
from dataclasses import dataclass, replace
import asyncio
import json
import re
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

_DEPENDENT_RETRIEVAL = re.compile(
    r"^(?:please\s+)?(?:retrieve|find|search\s+for|fetch)\s+(?:the\s+)?same\s+"
    r"(?:(?:\w+\s+){0,3})?(?:evidence|records|documents|results)\b"
    r"|^همان\s+(?:شواهد|مدارک|نتایج)\s+(?:قبلی|نوبت\s+قبل)"
)


def _conceptual_explanation(key, language):
    """Explain concepts without claiming that an empirical analysis was run."""
    if language != "fa":
        return None
    if (re.search(r"تسلط\s+واقعی", key) and re.search(r"پوشش\s+مستند", key)
            and re.search(r"تفاوت|فرق", key)):
        return ("پوشش مستند نشان می‌دهد یک مهارت در شواهد برنامهٔ درسی ذکر شده است. "
                "تسلط واقعی دانشجو به سنجش عملکرد یا ارزیابی معتبر نیاز دارد. "
                "ذکر مهارت به‌تنهایی تسلط را اثبات نمی‌کند.")
    if (re.search(r"بازار\s+مصنوعی", key) and re.search(r"برنامه[ٔ‌\s]*ی?\s*درسی\s+واقعی", key)
            and re.search(r"محدودیت", key)):
        return ("دادهٔ مصنوعی نمایندهٔ قطعی بازار واقعی ایران نیست. شواهد برنامهٔ درسی "
                "وجود عبارت مستند را نشان می‌دهند و میزان یادگیری یا اشتغال را اندازه نمی‌گیرند. "
                "واحدها و دامنهٔ دو منبع متفاوت‌اند و مقایسه، رابطهٔ علّی را اثبات نمی‌کند.")
    if (re.search(r"باعث|علت|علّی|علتی", key) and re.search(r"اشتغال", key)
            and re.search(r"ثابت|اثبات|نشان", key)):
        return ("این داده‌ها به‌تنهایی اثر علّی آموزش یک درس بر اشتغال را اثبات نمی‌کنند. "
                "برای چنین نتیجه‌ای به طراحی پژوهش علّی، گروه مقایسه و کنترل عوامل مخدوش‌کننده نیاز است.")
    return None

_COUNT_LIMITATION_FOLLOWUP = re.compile(
    r"\b(?:that|this|the\s+previous|the\s+prior|verified)\s+"
    r"(?:count|result|number|figure)\b.{0,100}\b(?:limit|limitation|represent|establish|prove)"
    r"|\b(?:limit|limitation|represent|establish|prove).{0,100}"
    r"\b(?:that|this|the\s+previous|the\s+prior|verified)\s+(?:count|result|number|figure)\b"
    r"|(?:محدودیت.{0,80}(?:شمارش|نتیجه|عدد)|"
    r"(?:شمارش|نتیجه|عدد).{0,80}(?:چه چیزی را|چه چیز را).{0,30}(?:ثابت|نشان|مشخص)\s*نمی.?کند)",
    re.I,
)

_EXPLICIT_COUNT_REQUEST = re.compile(
    r"^\s*(?:please\s+)?(?:how\s+many\b|count\b|what\s+(?:is|'s)\s+(?:the\s+)?(?:total\s+)?number\s+of\b|"
    r"چه\s+تعداد\b|چند(?:تا|\s+عدد)?\b|(?:تعداد|شمارش)\s+(?:کل\s+)?)",
    re.I,
)


_COUNT_EXPLANATION_REQUEST = re.compile(
    r"\b(?:explain|describe)\b[^.!?]{0,120}\blimitations?\b"
    r"|\u0645\u062d\u062f\u0648\u062f\u06cc\u062a.{0,40}"
    r"(?:\u0634\u0645\u0627\u0631\u0634|\u0646\u062a\u06cc\u062c\u0647|\u0639\u062f\u062f)",
    re.I,
)

_RANK_ITEM_FOLLOWUP = re.compile(
    r"^(?:درباره[ٔ‌]?ی?\s+|در\s+مورد\s+|explain\s+(?:the\s+)?)"
    r"(?:نتیجه[ٔ‌]?ی?\s+)?(?P<ordinal>اول|دوم|سوم|چهارم|پنجم|first|second|third|fourth|fifth)"
    r"(?:\s+(?:توضیح\s+بده|را\s+توضیح\s+بده))?[؟?!.,،\s]*$", re.I,
)
_RANK_SOURCE_FOLLOWUP = re.compile(
    r"^(?:منبع\s+این\s+نتیجه\s+چیست|what\s+is\s+the\s+source\s+of\s+this\s+result)[؟?!.,،\s]*$", re.I,
)
_ORDINALS = {word: i for i, words in enumerate((
    ("اول", "first"), ("دوم", "second"), ("سوم", "third"),
    ("چهارم", "fourth"), ("پنجم", "fifth"),
)) for word in words}


def _count_explanation(fa: bool) -> str:
    return (
        "این نتیجه فقط تعداد اسناد منطبق را در منبع، دامنه، فیلترها و بازهٔ ثبت‌شده گزارش می‌کند. "
        "به‌تنهایی کامل‌بودن داده‌ها بیرون از همان منبع، درستی تک‌تک رکوردها یا پیامدی را که در فیلدها و فیلترهای این شمارش سنجیده نشده ثابت نمی‌کند."
        if fa else
        "This result counts matching documents within the recorded source, scope, filters, and time window. "
        "By itself, it does not establish completeness beyond that source, the accuracy of every record, "
        "or an outcome that was not measured by the fields and filters in this count."
    )

@dataclass(frozen=True)
class SessionReply:
    turn: Turn
    execution: ExecutionOutcome | None = None
    source_request_id: str | None = None
    retrieval_context: object | None = None
    generation: tuple[dict, ...] = ()
    diagnostics: tuple[str, ...] = ()
    retrieval_citations: tuple[tuple[str, str], ...] = ()


def _safe_retrieval_diagnostic_codes(issues):
    """Return fixed validation categories only; never expose model-authored text."""
    codes = set()
    for issue in issues:
        text = str(issue).casefold()
        if "topic" in text or "relevance" in text:
            codes.add("retrieval_relevance_failed")
        elif "classification" in text:
            codes.add("retrieval_classification_failed")
        elif "citation" in text or "evidence" in text:
            codes.add("retrieval_evidence_validation_failed")
        else:
            codes.add("retrieval_answer_validation_failed")
    return tuple(sorted(codes)) or ("retrieval_answer_validation_failed",)


def _has_verified_document_count(reply: SessionReply | None) -> bool:
    """Check the actual typed execution evidence retained for a verified count."""
    if reply is None or reply.turn.status != "verified":
        return False
    evidence = reply.turn.evidence
    if evidence is not None:
        return (evidence.status == "success" and evidence.complete
                and evidence.operation == "count" and evidence.count_unit == "documents"
                and type(evidence.data.get("total_documents")) is int
                and evidence.data["total_documents"] >= 0 and bool(evidence.trace_id))
    execution = reply.execution
    if (not isinstance(execution, ExecutionOutcome) or execution.status != "success"
            or not execution.complete or len(execution.steps) != 1 or not execution.trace_id):
        return False
    evidence = execution.steps[0].read
    return (evidence.status == "success" and evidence.complete
            and evidence.operation == "count" and evidence.count_unit == "documents"
            and type(evidence.data.get("total_documents")) is int
            and evidence.data["total_documents"] >= 0 and bool(evidence.trace_id))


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
        citations = getattr(reply.retrieval_context, "citations", ())
        retained = replace(reply, retrieval_context=None,
                           retrieval_citations=tuple(citations) or reply.retrieval_citations)
        stored_reply = deepcopy(retained)
        self._last_verified = stored_reply
        self._verified_at = recorded
        self._recent_results.append((recorded, stored_reply))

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

    def _rank_followup(self, message, previous):
        """Explain a literal ranked item using only this session's verified read."""
        if (previous is None or previous.turn.status != "verified"
                or not isinstance(previous.execution, ExecutionOutcome)
                or not previous.execution.complete or previous.execution.status != "success"
                or len(previous.execution.steps) != 1):
            return None
        read = previous.execution.steps[0].read
        buckets = read.data.get("buckets")
        if (read.status != "success" or not read.complete or not read.trace_id
                or read.operation not in {"rank", "group"} or not isinstance(buckets, list)):
            return None
        key = message.normalized.strip()
        item = _RANK_ITEM_FOLLOWUP.fullmatch(key)
        source = (_RANK_SOURCE_FOLLOWUP.fullmatch(key)
                  if previous.turn.intent == "explain_rank_result" else None)
        if not item and not source:
            return None
        if item:
            position = _ORDINALS[item["ordinal"].casefold()]
            if position >= len(buckets):
                return None
            bucket = buckets[position]
            if (not isinstance(bucket, dict) or not isinstance(bucket.get("key"), (list, tuple))
                    or not bucket["key"] or type(bucket.get("documents")) is not int):
                return None
            label = ", ".join(str(part) for part in bucket["key"])
            count = bucket["documents"]
            answer = (f"نتیجهٔ رتبهٔ {position + 1}، {label} با {count} سند است. "
                      f"منبع: {read.source or read.dataset} [{read.scope}; {read.classification}]."
                      if message.language == "fa" else
                      f"Rank {position + 1} is {label} with {count} documents. "
                      f"Source: {read.source or read.dataset} [{read.scope}; {read.classification}].")
        else:
            answer = (f"منبع نتیجهٔ قبلی: {read.source or read.dataset} "
                      f"[{read.scope}; {read.classification}]، رهگیری {read.trace_id}."
                      if message.language == "fa" else
                      f"Previous result source: {read.source or read.dataset} "
                      f"[{read.scope}; {read.classification}], trace {read.trace_id}.")
        turn = replace(previous.turn, message=message, intent="explain_rank_result", status="verified",
                       response=answer, request_id=uuid4().hex)
        reply = SessionReply(turn, deepcopy(previous.execution), previous.turn.request_id,
                             diagnostics=("verified_rank_evidence_reused_no_new_read",))
        self._record_verified(reply)
        return reply

    def respond(self, text: str) -> SessionReply:
        reply = self._respond(text)
        return self._record_turn(reply)

    def respond_with_proposal(self, text: str, proposal: str) -> SessionReply:
        """Validate and consume an external proposal through this same session path."""
        reply = self._respond(text, proposal=proposal)
        return self._record_turn(reply)

    def respond_with_followup_recovery(self, text: str) -> SessionReply:
        """Recover only a literal delta from this owner's last verified count."""
        return self._record_turn(self._respond(text, recovery_only=True))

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

    def _respond(self, text: str, *, proposal=None, recovery_only=False) -> SessionReply:
        message = Message.parse(text)
        key = message.normalized.casefold().rstrip("؟?!.,، ").strip()
        if key in _RECALL_PHRASES:
            return self._recall_turn(message)
        previous = self.recall_last_verified()
        explanation = _conceptual_explanation(key, message.language)
        if explanation is not None:
            return SessionReply(Turn(self.conversation.conversation_id, message, "explain_concept",
                                     "general", explanation, request_id=uuid4().hex))
        if (previous is not None and previous.turn.semantic
                and any(goal.operation == "retrieve" for goal in previous.turn.semantic.resolved_goals)
                and (re.search(r"(?:این\s+نتیجه|نتیجه[ٔ‌\s]*ی?\s+قبلی).{0,35}چه\s+چیزی\s+را\s+"
                               r"(?:(?:ثابت|نشان|اثبات)\s+)?نمی[‌\s]*کند", key)
                     or re.fullmatch(r"محدودیت(?:[‌\s]*های?)?\s+شواهد\s+بازیابی[‌\s]*شده[‌\s]+چیست", key))):
            citations = [identifier for identifier, _ in previous.retrieval_citations]
            if not citations:
                citations = re.findall(r"\[([A-Za-z0-9_:-]{8,100})\]", previous.turn.response)
            if citations:
                answer = ("این نتیجه به شواهد بازیابی‌شده محدود است و کامل‌بودن همهٔ منابع یا "
                          "تسلط و پیامد واقعی را اثبات نمی‌کند. استنادها: " +
                          " ".join(f"[{identifier}]" for identifier in citations[:10]))
                return SessionReply(Turn(self.conversation.conversation_id, message, "explain_previous_result",
                                         "verified", answer, request_id=uuid4().hex),
                                    source_request_id=previous.turn.request_id,
                                    diagnostics=("verified_retrieval_limits_reused_no_new_read",))
        # Deictic questions cannot establish a dataset or population on their own.
        if previous is None and re.search(
            r"(?:این|آن)\s+داده(?:‌|\s)*ها|درباره[ٔ‌\s]*ی?\s+آن\s+درس|"
            r"\b(?:this|that|these|those)\s+(?:data|dataset|course|records)\b", key, re.I
        ):
            answer = ("لطفاً منبع یا شناسهٔ داده و درس موردنظر را مشخص کنید."
                      if message.language == "fa" else "Please identify the intended source or course.")
            return SessionReply(Turn(self.conversation.conversation_id, message, "clarify",
                                     "needs_clarification", answer, request_id=uuid4().hex))
        if previous is None and re.search(r"محدودیت.{0,30}شواهد\s+بازیابی", key):
            return SessionReply(Turn(self.conversation.conversation_id, message, "clarify",
                                     "needs_clarification", "کدام نتیجهٔ بازیابی را برای بررسی محدودیت‌ها مشخص می‌کنید؟",
                                     request_id=uuid4().hex))
        rank_followup = self._rank_followup(message, previous)
        if rank_followup is not None:
            return rank_followup
        # A request to explain the limits of an already verified count refers
        # to evidence in this authenticated session. Do not let a fresh model
        # proposal turn that request into a new count for an unrelated dataset.
        # Reuse the verified response and its evidence without another read.
        explicit_count_request = bool(_EXPLICIT_COUNT_REQUEST.search(message.normalized))
        if (previous is not None and _has_verified_document_count(previous) and not explicit_count_request
                and _COUNT_LIMITATION_FOLLOWUP.search(message.normalized)):
            fa = message.language == "fa"
            turn = replace(previous.turn, message=message, intent="explain_previous_result",
                           status="verified", response=_count_explanation(fa), request_id=uuid4().hex)
            reply = SessionReply(
                turn, deepcopy(previous.execution), previous.turn.request_id,
                diagnostics=("verified_count_evidence_reused_no_new_read",),
            )
            self._record_verified(reply)
            return reply
        if (previous is None and not explicit_count_request
                and _COUNT_LIMITATION_FOLLOWUP.search(message.normalized)):
            answer = (
                "در این نشست شمارش تأییدشده‌ای برای توضیح ندارم. لطفاً نتیجه را در همین گفتگو مشخص کنید."
                if message.language == "fa" else
                "There is no verified count in this session to explain. Please identify the result in this conversation."
            )
            return SessionReply(Turn(self.conversation.conversation_id, message,
                                     "explain_previous_result", "needs_clarification", answer,
                                     request_id=uuid4().hex))
        if previous is None and _DEPENDENT_RETRIEVAL.search(key):
            answer = (
                "در این نشست بازیابی تأییدشده‌ای ندارم. لطفاً منبع، موضوع و عبارت جست‌وجو را مشخص کنید."
                if message.language == "fa" else
                "There is no verified retrieval in this session. Please specify the source, subject, and search phrase."
            )
            return SessionReply(Turn(self.conversation.conversation_id, message, "retrieve",
                                     "needs_clarification", answer, request_id=uuid4().hex))
        goal = None
        if previous and previous.turn.semantic:
            from tools.analytics_engine.models import FilterCondition
            goals = previous.turn.semantic.resolved_goals
            if (len(goals) == 1 and goals[0].read and goals[0].read.scope == "operational"
                    and goals[0].read.operation == "count"
                    and all(isinstance(item, FilterCondition) for item in goals[0].read.filters)):
                goal = goals[0]
        if recovery_only:
            turn = self.conversation.respond_with_explicit_followup_recovery(text, previous_goal=goal)
        elif proposal is not None:
            turn = self.conversation.respond_with_proposal(text, proposal, previous_goal=goal)
        else:
            turn = self.conversation.respond(text, previous_goal=goal) if goal else self.conversation.respond(text)
        if turn.intent == "cancel" or turn.semantic and "cancel" in turn.semantic.intents:
            self.clear()
            return SessionReply(turn)
        resolved_goals = turn.semantic.resolved_goals if turn.semantic else ()
        retrieval_goals = tuple(goal for goal in resolved_goals
                                if goal.operation == "retrieve")
        if retrieval_goals:
            if any(goal.issue == "unverified_retrieval_query" for goal in retrieval_goals):
                self.clear()
                answer = ("لطفاً عبارت دقیق جست‌وجوی شواهد را مشخص کنید."
                          if turn.message.language == "fa" else
                          "Please specify the exact search phrase for the evidence.")
                return SessionReply(replace(turn, status="needs_clarification", response=answer))
            if (len(retrieval_goals) != len(resolved_goals)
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
        # Compare only independently completed counts over the same registered
        # population, differing in exactly one equality filter.
        goals = turn.semantic.resolved_goals
        if (verified and len(goals) == len(outcome.steps) == 2
                and re.search(r"تفاوت\s+فراوانی|difference\s+(?:in|between)\s+.*(?:counts?|frequenc)", key, re.I)):
            from tools.analytics_engine.models import FilterCondition, FilterOperator
            reads = [goal.read for goal in goals]
            if (all(read and read.operation == "count" and len(read.filters) == 1 for read in reads)
                    and goals[0].dataset == goals[1].dataset and goals[0].scope == goals[1].scope):
                conditions = [read.filters[0] for read in reads if read is not None]
                counts = [step.read.data.get("total_documents") for step in outcome.steps]
                simple = [c for c in conditions if isinstance(c, FilterCondition) and c.operator == FilterOperator.EQ]
                valid_counts = [n for n in counts if type(n) is int and n >= 0]
                if (len(simple) == len(valid_counts) == 2
                        and simple[0].field == simple[1].field):
                    a, b = (str(c.value) for c in simple)
                    x, y = valid_counts
                    response += (f"\n{a}: {x} سند؛ {b}: {y} سند. اختلاف مطلق: {abs(x-y)} سند."
                                 if turn.message.language == "fa" else
                                 f"\n{a}: {x} documents; {b}: {y} documents. Absolute difference: {abs(x-y)}.")
        reply = SessionReply(replace(turn, status=status,
                                    response=response), outcome)
        if (explicit_count_request and _has_verified_document_count(reply)
                and _COUNT_EXPLANATION_REQUEST.search(message.normalized)):
            reply = replace(
                reply, turn=replace(reply.turn, response=response + "\n\n"
                                    + _count_explanation(message.language == "fa")),
            )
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
        from tools.retrieval_context import RetrievalContext, qualified_unresolved_candidate, validate_retrieval_candidate
        from tools.retrieval_contract import RetrievalRequest

        gateway = self.conversation.gateway
        access = self.conversation.access
        requests = tuple(goal.retrieval_request for goal in goals)
        retrieve_context = getattr(access, "retrieve_context", None)
        if (not callable(retrieve_context) or gateway is None or any(not isinstance(item, RetrievalRequest) for item in requests)
                or not hasattr(gateway, "generate_structured")):
            self.clear()
            response = ("سرویس بازیابی یا تولید پاسخ در دسترس نیست؛ نتیجه‌ای تأیید نشد."
                        if turn.message.language == "fa" else
                        "Retrieval or answer generation is unavailable; no result was verified.")
            return SessionReply(replace(turn, status="backend_failure", response=response))
        try:
            # The trace is generated inside AnalyticalAccess and is never accepted from the request.
            context = retrieve_context(turn.message.original, requests,
                                              limit=min(100, sum(item.limit for item in requests)),
                                              budget=ReadBudget())
            if not isinstance(context, RetrievalContext):
                raise RuntimeError("Invalid retrieval context.")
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
            if status == "insufficient_data":
                if context.status == "no_matches":
                    response = ("در جست‌وجوی کاملِ منبع و دامنهٔ درخواستی، رکورد منطبقی پیدا نشد؛ "
                                "این نتیجه فقط به همان منبع و قرارداد جست‌وجو محدود است."
                                if turn.message.language == "fa" else
                                "The completed search found no matching records in the requested source and scope; "
                                "this result is limited to that source and its registered search contract.")
                else:
                    response = ("شواهد واجد شرایط کافی در این بازیابی در دسترس نیست."
                                if turn.message.language == "fa" else
                                "No eligible evidence is available for a grounded answer.")
            else:
                response = ("بازیابی کامل نشد؛ نتیجه‌ای تأیید نشده است."
                            if turn.message.language == "fa" else
                            "Evidence retrieval was incomplete or unavailable; no result was verified.")
            return SessionReply(replace(turn, status=status, response=response), retrieval_context=context)

        if len(requests) == 1:
            from tools.retrieval_context import explicit_course_excerpt, unresolved_program_rule_excerpt
            excerpt = (explicit_course_excerpt(context, requests[0], language=turn.message.language)
                       or unresolved_program_rule_excerpt(context, requests[0], language=turn.message.language))
            if excerpt is not None:
                reply = SessionReply(replace(turn, status="verified", response=excerpt),
                                     retrieval_context=context, diagnostics=("approved_verbatim_excerpt",))
                self._record_verified(reply)
                return reply

        gateway = self.analysis_gateway
        settings = getattr(gateway, "settings", None)
        generate_with_metadata = getattr(gateway, "generate_structured_with_metadata", None)
        if gateway is None or settings is None or not callable(generate_with_metadata):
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
            call = generate_with_metadata
            try:
                generated = await asyncio.to_thread(call, messages, response_format)
                if not isinstance(generated, tuple) or len(generated) != 2:
                    raise ValueError("Invalid structured generation result.")
                content, metadata = generated
            except Exception as exc:
                # Preserve fixed, sanitized provider-attempt fields when a
                # call fails. Never retain exception or response text.
                attempts = getattr(exc, "_nexusops_generation_attempts", ())
                if not isinstance(attempts, (tuple, list)):
                    attempts = ()
                if attempts:
                    safe_keys = ("provider", "model", "reason", "outcome", "http_status", "transport_error_code", "response_error_code",
                                 "provider_error_code", "provider_error_type", "input_tokens", "output_tokens")
                    generation_calls.extend(
                        {**{key: attempt[key] for key in safe_keys if key in attempt},
                         "task": "reasoning", "role": role}
                        for attempt in attempts if isinstance(attempt, dict)
                    )
                else:
                    settings = getattr(gateway, "settings", None)
                    if settings is not None:
                        outcome = "invalid_model_response" if isinstance(exc, ValueError) else "generation_error"
                        generation_calls.append({"provider": settings.provider, "model": settings.model,
                                                 "outcome": outcome, "task": "reasoning", "role": role})
                raise
            if isinstance(metadata, (tuple, list)):
                generation_calls.extend({**item, "task": "reasoning", "role": role}
                                        for item in metadata if isinstance(item, dict))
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
                                    retrieval_context=context, generation=tuple(generation_calls))
            except ModelTransportUnavailable:
                self.clear()
                response = ("مدل پاسخ‌گویی در دسترس نیست؛ نتیجه‌ای ارائه نشد."
                            if turn.message.language == "fa" else
                            "The model provider is unavailable; no answer was verified.")
                return SessionReply(replace(turn, status="backend_failure", response=response),
                                    retrieval_context=context, generation=tuple(generation_calls))
            except ValueError:
                result = {"status": "rejected", "issues": ["model_generation_failed"]}
            except Exception:
                self.clear()
                response = ("تولید پاسخ با خطای داخلی روبه‌رو شد؛ نتیجه‌ای ارائه نشد."
                            if turn.message.language == "fa" else
                            "Answer generation failed internally; no result was verified.")
                return SessionReply(replace(turn, status="backend_failure", response=response),
                                    retrieval_context=context, generation=tuple(generation_calls))
        else:
            result = {"status": "rejected", "issues": ["nested_event_loop_not_allowed"]}
        candidate = result.get("candidate")
        issues = validate_retrieval_candidate(candidate, context) if result.get("status") == "verified" else [
            "analysis_validation_failed"]
        if any(issue in {
                "Cited evidence leaves inclusion unresolved; do not assert inclusion or exclusion.",
                "Response does not address the explicit quoted query and its cited evidence.",
        } for issue in issues):
            language = "fa" if turn.message.language == "fa" else "en"
            qualified = qualified_unresolved_candidate(candidate, context, language=language)
            if qualified is not None:
                qualified_issues = validate_retrieval_candidate(qualified, context)
                if not qualified_issues:
                    result = {**result, "answer": qualified["answer"], "candidate": qualified}
                    candidate = qualified
                    issues = []
        if result.get("status") == "verified" and not issues and context.data_json is not None:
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
        if result.get("status") == "verified":
            diagnostics = _safe_retrieval_diagnostic_codes(issues)
        else:
            allowed_diagnostics = {
                "evidence_reference_invalid", "numeric_grounding_failed",
                "classification_validation_failed", "response_budget_exceeded",
                "analyst_contract_invalid", "evidence_completeness_failed",
                "analysis_validation_failed", "critic_contract_invalid", "critic_rejected",
            }
            diagnostics = tuple(sorted({code for code in result.get("diagnostic_codes", [])
                                        if code in allowed_diagnostics})) or ("analysis_validation_failed",)
        return SessionReply(replace(turn, status="rejected", response=response), retrieval_context=context,
                            generation=tuple(generation_calls),
                            diagnostics=diagnostics)
