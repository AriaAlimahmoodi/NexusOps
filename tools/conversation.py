"""Source-level conversational interface. Instances belong to a trusted caller's session."""
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
import json
from tools.conversation_semantics import SemanticRequest, resolve_goal
from tools.conversation_constraint_evidence import (
    is_anaphoric_count_followup, is_elliptical_year_followup, preserves_material_constraints,
)
import re
import unicodedata
from uuid import uuid4

from tools.analytical_access import ReadService, ReadRequest, ReadResult
from tools.dataset_registry import get_operational_alias
from tools.conversation_identity import StudentIdentityAccess, StudentIdentityResult
from tools.conversation_memory import ConversationOwners, PreferenceMemory, STYLES
from tools.conversation_gateway import Classification, ModelProtectedIdentityError, ModelRateLimitError
from tools.conversation_gateway import ModelGateway as ModelGateway
from typing import Protocol

VERSION = "nexusops.conversation.v1"
_TRANSLATION = str.maketrans("يك۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "یک01234567890123456789")
_PROTECTED = re.compile(r'("[^"]*"|«[^»]*»|`[^`]*`|[A-Za-z][A-Za-z0-9_+#.\-]*[۰-۹٠-٩][\w.\-]*)')
_PERSIAN = re.compile(r"[\u0621-\u064a\u067e\u0686\u0698\u06af\u06a9\u06cc]")
_UNBOUND_COUNT_ANAPHOR = re.compile(
    r"^\s*(?:(?:so|then|and)\s+)?(?:"
    r"how\s+many(?:\s+(?:are\s+there|is\s+there|are\s+they))?|"
    r"how\s+much(?:\s+is\s+it)?|what(?:'s|\s+is)\s+the\s+count|"
    r"تعداد(?:ش|شان|شون)?\s*(?:چنده|چقدر|چند(?:\s*تا(?:ست|ستش|ستند)?|ه|تا)?)|"
    r"چند(?:\s*تا)?\s+(?:هستند|هست|است|هستن)"
    r")\s*[؟?!.,،؛;]*\s*$",
    re.I,
)

_UNBOUND_NAMED_PLACEHOLDER = re.compile(
    r"(?:درس|مهارت|گروه|عبارت)\s+مشخصی(?!\w)|"
    r"(?:درس|مهارت|گروه|عبارت|بازه[ٔ‌\s]*ی?\s*پیگیری)\s+مشخص(?:‌|\s*)شده|"
    r"بازه[ٔ‌\s]*ی?\s*پیگیری\s+مشخص(?!\w)|"
    r"(?:درس|مهارت|گروه|عبارت|بازه(?:‌|\s*)ی?\s*پیگیری)\s+مشخص(?!\w)|"
    r"یک\s+(?:درس|مهارت|گروه|عبارت)(?=\s+(?:در|از|را|چقدر|چند|کدام)\b|[؟?!.,]|$)|"
    r"درباره(?:‌|\s*)ی?\s+آن\s+(?:درس|مهارت|گروه)(?!\w)", re.I,
)


def _missing_metric_slots(message):
    """Ask for only the slots explicitly left unspecified by the user."""
    text = message.normalized
    if message.language != "fa":
        return None
    if re.search(r"دو\s+ماه\s+مشخص", text) and re.search(r"سهم|رشد|تقاضا", text):
        skill = re.search(r"(?:یک\s+مهارت|مهارت\s+مشخص)", text)
        return ("نام مهارت و دو ماه موردنظر را مشخص کنید." if skill else
                "دو ماه موردنظر را با ماه و سال مشخص کنید.")
    if re.search(r"میانگین.{0,30}امتیاز\s+ماهانه", text) and not re.search(
            r"\b(?:19|20)[0-9]{2}\b|سال\s+[0-9]{4}", text):
        return "بازهٔ ماه‌ها و تعریف امتیاز تقاضای موردنظر را مشخص کنید."
    if re.search(r"عبارت\s+مشخص(?:ی|\s*شده)?", text) and re.search(r"جست|شاهد", text):
        return "عبارت دقیق جست‌وجو در منابع برنامهٔ درسی را وارد کنید."
    from tools.literal_academic_intent import literal_gap_ranking
    if (not literal_gap_ranking(message.original) and re.search(r"شکاف\s+مستند|کدام\s+مهارت", text)
            and re.search(r"بازار", text) and re.search(r"درسی", text)):
        return "نام مهارت موردنظر را برای مقایسهٔ فراوانی بازار و پوشش مستند درسی مشخص کنید."
    has_date = bool(re.search(r"\b(?:19|20)[0-9]{2}(?:-[0-9]{2}-[0-9]{2})?\b", text))
    if not has_date and re.search(r"(?:افراد|افرادِ)\s+متمایز|دانشجویان\s+بر\s+اساس\s+وضعیت", text):
        return "برای شمارش افراد و وضعیت آخرین مشاهده، تاریخ مرجع را مشخص کنید."
    if not has_date and re.search(r"(?:نرخ\s+اشتغال|چند\s+نفر.{0,35}(?:شغل\s+اول|شغل\s+نداشته|اطلاعات\s+پیگیری))", text):
        return "سال گروه فارغ‌التحصیلی و افق پیگیری موردنظر را مشخص کنید."
    return None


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

_AUTHORITATIVE_DIALOGUE_PATTERNS = (
    ("identity", re.compile(r"\b(?:who\s+are\s+you|what\s+is\s+your\s+(?:name|role))\b|"
                            r"(?:اسم\s+و\s+نقش\s+(?:تو|شما)\s+چیست|(?:نام|اسم)\s+(?:تو|شما)\s+چیست|"
                            r"نقش\s+(?:تو|شما)\s+چیست)", re.I)),
    ("capabilities", re.compile(r"\b(?:what\s+can\s+you\s+do|what\s+are\s+your\s+capabilities)\b|"
                                r"(?:چه\s+امکاناتی\s+(?:در\s+اختیار|داری)|قابلیت(?:ها|های)\s+(?:تو|شما))", re.I)),
)


def _deterministic_dialogue_act(key: str):
    # These are complete, low-risk control turns. Anchor every alternative so
    # a greeting or cancellation embedded in an analytical question cannot
    # suppress its model interpretation or data handoff.
    if re.fullmatch(
        r"(?:(?:سلام|درود)(?:\s+(?:وقت\s+بخیر|صبح\s+بخیر|عصر\s+بخیر|شب\s+بخیر))?"
        r"|صبح\s+بخیر|عصر\s+بخیر|شب\s+بخیر|hello|hi|hey|good\s+morning|good\s+afternoon)",
        key, re.I,
    ):
        return "greeting"
    if re.fullmatch(
        r"(?:(?:فعلا(?:ً)?\s+)?(?:بی\s+خیال|لغو|cancel|never\s+mind)"
        r"(?:\s+(?:این|آن)\s+موضوع)?)",
        key, re.I,
    ):
        return "cancel"
    exact = next((name for name, phrases in _ACTS.items() if key in phrases), None)
    if exact:
        return exact
    return next((name for name, pattern in _AUTHORITATIVE_DIALOGUE_PATTERNS if pattern.search(key)), None)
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


class ClassificationGateway(Protocol):
    def classify(self, text: str) -> Classification: ...


class Conversation:
    def __init__(self, authorized_gateway: ClassificationGateway | None = None, access: ReadService | None = None,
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
            if named is not None:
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
                if style is None or style[1] not in STYLES:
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

    def respond_with_explicit_followup_recovery(self, raw: str, *, previous_goal=None) -> Turn:
        """Resolve only a registered literal refinement; never call a model here."""
        message = Message.parse(raw)
        if previous_goal is None or self.gateway is None or not callable(
                getattr(self.gateway, "classify_proposal", None)):
            turn = Turn(self.conversation_id, message, "clarify", "needs_clarification",
                        "برای ادامه، درخواست را کامل‌تر بیان کنید." if message.language == "fa" else
                        "Please restate the request with the needed context.")
            return replace(turn, semantic=SemanticRequest.from_turn(turn, self.clock()))
        from tools.conversation_constraint_evidence import recover_explicit_followup_proposal
        recovered = recover_explicit_followup_proposal(raw, previous_goal)
        if recovered is None:
            turn = Turn(self.conversation_id, message, "clarify", "needs_clarification",
                        "این پیگیری به‌صورت ایمن قابل بازیابی نیست؛ درخواست را کامل‌تر بیان کنید."
                        if message.language == "fa" else
                        "This follow-up could not be safely recovered; please restate it with context.")
            return replace(turn, semantic=SemanticRequest.from_turn(turn, self.clock()))
        proposal = json.dumps({"dialogue_acts": [], "goals": [recovered], "reply": None},
                              ensure_ascii=False, separators=(",", ":"))
        return self._respond_with_turn(raw, previous_goal=previous_goal, proposal_input=proposal)

    def _respond_with_turn(self, raw: str, *, previous_goal=None, proposal_input=None) -> Turn:
        message = Message.parse(raw)
        missing = _missing_metric_slots(message)
        if missing is not None:
            turn = Turn(self.conversation_id, message, "clarify", "needs_clarification", missing)
            return replace(turn, semantic=SemanticRequest.from_turn(turn, self.clock()))
        # A document-count ranking cannot answer a documented alignment score.
        # The registered metric currently requires a single program and course.
        from tools.literal_academic_intent import literal_documented_ranking, literal_gap_ranking
        documented_ranking = literal_documented_ranking(raw)
        gap_ranking = literal_gap_ranking(raw)
        if (not documented_ranking and re.search(r"هم[\s‌]*ترازی\s+مستند|documented\s+(?:content\s+)?alignment", raw, re.I)
                and re.search(r"بیشترین|برتر|رتبه|top|rank", raw, re.I)):
            turn = Turn(self.conversation_id, message, "clarify", "needs_clarification",
                        "رتبه‌بندی هم‌ترازی مستند در این مسیر پشتیبانی نمی‌شود. "
                        "برای محاسبهٔ هم‌ترازی یک درس، شناسهٔ برنامه و درس را مشخص کنید."
                        if message.language == "fa" else
                        "Documented alignment ranking is unavailable on this path. "
                        "Specify a program and course to calculate one alignment.")
            return replace(turn, semantic=SemanticRequest.from_turn(turn, self.clock()))
        # A placeholder cannot authorize choosing an arbitrary record. An
        # explicit identifier or an owner-bound antecedent is required.
        if (previous_goal is None and _UNBOUND_NAMED_PLACEHOLDER.search(message.normalized)
                and not re.search(r"[a-z][a-z0-9_+#.-]*[0-9][a-z0-9_+#.-]*", message.original, re.I)):
            turn = Turn(self.conversation_id, message, "clarify", "needs_clarification",
                        "لطفاً نام یا شناسه و بازهٔ موردنظر را مشخص کنید." if message.language == "fa" else
                        "Please specify the intended record or time range.")
            return replace(turn, semantic=SemanticRequest.from_turn(turn, self.clock()))
        # An anaphoric count without an owner-bound verified antecedent has no
        # safe dataset or population. Ask which population is meant before the
        # model, planner, or analytical reader is invoked.
        if previous_goal is None and (_UNBOUND_COUNT_ANAPHOR.fullmatch(message.normalized)
                                      or is_elliptical_year_followup(message.normalized)
                                      or is_anaphoric_count_followup(message.normalized)):
            response = ("منظورتان تعداد کدام مجموعه یا داده است؟"
                        if message.language == "fa" else
                        "Which dataset or set of records do you mean?")
            turn = Turn(self.conversation_id, message, "clarify", "needs_clarification", response)
            return replace(turn, semantic=SemanticRequest.from_turn(turn, self.clock()))
        context = None
        if previous_goal is not None and previous_goal.read is not None:
            read = previous_goal.read
            context = {"dataset":read.dataset, "operation":read.operation,
                       "filter_fields":sorted({condition.field for condition in read.filters})}
        # A narrowly parsed, explicit refinement of the last verified count
        # can be validated without asking the model to restate the whole goal.
        # This also lets the authenticated backend safely recover if an upstream
        # model adapter rejects an otherwise recoverable delta before handoff.
        if previous_goal is not None and self.gateway is not None:
            validate = getattr(self.gateway, "classify_proposal", None)
            if callable(validate):
                from tools.conversation_constraint_evidence import recover_explicit_followup_proposal
                recovered = recover_explicit_followup_proposal(raw, previous_goal)
                if recovered is not None:
                    proposal_input = json.dumps(
                        {"dialogue_acts": [], "goals": [recovered], "reply": None},
                        ensure_ascii=False, separators=(",", ":"),
                    )
        literal_local = False
        if (proposal_input is None and self.gateway is not None
                and callable(getattr(self.gateway, "classify_proposal", None))):
            # Fully specified, bounded market requests can use the same canonical
            # validator without relying on a provider to restate literal slots.
            from tools.literal_market_intent import (literal_market_goal, literal_skill_comparison,
                                                     literal_market_course_coverage)
            comparison = literal_skill_comparison(raw) or literal_market_course_coverage(raw)
            literal = documented_ranking or gap_ranking or literal_market_goal(raw)
            if literal is None:
                from tools.literal_academic_intent import literal_course_goal, literal_coverage_goal
                literal = literal_course_goal(raw) or literal_coverage_goal(raw)
            if comparison is not None:
                proposal_input = json.dumps({"dialogue_acts": [], "goals": comparison, "reply": None},
                                            ensure_ascii=False, separators=(",", ":"))
                literal_local = True
            elif literal is not None:
                proposal_input = json.dumps(
                    {"dialogue_acts": [], "goals": [literal], "reply": None},
                    ensure_ascii=False, separators=(",", ":"),
                )
                literal_local = True
        if self.gateway is not None and callable(getattr(self.gateway, "classify_proposal", None)):
            from tools.conversation_constraint_evidence import explicit_posting_skill_rank_proposal
            ranking = explicit_posting_skill_rank_proposal(raw)
            if ranking is not None:
                proposal_input = json.dumps(
                    {"dialogue_acts": [], "goals": [ranking], "reply": None},
                    ensure_ascii=False, separators=(",", ":"),
                )
        turn = self._respond(raw, context=context, proposal_input=proposal_input,
                             previous_goal=previous_goal)
        if literal_local and turn.model_call is not None:
            turn = replace(turn, model_call=replace(
                turn.model_call, provider="validated_literal_contract", model="none",
                routing_reason="bounded_literal_contract",
            ))
        now = self.clock()
        if previous_goal is not None and turn.model_call is not None:
            from tools.conversation_constraint_evidence import recover_explicit_followup_proposal
            recovered = recover_explicit_followup_proposal(raw, previous_goal)
            if recovered is not None:
                proposal = {"dialogue_acts": [], "goals": [recovered], "reply": None}
                resolved_proposal = {**recovered, "intent": "count"}
                call = replace(turn.model_call, intent="count", intents=("count",),
                               entities=tuple(item["value"] for item in recovered.get("filters", ())),
                               constraints=tuple(item["evidence"] for item in recovered.get("filters", ())),
                               periods=((recovered["date_span"],) if recovered.get("date_span") else ()),
                               metrics=(), relationships=(), goals=(resolved_proposal,), reply=None,
                               provider="deterministic_followup_recovery", model="none",
                               routing_reason="validated_literal_followup_recovery", proposal=proposal)
                turn = replace(turn, intent="count", status="needs_clarification", response="",
                               model_call=call)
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

    def _respond(self, raw: str, *, context=None, proposal_input=None, previous_goal=None) -> Turn:
        message = Message.parse(raw)
        key = message.normalized.casefold().rstrip("؟?!.,، ").strip()
        memory_turn = self._memory_control(key, message)
        if memory_turn:
            return memory_turn
        # Preserve the existing model path for the established exact phrases;
        # use local precedence only for the two newly covered unambiguous
        # system-information formulations.
        act = (_deterministic_dialogue_act(key) if self.gateway is None else
               next((name for name, pattern in _AUTHORITATIVE_DIALOGUE_PATTERNS
                     if pattern.search(key)), None))
        if self.gateway is not None and act is None:
            # Resolve only standalone greeting/cancel control turns locally;
            # preserve the shared ModelGateway for every substantive request.
            local_act = _deterministic_dialogue_act(key)
            established_exact = any(key in phrases for phrases in _ACTS.values())
            if local_act in {"greeting", "cancel"} and not established_exact:
                act = local_act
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
                    model_call = validate(message.original, proposal_input, context=context,
                                          previous_goal=previous_goal)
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
