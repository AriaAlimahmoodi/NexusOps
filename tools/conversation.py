"""Source-level conversational interface. Instances belong to a trusted caller's session."""
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from tools.conversation_semantics import SemanticRequest, ground_entities, explicit_reference, operational_entity_source, posting_count_plan
import re
import unicodedata
from uuid import uuid4

from tools.analytical_access import AnalyticalAccess, ReadRequest, ReadResult
from tools.dataset_registry import get_operational_alias
from tools.conversation_memory import ConversationOwners, PreferenceMemory, STYLES
from tools.conversation_gateway import Classification, ModelGateway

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


@dataclass
class DialogueState:
    pending: tuple[str, ...] = ()
    last_goals: tuple[str, ...] = ()
    result_trace: str | None = None
    needs_clarification: bool = False


class Conversation:
    def __init__(self, authorized_gateway: ModelGateway | None = None, access: AnalyticalAccess | None = None,
                 clock=lambda: datetime.now(timezone.utc)):
        self.clock = clock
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

    def respond(self, raw: str) -> Turn:
        turn = self._respond(raw)
        now = self.clock()
        semantic = SemanticRequest.from_turn(turn, now)
        reference = explicit_reference(raw) if turn.model_call and set(semantic.intents) & {"analysis", "count", "rank", "compare"} else None
        if reference:
            scope, dataset, classification = reference
            semantic = replace(semantic, scope=scope, dataset=dataset, classification=classification,
                               metric_versions=(), grounded_entities=())
            if not dataset:
                turn = replace(turn, status="needs_clarification", response=(
                    "کدام مجموعه مرجع و کدام طبقه داده مدنظر است؟" if turn.message.language=="fa" else
                    "Which reference dataset and classification should I use?"))
                semantic = replace(semantic, status=turn.status)
        elif turn.handoff:
            from tools.dataset_registry import get_operational_contract
            classification = get_operational_contract(turn.handoff.dataset)["classification"]
            semantic = replace(semantic, classification=classification)
        elif turn.model_call and set(semantic.intents) & {"analysis", "count", "rank", "compare"}:
            from tools.dataset_registry import get_operational_contract
            from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
            from tools.semantic_relationships import CATALOG
            # Only resolve against an explicitly named logical operational source.
            names = [name for name in (IRAN_CE_POSTINGS_ID, CATALOG) if name in raw.split()]
            inferred = operational_entity_source(turn.message.normalized) if not names and self.access is not None else None
            if len(names) == 1 or inferred:
                dataset, field = inferred or (names[0], None)
                grounded = ground_entities(semantic.proposed_entities, dataset, self.access, field=field)
                semantic = replace(semantic, dataset=dataset, grounded_entities=grounded,
                                   classification=get_operational_contract(dataset)["classification"])
        if semantic.scope == "operational" and not turn.handoff:
            plan = posting_count_plan(turn.message.normalized, turn.model_call, semantic.grounded_entities, now)
            if plan is not None:
                turn = replace(turn, status="ready", handoff=plan, response=(
                    "درخواست شمارش آماده است." if turn.message.language == "fa" else "Count request prepared."))
                metric = () if any(f.operator.value == "neq" for f in plan.filters) else (("demand_count", "1.0.0"),)
                semantic = replace(semantic, status=turn.status, filters=plan.filters, metric_versions=metric)
        return replace(turn, semantic=semantic)

    def _respond(self, raw: str) -> Turn:
        message = Message.parse(raw)
        key = message.normalized.casefold().rstrip("؟?!.,، ").strip()
        memory_turn = self._memory_control(key, message)
        if memory_turn:
            return memory_turn
        act = next((name for name, phrases in _ACTS.items() if key in phrases), None)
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
                     r"episode[_ -]id|شناسه دانشجو|شماره دانشجویی|شناسه دوره تحصیلی)(?!\w)", key):
            return Turn(self.conversation_id, message, "analysis", "unauthorized",
                        "دسترسی به شناسه‌های شخصی فعال نیست." if message.language == "fa" else
                        "Lookup by personal identifier requires authorized access.")
        model_call = None
        if act is None and self.gateway is not None:
            try:
                model_call = self.gateway.classify(message.original)
                act = model_call.intent if model_call.intent != "unknown" else None
            except ValueError:
                act = "clarify"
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
        if act == "analysis" and self.state.needs_clarification:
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
        if self.state.pending:
            status = "needs_clarification"
        return Turn(self.conversation_id, message, act, status,
                    " ".join(_REPLIES[label][language] for label in replies), model_call)
