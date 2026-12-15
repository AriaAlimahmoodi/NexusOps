"""Source-level conversational interface. Instances belong to a trusted caller's session."""
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from tools.conversation_semantics import SemanticRequest, resolve_goal
from tools.conversation_constraint_evidence import preserves_material_constraints
import re
import unicodedata
from uuid import uuid4

from tools.analytical_access import AnalyticalAccess, ReadRequest, ReadResult
from tools.dataset_registry import get_operational_alias
from tools.conversation_identity import StudentIdentityAccess, StudentIdentityResult
from tools.conversation_memory import ConversationOwners, PreferenceMemory, STYLES
from tools.conversation_gateway import Classification, ModelGateway, ModelProtectedIdentityError, ModelRateLimitError

VERSION = "nexusops.conversation.v1"
_TRANSLATION = str.maketrans("يك۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "یک01234567890123456789")
_PROTECTED = re.compile(r'("[^"]*"|«[^»]*»|`[^`]*`|[A-Za-z][A-Za-z0-9_+#.\-]*[۰-۹٠-٩][\w.\-]*)')
_PERSIAN = re.compile(r"[\u0621-\u064a\u067e\u0686\u0698\u06af\u06a9\u06cc]")


@dataclass(frozen=True)
class Message:
    original: str
    normalized: str
    language: str

    @classmethod
    def parse(cls, raw: str):
        if not isinstance(raw, str) or not raw.strip() or len(raw) > 4000:
            raise ValueError("Expected 1–4000 characters.")
        if any(unicodedata.category(c) in {"Cc", "Cf"} and c not in "\t\r\n\u200c" for c in raw):
            raise ValueError("Unsupported control character.")
        parts = _PROTECTED.split(raw)
        for i in range(0, len(parts), 2):
            parts[i] = re.sub(r"\s+", " ", parts[i].translate(_TRANSLATION).replace("\u200c", " "))
        normalized = "".join(parts).strip()
        if not normalized:
            raise ValueError("Empty message.")
        return cls(raw, normalized, "fa" if _PERSIAN.search(raw) else "en")


@dataclass(frozen=True)
class Turn:
    conversation_id: str
    message: Message
    intent: str
    status: str
    response: str
    model_call: Classification | None = None
    handoff: ReadRequest | None = None
    evidence: ReadResult | None = None
    request_id: str = field(default_factory=lambda: uuid4().hex)
    version: str = VERSION
    semantic: SemanticRequest | None = None
    rate_limited: bool = False
    retry_after_seconds: float | None = None


# Deterministic whole-turn dialogue acts. No substring can initiate a data read.
_ACTS = {
    "greeting": {"hello", "hi", "hey", "سلام", "درود", "سلام وقت بخیر"},
    "thanks": {"thanks", "thank you", "ممنون", "مرسی", "سپاس"},
    "identity": {"who are you", "خودت رو معرفی کن", "تو کی هستی", "شما کی هستید"},
    "cancel": {"cancel", "never mind", "لغو", "بی خیال"},
}
_REPLIES = {
    "greeting": ("Hello! What would you like to explore?", "سلام! دوست داری چه موضوعی رو بررسی کنیم؟"),
    "thanks": ("You're welcome.", "خواهش می‌کنم."),
    "identity": ("I'm NexusOps, an AI assistant specializing in university education and labor-market analysis.",
                 "من NexusOps هستم، دستیار هوش مصنوعی در زمینه آموزش دانشگاهی و تحلیل بازار کار."),
    "cancel": ("We can start a new topic.", "می‌تونیم موضوع تازه‌ای رو شروع کنیم."),
    "clarify": ("What question would you like to answer, and about which data?",
                "درباره کدام داده چه پرسشی داری؟"),
    "resume": ("Which earlier question should we resume?", "کدام پرسش قبلی را ادامه دهیم؟"),
    "general": ("What would you like to discuss?", "دوست داری درباره چه چیزی صحبت کنیم؟"),
    "clarification": ("Which part should I explain?", "کدام بخش را توضیح بدهم؟"),
    "correction": ("Which detail should I correct?", "کدام جزئیات را اصلاح کنم؟"),
    "capabilities": ("I can count documents in operational datasets. Forecasting is deferred.",
                     "می‌توانم اسناد منابع عملیاتی را بشمارم. پیش‌بینی هنوز در دسترس نیست."),
    "forecast": ("Forecasting is deferred.", "پیش‌بینی هنوز در دسترس نیست."),
    "analysis": ("Which measure and dataset should I use?", "کدام شاخص و مجموعه داده مدنظرته؟"),
    "provider_failure": ("The language service is unavailable.", "سرویس پردازش زبان در دسترس نیست."),
    "abstain": ("I couldn't resolve that request. You can start a new topic.",
                "منظور این درخواست برایم روشن نشد. می‌تونی موضوع تازه‌ای رو شروع کنی."),
}


def _authoritative_dialogue(act, language, *, reader_available):
    """Render system facts from trusted application policy, not model prose."""
    fa = language == "fa"
    if act == "identity":
        return ("من NexusOps، دستیار هوش مصنوعی برای آموزش دانشگاهی و تحلیل بازار کار هستم."
                if fa else "I am NexusOps, an AI assistant for university education and labor market analysis.")
    if act == "capabilities":
        if fa:
            availability = ("درخواست‌های معتبر شمارش، بازیابی و گروه‌بندی داده‌های ثبت‌شده را به مسیر خواندن هدایت می‌کنم."
                            if reader_available else "می‌توانم درخواست شمارش، بازیابی و گروه‌بندی منابع ثبت‌شده را آماده کنم؛ خواندن داده در این نشست در دسترس نیست.")
            return availability + " تغییر داده و پیش‌بینی آینده در این مسیر در دسترس نیست."
        availability = ("I can route validated count, retrieval and grouping requests on registered datasets to the read service."
                        if reader_available else "I can prepare validated count, retrieval and grouping requests on registered datasets; the read service is unavailable in this session.")
        return availability + " Write operations are not supported here. Forecasting is not available."
    if act == "forecast":
        return ("پیش‌بینی در دسترس نیست و برای نسخهٔ V1.1 در نظر گرفته شده است."
                if fa else "Forecasting is deferred to V1.1.")
    if act == "abstain":
        return "این درخواست خارج از قابلیت‌های تأییدشدهٔ NexusOps است." if fa else "This request is outside the verified capabilities of NexusOps."
    return None


_BOUNDARY_RESPONSES = {
    "deferred": ("This capability is planned for V1.1.", "این قابلیت برای نسخهٔ V1.1 در نظر گرفته شده است."),
    "semantic_failure": ("I couldn't interpret the request reliably. Please rephrase it.",
                         "نتوانستم درخواست را با اطمینان تفسیر کنم. لطفاً آن را بازنویسی کنید."),
    "invalid_request": ("This analytical request contains an invalid operation or parameter.",
                        "این درخواست تحلیلی عملیات یا پارامتر نامعتبری دارد."),
    "unresolved_entity": ("I couldn't verify the requested entity. Please check its name or identifier.",
                          "نتوانستم موجودیت درخواستی را تأیید کنم. لطفاً نام یا شناسهٔ آن را بررسی کنید."),
    "unauthorized": ("You are not authorized to make this request.", "شما مجوز انجام این درخواست را ندارید."),
    "backend_failure": ("The data service could not complete the read. No verified result is available.",
                         "سرویس داده نتوانست خواندن را کامل کند. نتیجهٔ تأییدشده‌ای در دسترس نیست."),
    "insufficient_data": ("The read returned no records for this request.", "خواندن داده برای این درخواست رکوردی برنگرداند."),
}


def _boundary_response(status, language):
    return _BOUNDARY_RESPONSES[status][language == "fa"]


@dataclass
class DialogueState:
    pending: tuple[str, ...] = ()
    last_goals: tuple[str, ...] = ()
    result_trace: str | None = None
    needs_clarification: bool = False


class Conversation:
    def __init__(self, authorized_gateway: ModelGateway | None = None, access: AnalyticalAccess | None = None,
                 clock=lambda: datetime.now(timezone.utc), *, identity_access: StudentIdentityAccess | None = None):
        self.clock = clock
        self.identity_access = identity_access
        self.memory: PreferenceMemory | None = None
        self.access = access
        self.gateway = authorized_gateway
        self.conversation_id = uuid4().hex
        self.state = DialogueState()

    @classmethod
    def authenticated(cls, owners: ConversationOwners, credential: str, **services):
        memory = owners.authenticate(credential)
        instance = cls(**services)
        instance.memory = memory
        return instance

    def resolve_student_identity(self, person_id: str, episode_id: str | None = None) -> StudentIdentityResult:
        """Handle protected opaque identifiers locally for an authenticated session."""
        if self.memory is None or self.identity_access is None:
            return StudentIdentityResult("unauthorized")
        return self.identity_access.resolve(self.memory.authenticated_owner, person_id, episode_id)

    def _memory_control(self, key: str, message: Message):
        operations = {"enable memory": "enable", "فعال کردن حافظه": "enable",
                      "disable memory": "disable", "غیرفعال کردن حافظه": "disable",
                      "forget my style": "forget", "سبکم را فراموش کن": "forget",
                      "what is my style": "inspect", "سبک من چیست": "inspect"}
        style = re.fullmatch(r"(?:remember my style as|سبک من را ذخیره کن) (\w+)", key)
        operation = "remember" if style else operations.get(key)
        named = re.fullmatch(r"(remember|recall|forget) my (language|study level|reviewed metric|reviewed relationship)(?: as ([a-z0-9_]+))?", key)
        if named:
            operation = "named"
        if not operation:
            return None
        fa = message.language == "fa"
        if self.memory is None:
            return Turn(self.conversation_id, message, "memory", "unauthorized",
                        "احراز هویت لازم است." if fa else "Authentication required.")
        request_id = uuid4().hex
        try:
            if operation == "named":
                verb, label, value = named.groups()
                name = label.replace(" ", "_")
                kind = {"language": "preference", "study_level": "fact"}.get(name, "episode")
                if verb == "remember":
                    self.memory.remember(kind, name, value, self.conversation_id, request_id)
                    answer = "Saved."
                elif value:
                    raise ValueError("Unexpected value.")
                elif verb == "forget":
                    answer = "Forgotten." if self.memory.forget_named(kind, name) else "No saved value."
                else:
                    answer = self.memory.recall(kind, name) or "No saved value."
            elif operation == "remember":
                if style[1] not in STYLES:
                    raise ValueError()
                self.memory.remember_style(style[1], self.conversation_id, request_id)
                answer = "سبک ذخیره شد." if fa else "Style saved."
            elif operation == "inspect":
                row = self.memory.inspect()
                answer = row["style"] if row else ("سبکی ذخیره نشده." if fa else "No saved style.")
            elif operation == "forget":
                removed = self.memory.forget()
                answer = ("سبک حذف شد." if fa else "Style forgotten.") if removed else (
                    "سبکی ذخیره نشده." if fa else "No saved style.")
            else:
                if operation == "enable":
                    self.memory.enable()
                else:
                    self.memory.disable()
                answer = ("تنظیم حافظه به‌روز شد." if fa else "Memory setting updated.")
        except (ValueError, PermissionError):
            return Turn(self.conversation_id, message, "memory", "rejected",
                        "درخواست ذخیره پذیرفته نشد." if fa else "Memory change rejected.")
        return Turn(self.conversation_id, message, "memory", "success", answer, request_id=request_id)

    def respond(self, raw: str, *, previous_goal=None) -> Turn:
        return self._respond_with_turn(raw, previous_goal=previous_goal)

    def respond_with_proposal(self, raw: str, proposal: str, *, previous_goal=None) -> Turn:
        """Consume untrusted n8n model content through the canonical validator and resolver."""
        if not isinstance(proposal, str) or len(proposal.encode("utf-8")) > 65536:
            raise ValueError("Invalid semantic proposal.")
        if self.gateway is None or not callable(getattr(self.gateway, "classify_proposal", None)):
            raise ValueError("Canonical proposal validation is unavailable.")
        return self._respond_with_turn(raw, previous_goal=previous_goal, proposal_input=proposal)

    def _respond_with_turn(self, raw: str, *, previous_goal=None, proposal_input=None) -> Turn:
        context = None
        if previous_goal is not None and previous_goal.read is not None:
            read = previous_goal.read
            context = {"dataset":read.dataset, "operation":read.operation,
                       "filter_fields":sorted({condition.field for condition in read.filters})}
        turn = self._respond(raw, context=context, proposal_input=proposal_input)
        now = self.clock()
        resolved_goals = ()
        if turn.model_call and "unsupported" in turn.model_call.intents:
            response = _authoritative_dialogue("abstain", turn.message.language, reader_available=False)
            turn = replace(turn, status="unsupported", response=response, handoff=None)
            return replace(turn, semantic=SemanticRequest.from_turn(turn, now))
        if turn.model_call and turn.model_call.goals:
            scoped_multi_goal = len(turn.model_call.goals) > 1
            goals = tuple(resolve_goal(proposal, turn.message.original, now, self.access,
                                       require_goal_span=scoped_multi_goal,
                                       previous_goal=previous_goal if len(turn.model_call.goals) == 1 else None)
                          for proposal in turn.model_call.goals)
            resolved_goals = goals
            analytical = {"analysis", "count", "rank", "compare", "forecast"}
            covered_values = {item.get("value") for proposal in turn.model_call.goals
                              for item in proposal.get("filters", ()) if isinstance(item, dict)
                              and isinstance(item.get("value"), str)} if all(
                                  isinstance(proposal.get("filters", []), list) for proposal in turn.model_call.goals
                              ) else set()
            covered_periods = {proposal.get("date_span") for proposal in turn.model_call.goals
                               if isinstance(proposal.get("date_span"), str)}
            covered_sources = {
                proposal.get("source")
                for proposal, goal in zip(turn.model_call.goals, goals)
                if goal.planner_ready and isinstance(proposal.get("source"), str)
            }
            from tools.conversation_semantics import resolved_schema_mentions
            covered_schema_mentions = set()
            for proposal, goal in zip(turn.model_call.goals, goals):
                covered_schema_mentions.update(
                    resolved_schema_mentions(
                        turn.model_call.entities, proposal, goal
                    )
                )

            from tools.conversation_gateway import source_span
            evidence = [item["evidence"] for proposal, goal in zip(turn.model_call.goals, goals)
                        if goal.planner_ready for item in proposal.get("filters", [])
                        if isinstance(item, dict) and isinstance(item.get("evidence"), str)]
            evidence.extend(covered_periods)
            def _literal_span_covers(literal, span):
                try:
                    source_span(literal, span)
                    return True
                except ValueError:
                    return False
            def covered_constraint(span):
                return any(_literal_span_covers(literal, span) for literal in evidence)
            consistent = (preserves_material_constraints(
                              turn.message.original, turn.model_call.goals, goals, now)
                          and {goal.intent for goal in goals} == analytical.intersection(turn.model_call.intents)
                          and set(turn.model_call.entities) <=
                              (covered_values | covered_sources | covered_schema_mentions)
                          and all(any(_literal_span_covers(literal, span) for literal in covered_periods)
                                  for span in turn.model_call.periods)
                          and all(covered_constraint(span) for span in turn.model_call.constraints))
            if any(goal.status == "unauthorized" for goal in goals):
                turn = replace(turn, status="unauthorized", handoff=None,
                               response=_boundary_response("unauthorized", turn.message.language))
            elif consistent and len(goals) == 1:
                goal, = goals
                if goal.status == "ready":
                    answer = ("درخواست آماده است." if turn.message.language == "fa" else "Request prepared.")
                    turn = replace(turn, status="ready", handoff=goal.read, response=answer)
                elif goal.status == "deferred":
                    turn = replace(turn, status="deferred", response=_boundary_response("deferred", turn.message.language))
            elif not consistent:
                turn = replace(turn, status="needs_clarification", handoff=None,
                               response=_boundary_response("semantic_failure", turn.message.language))
            elif all(goal.status in {"ready", "deferred"} for goal in goals):
                status = "ready" if all(goal.status == "ready" for goal in goals) else "deferred"
                turn = replace(turn, status=status, response=(
                    "درخواست‌ها تفسیر شدند." if turn.message.language == "fa" else "The analytical requests are prepared."))
            if consistent and turn.status == "needs_clarification":
                issues = {goal.issue for goal in goals if goal.issue}
                if "entity_unresolved" in issues:
                    status = "unresolved_entity"
                elif any(issue in issues for issue in ("invalid_group_keys", "unsupported_sort_field",
                                                       "incompatible_read_parameters", "metric_not_applicable",
                                                       "relationship_not_applicable")):
                    status = "invalid_request"
                elif issues & {"invalid_source_scope", "invalid_filter", "misplaced_temporal_filter",
                               "unverified_limit", "incompatible_intent_operation"}:
                    status = "semantic_failure"
                else:
                    status = None
                if status:
                    turn = replace(turn, status=status, handoff=None, response=_boundary_response(status, turn.message.language))
        semantic = SemanticRequest.from_turn(turn, now, resolved_goals=resolved_goals)
        return replace(turn, semantic=semantic)

    def _respond(self, raw: str, *, context=None, proposal_input=None) -> Turn:
        message = Message.parse(raw)
        key = message.normalized.casefold().rstrip("؟?!.,، ").strip()
        memory_turn = self._memory_control(key, message)
        if memory_turn:
            return memory_turn
        act = next((name for name, phrases in _ACTS.items() if key in phrases), None) if self.gateway is None else None
        count = re.fullmatch(r"(?:count documents in|تعداد اسناد در) ([a-z][a-z0-9_]+)[؟?]?", message.normalized)
        if count:
            self.state.needs_clarification = False
            dataset = count[1]
            fa = message.language == "fa"
            try:
                get_operational_alias(dataset)
            except ValueError:
                return Turn(self.conversation_id, message, "count", "invalid_scope",
                            "منبع عملیاتی شناخته نشد." if fa else "Unknown operational source.")
        if count and self.gateway is None:
            request = ReadRequest(dataset, "count")
            if self.access is None:
                return Turn(self.conversation_id, message, "count", "ready",
                            "درخواست شمارش آماده است." if fa else "Count request prepared.", handoff=request)
            result = self.access.execute(request)
            total = result.data.get("total_documents")
            if result.status == "success" and result.complete and type(total) is int:
                self.state.result_trace = result.trace_id
                answer = (f"{dataset} ({result.classification}): {total} سند." if fa else
                          f"{dataset} ({result.classification}): {total} documents.")
                return Turn(self.conversation_id, message, "count", "verified", answer, handoff=request, evidence=result)
            return Turn(self.conversation_id, message, "count", "data_unavailable",
                        "نتیجه تأیید نشد." if fa else "No verified result.", handoff=request)
        # Identity-specific data access requires a separate authorized local boundary.
        # Explicitly labeled identifiers must never be included in an external prompt.
        if re.search(r"(?<!\w)(?:person[_ -]id|student[_ -]id|degree[_ -]episode[_ -]id|"
                     r"episode[_ -]id|شناسه دانشجو|شماره دانشجویی|شناسه دوره تحصیلی)(?!\w)|"
                     r"(?<!\w)(?:st|stu|person|episode)[_-][a-z0-9_-]*[0-9][a-z0-9_-]*(?!\w)", key):
            return Turn(self.conversation_id, message, "analysis", "unauthorized",
                        "دسترسی به شناسه‌های شخصی فعال نیست." if message.language == "fa" else
                        "Lookup by personal identifier requires authorized access.")
        model_call = None
        if act is None and self.gateway is not None:
            try:
                if proposal_input is not None:
                    validate = getattr(self.gateway, "classify_proposal", None)
                    if validate is None:
                        raise ValueError("Canonical proposal validation is unavailable.")
                    model_call = validate(message.original, proposal_input, context=context)
                else:
                    contextual = getattr(self.gateway, "classify_with_context", None)
                    model_call = contextual(message.original, context) if context and contextual else self.gateway.classify(message.original)
                act = model_call.intent if model_call.intent != "unknown" else None
            except ModelProtectedIdentityError:
                return Turn(self.conversation_id, message, "analysis", "unauthorized",
                            _boundary_response("unauthorized", message.language))
            except ModelRateLimitError as exc:
                return Turn(self.conversation_id, message, "provider_failure", "infrastructure_failure",
                            "سهمیهٔ سرویس زبان موقتاً محدود است." if message.language == "fa" else
                            "The language service is rate limited.",
                            rate_limited=True, retry_after_seconds=exc.retry_after)
            except ValueError:
                return Turn(self.conversation_id, message, "clarify", "semantic_failure",
                            _boundary_response("semantic_failure", message.language))
            except RuntimeError:
                act = "provider_failure"
        goals = model_call.intents if model_call else ((act,) if act else ())
        if act == "unsupported":
            act = "abstain"
        if act in {"compare", "rank", "count"}:
            act = "analysis"
        if act == "cancel":
            self.state.pending = ()
            self.state.result_trace = None
        elif act == "resume" and self.state.last_goals:
            self.state.pending = self.state.last_goals
        elif goals and act not in {"clarification", "correction"}:
            self.state.pending = tuple(g for g in goals if g in {"analysis", "rank", "compare"})
            self.state.last_goals = goals
        if act == "analysis" and self.gateway is None and self.state.needs_clarification:
            act = "abstain"
        if act is None:
            act = "abstain" if self.state.needs_clarification else "clarify"
        self.state.needs_clarification = act in {"analysis", "clarify"}
        status = {"analysis": "needs_clarification", "forecast": "deferred",
                  "provider_failure": "infrastructure_failure", "clarify": "needs_clarification", "abstain": "unsupported"}.get(act, "general")
        language = int(message.language == "fa")
        replies = [act]
        for goal in goals[1:]:
            label = {"compare": "analysis", "rank": "analysis", "count": "analysis", "unknown": "clarify", "unsupported": "abstain"}.get(goal, goal)
            if label in _REPLIES and label not in replies:
                replies.append(label)
        # Only analytical pending goals may block an analytical action; an
        # independent identity/capability question cannot become a data read.
        authoritative = (_authoritative_dialogue(act, message.language, reader_available=self.access is not None)
                         if not model_call or set(model_call.intents) <= {"identity", "capabilities", "forecast", "unsupported"}
                         else None)
        if self.state.pending and authoritative is None:
            status = "needs_clarification"
        # Natural dialogue is generated by the configured model; fixed status
        # messages are reserved for unavailable services and legacy offline mode.
        if authoritative is not None:
            response = authoritative
        elif model_call and not set(model_call.intents) & {"analysis", "count", "rank", "compare", "forecast"}:
            response = model_call.reply or ""
        else:
            response = " ".join(_REPLIES[label][language] for label in replies)
        return Turn(self.conversation_id, message, act, status, response, model_call)
