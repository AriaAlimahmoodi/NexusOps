"""Opt-in HTTP boundary for authenticated V1 conversations."""
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic

from tools.agent.conversation_session import ConversationSession
from tools.conversation import Conversation
from tools.conversation_memory import ConversationOwners

_NO_PROPOSAL = object()


@dataclass
class ActiveConversation:
    owner: str
    session: ConversationSession
    expires: float
    lock: Lock = field(default_factory=Lock)


class SerializedGateway:
    """Bound gateway contention across distinct conversations in this process."""

    def __init__(self, delegate):
        self.delegate = delegate
        self.lock = Lock()

    @property
    def settings(self):
        return getattr(self.delegate, "settings", None)

    def classify(self, text):
        return self._invoke(self.delegate.classify, text)

    def classify_with_context(self, text, context):
        method = getattr(self.delegate, "classify_with_context", None)
        return self._invoke(method, text, context) if method else self.classify(text)

    def classify_proposal(self, text, proposal, *, context=None, previous_goal=None):
        method = getattr(self.delegate, "classify_proposal", None)
        if method is None:
            raise ValueError("Canonical proposal validation is unavailable.")
        # Proposal validation uses an isolated gateway copy and performs no
        # inference. It must not be rejected while another session uses a model.
        return method(text, proposal, context=context, previous_goal=previous_goal)

    def generate_structured(self, messages, response_format):
        method = getattr(self.delegate, "generate_structured", None)
        if method is None:
            raise RuntimeError("Structured model generation is unavailable.")
        return self._invoke(method, messages, response_format)

    def generate_structured_with_metadata(self, messages, response_format):
        method = getattr(self.delegate, "generate_structured", None)
        if method is None:
            raise RuntimeError("Structured model generation is unavailable.")

        def invoke():
            try:
                content = method(messages, response_format)
            except Exception as exc:
                attempts = getattr(self.delegate, "last_attempts", ())
                settings = getattr(self.delegate, "settings", None)
                if not attempts and settings is not None:
                    outcome = "invalid_model_response" if isinstance(exc, ValueError) else "generation_error"
                    attempts = ({"provider": settings.provider, "model": settings.model,
                                 "outcome": outcome},)
                safe_keys = ("provider", "model", "reason", "outcome", "http_status", "transport_error_code", "response_error_code",
                             "provider_error_code", "provider_error_type", "input_tokens", "output_tokens")
                # Attach a call-local snapshot while the serialization lock is
                # still held so another session cannot overwrite attribution.
                try:
                    setattr(exc, "_nexusops_generation_attempts", tuple(
                        {key: attempt[key] for key in safe_keys if key in attempt}
                        for attempt in attempts if isinstance(attempt, dict)
                    ))
                except Exception:
                    pass
                raise
            attempts = getattr(self.delegate, "last_attempts", ())
            if not attempts:
                settings = getattr(self.delegate, "settings", None)
                attempts = (({"provider": settings.provider, "model": settings.model,
                              "outcome": "model_response"},) if settings else ())
            metadata = tuple({key: attempt[key] for key in ("provider", "model", "reason", "outcome",
                                                             "input_tokens", "output_tokens")
                              if key in attempt} for attempt in attempts if isinstance(attempt, dict))
            return content, metadata

        return self._invoke(invoke)

    def _invoke(self, method, *args, **kwargs):
        if not self.lock.acquire(timeout=1):
            raise RuntimeError("The language service is busy.")
        try:
            return method(*args, **kwargs)
        finally:
            self.lock.release()


class ConversationService:
    def __init__(self, owners: ConversationOwners, *, access, gateway=None, analysis_gateway=None,
                 ttl=1800, capacity=128, clock=monotonic):
        self.owners = owners
        self.access = access
        self.gateway = SerializedGateway(gateway) if gateway is not None else None
        self.analysis_gateway = (SerializedGateway(analysis_gateway)
                                 if analysis_gateway is not None else self.gateway)
        self.ttl = ttl
        self.capacity = capacity
        self.clock = clock
        self._active: dict[str, ActiveConversation] = {}
        self._lock = Lock()

    def archive_transcript(self, credential, session_id):
        memory = self.owners.authenticate(credential)
        with self._lock:
            active = self._active.get(session_id)
            if active is None or active.owner != memory.authenticated_owner or active.expires <= self.clock():
                raise LookupError("Conversation unavailable.")
            if not active.lock.acquire(blocking=False):
                raise BlockingIOError("Conversation is busy.")
        try:
            memory.archive_transcript(session_id, active.session.transcript_snapshot())
            return memory.read_transcript(session_id)
        finally:
            active.lock.release()

    def respond(self, credential, question, session_id=""):
        return self._respond(credential, question, session_id, proposal=_NO_PROPOSAL)

    def respond_with_proposal(self, credential, question, proposal, session_id=""):
        """Use a validated external proposal in the existing owner-bound session."""
        # n8n supplies an opaque chat session ID. On the first authenticated
        # handoff, bind it to a server-owned Conversation; later turns still
        # require the same authenticated owner. Other routes keep the stricter
        # server-issued-ID behavior.
        return self._respond(credential, question, session_id, proposal=proposal,
                             allow_new_session=bool(session_id))

    def recover_explicit_followup(self, credential, question, session_id):
        """Recover one safe follow-up from an existing owner's verified session only."""
        memory = self.owners.authenticate(credential)
        if not isinstance(session_id, str) or not session_id:
            raise LookupError("Conversation unavailable.")
        owner = memory.authenticated_owner
        with self._lock:
            active = self._active.get(session_id)
            if active is None or active.owner != owner or active.expires <= self.clock():
                raise LookupError("Conversation unavailable.")
            if not active.lock.acquire(blocking=False):
                raise BlockingIOError("Conversation is busy.")
        try:
            return active.session.respond_with_followup_recovery(question)
        finally:
            with self._lock:
                active.expires = self.clock() + self.ttl
                active.lock.release()

    def _respond(self, credential, question, session_id, *, proposal, allow_new_session=False):
        # Authenticate every call. A conversation ID carries no authorization.
        memory = self.owners.authenticate(credential)
        owner = memory.authenticated_owner
        with self._lock:
            now = self.clock()
            self._active = {key: session for key, session in self._active.items()
                            if session.expires > now or session.lock.locked()}
            if session_id:
                active = self._active.get(session_id)
                if active is None and allow_new_session:
                    if len(self._active) >= self.capacity:
                        raise OverflowError("Conversation capacity reached.")
                    conversation = Conversation(self.gateway, self.access)
                    conversation.conversation_id = session_id
                    conversation.memory = memory
                    active = ActiveConversation(
                        owner, ConversationSession(conversation, analysis_gateway=self.analysis_gateway,
                                                   clock=self.clock), now + self.ttl)
                    self._active[session_id] = active
                elif active is None or active.owner != owner or active.expires <= now:
                    raise LookupError("Conversation unavailable.")
            else:
                if len(self._active) >= self.capacity:
                    raise OverflowError("Conversation capacity reached.")
                conversation = Conversation(self.gateway, self.access)
                conversation.memory = memory
                active = ActiveConversation(
                    owner, ConversationSession(conversation, analysis_gateway=self.analysis_gateway,
                                               clock=self.clock), now + self.ttl)
                self._active[conversation.conversation_id] = active
            if not active.lock.acquire(blocking=False):
                raise BlockingIOError("Conversation is busy.")
        try:
            if proposal is _NO_PROPOSAL:
                return active.session.respond(question)
            return active.session.respond_with_proposal(question, proposal)
        finally:
            with self._lock:
                active.expires = self.clock() + self.ttl
                active.lock.release()
