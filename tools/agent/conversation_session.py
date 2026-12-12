"""Internal Phase 4 dialogue/execution boundary; no production route or new analytics."""
from copy import deepcopy
from dataclasses import dataclass, replace

from tools.agent.semantic_execution import ExecutionOutcome, SemanticExecution
from tools.conversation import Conversation, Turn


@dataclass(frozen=True)
class SessionReply:
    turn: Turn
    execution: ExecutionOutcome | None = None


class ConversationSession:
    """One trusted caller owns one session. Evidence stays local and transient."""

    def __init__(self, conversation: Conversation):
        self.conversation = conversation
        self._last_verified: SessionReply | None = None

    def recall_last_verified(self) -> SessionReply | None:
        """Explicit local recall, not a fresh read or an external model prompt."""
        return deepcopy(self._last_verified)

    def clear(self) -> None:
        self._last_verified = None
        self.conversation.state.result_trace = None

    def respond(self, text: str) -> SessionReply:
        turn = self.conversation.respond(text)
        if turn.intent == "cancel" or turn.semantic and "cancel" in turn.semantic.intents:
            self.clear()
            return SessionReply(turn)
        if turn.status == "verified" and turn.evidence is not None:
            reply = SessionReply(turn)
            self._last_verified = deepcopy(reply)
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
        heading = (("نتیجه تأییدشده:" if verified else "نتیجه کامل تأیید نشد:") if fa else
                   ("Verified result:" if verified else "No complete verified result:"))
        reply = SessionReply(replace(turn, status="verified" if verified else outcome.status,
                                    response="\n".join([heading, *lines])), outcome)
        if verified:
            self._last_verified = deepcopy(reply)
            self.conversation.state.result_trace = outcome.trace_id
        return reply
