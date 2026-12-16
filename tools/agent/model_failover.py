"""Primary-first routing of one interpretation, never selection by answer quality."""
import json
import re
from dataclasses import replace
from time import monotonic

from tools.conversation_gateway import (
    ModelProtectedIdentityError,
    ModelRateLimitError,
    ModelTransportUnavailable,
)
from tools.runtime.runtime_logging import configure_component_logging

logger = configure_component_logging(__name__)


def _safe_semantic_diagnostic(value):
    """Keep only fixed parser identifiers; never log model/user text."""
    if not isinstance(value, dict):
        return {}
    safe = {}
    for key in ("stage", "code", "rule"):
        item = value.get(key)
        if isinstance(item, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,47}", item):
            safe[key] = item
    index = value.get("goal_index")
    if type(index) is int and 0 <= index < 4:
        safe["goal_index"] = index
    fields = value.get("fields")
    if isinstance(fields, list):
        from tools.conversation_gateway import OPERATION_CONTRACTS
        known_slots = {slot for contract in OPERATION_CONTRACTS.values() for slot in contract.slots}
        recognized = sorted(known_slots.intersection(item for item in fields if isinstance(item, str)))
        if recognized:
            safe["fields"] = recognized
    return safe


def _log_semantic_rejection(provider, model, reason, outcome, gateway):
    event = {
        "event": "nexusops_v1_semantic_rejected",
        "provider": provider,
        "model": model,
        "routing_reason": reason,
        "outcome": outcome,
    }
    stage = getattr(gateway, "last_semantic_error", None)
    if isinstance(stage, str) and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,47}", stage):
        event["validation_stage"] = stage
    diagnostic = _safe_semantic_diagnostic(
        getattr(gateway, "last_semantic_diagnostics", None)
    )
    if diagnostic:
        event["diagnostic"] = diagnostic
    logger.info("%s", json.dumps(event, ensure_ascii=True, separators=(",", ":")))


class HybridModelGateway:
    """Use the same validated gateway contract on Groq and the local fallback.

    A semantic rejection (including ValueError) is final for that attempt.
    Only temporary provider unavailability can cause a second inference.
    ConversationService serializes this state within an application process.
    """

    def __init__(self, primary, fallback, *, clock=monotonic, transport_cooldown=30):
        if primary.settings.provider != "groq" or fallback.settings.provider != "ollama":
            raise ValueError("Hybrid routing requires Groq primary and Ollama fallback.")
        self.primary = primary
        self.fallback = fallback
        self.clock = clock
        self.transport_cooldown = transport_cooldown
        self._transport_until = 0.0
        self.last_attempts = ()
        self.last_rate_limit = False
        self.retry_after_seconds = 0.0

    def classify_with_context(self, text, context):
        return self.classify(text, context=context)

    def classify_proposal(self, text, proposal, *, context=None):
        """Run canonical proposal validation without entering failover or provider calls."""
        validator = getattr(self.primary, "classify_proposal", None)
        if validator is None:
            raise ValueError("Canonical proposal validation is unavailable.")
        return validator(text, proposal, context=context)

    @property
    def settings(self):
        return self.primary.settings

    def generate_structured(self, messages, response_format):
        self.last_attempts = ()
        self.last_rate_limit = False
        self.retry_after_seconds = 0.0

        def invoke(gateway, reason):
            model = gateway.settings.model
            attempt = {"provider": gateway.settings.provider, "model": model,
                       "reason": reason}
            try:
                result = gateway.generate_structured(messages, response_format)
            except ModelRateLimitError:
                self.last_attempts += ({**attempt, "outcome": "rate_limited"},)
                raise
            except ModelTransportUnavailable:
                self.last_attempts += ({**attempt, "outcome": "transport_unavailable"},)
                raise
            except RuntimeError:
                self.last_attempts += ({**attempt, "outcome": "provider_error"},)
                raise
            usage = getattr(gateway, "last_structured_usage", {})
            if isinstance(usage, dict):
                attempt.update({key: value for key, value in usage.items()
                                if key in {"input_tokens", "output_tokens"}
                                and type(value) is int and value >= 0})
            self.last_attempts += ({**attempt, "outcome": "model_response"},)
            return result

        if self.primary.retry_after_seconds > 0:
            reason = "primary_cooldown"
        elif self.clock() < self._transport_until:
            reason = "primary_transport_cooldown"
        else:
            try:
                return invoke(self.primary, "primary")
            except ModelRateLimitError:
                reason = "primary_rate_limited"
            except ModelTransportUnavailable:
                self._transport_until = self.clock() + self.transport_cooldown
                reason = "primary_transport_unavailable"
        try:
            return invoke(self.fallback, reason)
        except ModelRateLimitError as exc:
            self.last_rate_limit = True
            self.retry_after_seconds = max(0, exc.retry_after or 0)
            raise

    def classify(self, text, *, context=None):
        self.last_attempts = ()
        self.last_rate_limit = False
        self.retry_after_seconds = 0.0

        def invoke(gateway, reason):
            provider = gateway.settings.provider
            model = gateway.settings.model
            attempt = {"provider": provider, "model": model, "reason": reason}
            try:
                call = (gateway.classify_with_context(text, context)
                        if context is not None else gateway.classify(text))
            except ModelRateLimitError:
                self.last_attempts += ({**attempt, "outcome": "rate_limited"},)
                raise
            except ModelTransportUnavailable:
                self.last_attempts += ({**attempt, "outcome": "transport_unavailable"},)
                raise
            except ModelProtectedIdentityError:
                self.last_attempts += ({**attempt, "outcome": "protected_identity_rejected"},)
                _log_semantic_rejection(
                    provider, model, reason, "protected_identity_rejected", gateway
                )
                raise
            except ValueError:
                self.last_attempts += ({**attempt, "outcome": "semantic_rejected",
                                        "validation_stage": getattr(gateway, "last_semantic_error", None),
                                        "diagnostic": getattr(gateway, "last_semantic_diagnostics", None)},)
                _log_semantic_rejection(provider, model, reason, "semantic_rejected", gateway)
                raise
            except RuntimeError:
                self.last_attempts += ({**attempt, "outcome": "provider_error"},)
                raise
            self.last_attempts += ({**attempt, "outcome": "model_response"},)
            return replace(call, provider=provider, routing_reason=reason)

        if self.primary.retry_after_seconds > 0:
            reason = "primary_cooldown"
        elif self.clock() < self._transport_until:
            reason = "primary_transport_cooldown"
        else:
            try:
                return invoke(self.primary, "primary")
            except ModelRateLimitError:
                reason = "primary_rate_limited"
            except ModelTransportUnavailable:
                self._transport_until = self.clock() + self.transport_cooldown
                reason = "primary_transport_unavailable"
        try:
            return invoke(self.fallback, reason)
        except ModelRateLimitError as exc:
            self.last_rate_limit = True
            self.retry_after_seconds = max(0, exc.retry_after or 0)
            raise
