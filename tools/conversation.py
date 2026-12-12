"""Source-level conversational interface. Instances belong to a trusted caller's session."""
from dataclasses import dataclass, field
import re
import unicodedata
from uuid import uuid4

from tools.analytical_access import AnalyticalAccess, ReadRequest, ReadResult
from tools.dataset_registry import get_operational_alias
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
    "forecast": ("Forecasting is deferred.", "پیش‌بینی هنوز در دسترس نیست."),
    "analysis": ("Which measure and dataset should I use?", "کدام شاخص و مجموعه داده مدنظرته؟"),
    "provider_failure": ("The language service is unavailable.", "سرویس پردازش زبان در دسترس نیست."),
    "abstain": ("I couldn't resolve that request. You can start a new topic.",
                "منظور این درخواست برایم روشن نشد. می‌تونی موضوع تازه‌ای رو شروع کنی."),
}


class Conversation:
    def __init__(self, authorized_gateway: ModelGateway | None = None, access: AnalyticalAccess | None = None):
        self.access = access
        self.gateway = authorized_gateway
        self.conversation_id = uuid4().hex
        self.awaiting_clarification = False

    def respond(self, raw: str) -> Turn:
        message = Message.parse(raw)
        key = message.normalized.casefold().rstrip("؟?!.,، ").strip()
        act = next((name for name, phrases in _ACTS.items() if key in phrases), None)
        count = re.fullmatch(r"(?:count documents in|تعداد اسناد در) ([a-z][a-z0-9_]+)[؟?]?", message.normalized)
        if count:
            self.awaiting_clarification = False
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
                answer = (f"{dataset} ({result.classification}): {total} سند." if fa else
                          f"{dataset} ({result.classification}): {total} documents.")
                return Turn(self.conversation_id, message, "count", "verified", answer, handoff=request, evidence=result)
            return Turn(self.conversation_id, message, "count", "data_unavailable",
                        "نتیجه تأیید نشد." if fa else "No verified result.", handoff=request)
        model_call = None
        if act is None and self.gateway is not None:
            try:
                model_call = self.gateway.classify(message.original)
                act = model_call.intent if model_call.intent != "unknown" else None
            except (ValueError, RuntimeError):
                act = "provider_failure"
        if act == "analysis" and self.awaiting_clarification:
            act = "abstain"
        if act is None:
            act = "abstain" if self.awaiting_clarification else "clarify"
        self.awaiting_clarification = act in {"analysis", "clarify"}
        status = {"analysis": "needs_clarification", "forecast": "deferred",
                  "provider_failure": "infrastructure_failure", "clarify": "needs_clarification", "abstain": "unsupported"}.get(act, "general")
        return Turn(self.conversation_id, message, act, status, _REPLIES[act][message.language == "fa"], model_call)
