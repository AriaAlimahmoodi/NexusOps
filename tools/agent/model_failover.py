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
    from tools.conversation_gateway import OPERATION_CONTRACTS
    operation = value.get("operation")
    if isinstance(operation, str) and operation in OPERATION_CONTRACTS:
        safe["operation"] = operation
        allowed_fields = value.get("allowed_fields")
        if isinstance(allowed_fields, list):
            allowed = set(OPERATION_CONTRACTS[operation].slots)
            recognized_allowed = sorted(allowed.intersection(
                item for item in allowed_fields if isinstance(item, str)
            ))
            if recognized_allowed:
                safe["allowed_fields"] = recognized_allowed
    index = value.get("goal_index")
    if type(index) is int and 0 <= index < 4:
        safe["goal_index"] = index
    fields = value.get("fields")
    if isinstance(fields, list):
        known_slots = {slot for contract in OPERATION_CONTRACTS.values() for slot in contract.slots}
        recognized = sorted(known_slots.intersection(item for item in fields if isinstance(item, str)))
        if recognized:
            safe["fields"] = recognized
    missing_fields = value.get("missing_fields")
    if isinstance(missing_fields, list):
        known_goal_fields = {"operation", "dataset", "source", "goal_span", "scope",
                             "classification", "scope_span", "classification_span"}
        known_goal_fields.update(slot for contract in OPERATION_CONTRACTS.values()
                                 for slot in contract.slots)
        recognized_missing = sorted(known_goal_fields.intersection(
            item for item in missing_fields if isinstance(item, str)
        ))
        if recognized_missing:
            safe["missing_fields"] = recognized_missing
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
    # Repair labels are fixed internal identifiers; keep them so an operator
    # can tell whether an evidence-backed correction ran before rejection.
    repairs = getattr(gateway, "last_proposal_repairs", ())
    if isinstance(repairs, (list, tuple)):
        safe_repairs = sorted({item for item in repairs if isinstance(item, str)
                               and re.fullmatch(r"[a-z][a-z0-9_]{0,79}", item)})
        if safe_repairs:
            diagnostic["repair_codes"] = safe_repairs[:16]
    if diagnostic:
        event["diagnostic"] = diagnostic
    logger.info("%s", json.dumps(event, ensure_ascii=True, separators=(",", ":")))


def _safe_provider_status(gateway, error=None):
    status = getattr(error, "status_code", None) if error is not None else None
    if type(status) is not int:
        status = getattr(gateway, "last_provider_http_status", None)
    return status if type(status) is int and 400 <= status <= 599 else None


def _safe_provider_error(gateway):
    allowed = {"invalid_request_error", "invalid_api_key", "model_not_found",
               "unsupported_value", "json_validate_failed", "bad_request",
               "context_length_exceeded", "rate_limit_exceeded",
               "authentication_error", "permission_error", "not_found_error",
               "api_error", "rate_limit_error", "server_error"}
    result = {}
    for key, attribute in (("provider_error_code", "last_provider_error_code"),
                           ("provider_error_type", "last_provider_error_type")):
        value = getattr(gateway, attribute, None)
        if isinstance(value, str) and value in allowed:
            result[key] = value
    return result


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

    def classify_proposal(self, text, proposal, *, context=None, previous_goal=None):
        """Run canonical proposal validation without entering failover or provider calls."""
        validator = getattr(self.primary, "classify_proposal", None)
        if validator is None:
            raise ValueError("Canonical proposal validation is unavailable.")
        return validator(text, proposal, context=context, previous_goal=previous_goal)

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
            except ModelRateLimitError as exc:
                status = _safe_provider_status(gateway, exc)
                self.last_attempts += ({**attempt, "outcome": "rate_limited",
                                        **({"http_status": status} if status else {})},)
                raise
            except ModelTransportUnavailable as exc:
                status = _safe_provider_status(gateway, exc)
                error_code = getattr(exc, "transport_error_code", None)
                safe_transport_codes = {"provider_timeout", "provider_dns_failure",
                                        "provider_connection_refused", "provider_connection_reset",
                                        "provider_tls_failure", "provider_network_unreachable",
                                        "provider_transport_error"}
                self.last_attempts += ({**attempt, "outcome": "transport_unavailable",
                                        **({"http_status": status} if status else {}),
                                        **({"transport_error_code": error_code}
                                           if error_code in safe_transport_codes else {}),
                                        **_safe_provider_error(gateway)},)
                raise
            except ValueError:
                # The request is built by trusted code; retain attribution if
                # the provider returned malformed or schema-invalid content.
                error_code = getattr(gateway, "last_structured_error_code", None)
                safe_codes = {"invalid_generation_message_count", "invalid_generation_message_shape",
                              "generation_prompt_too_large", "invalid_generation_response_format",
                              "invalid_response_schema",
                              "provider_body_too_large", "generation_truncated", "content_invalid",
                              "provider_json_invalid", "provider_response_shape_invalid"}
                usage = getattr(gateway, "last_structured_usage", {})
                safe_usage = ({key: value for key, value in usage.items()
                               if key in {"input_tokens", "output_tokens"}
                               and type(value) is int and value >= 0}
                              if isinstance(usage, dict) else {})
                self.last_attempts += ({**attempt, "outcome": "invalid_model_response",
                                        **({"response_error_code": error_code}
                                           if error_code in safe_codes else {}),
                                        **safe_usage},)
                raise
            except RuntimeError as exc:
                status = _safe_provider_status(gateway, exc)
                self.last_attempts += ({**attempt, "outcome": "provider_error",
                                        **({"http_status": status} if status else {}),
                                        **_safe_provider_error(gateway)},)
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
            except ModelRateLimitError as exc:
                status = _safe_provider_status(gateway, exc)
                self.last_attempts += ({**attempt, "outcome": "rate_limited",
                                        **({"http_status": status} if status else {})},)
                raise
            except ModelTransportUnavailable as exc:
                status = _safe_provider_status(gateway, exc)
                error_code = getattr(exc, "transport_error_code", None)
                safe_transport_codes = {"provider_timeout", "provider_dns_failure",
                                        "provider_connection_refused", "provider_connection_reset",
                                        "provider_tls_failure", "provider_network_unreachable",
                                        "provider_transport_error"}
                self.last_attempts += ({**attempt, "outcome": "transport_unavailable",
                                        **({"http_status": status} if status else {}),
                                        **({"transport_error_code": error_code}
                                           if error_code in safe_transport_codes else {}),
                                        **_safe_provider_error(gateway)},)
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
            except RuntimeError as exc:
                status = _safe_provider_status(gateway, exc)
                self.last_attempts += ({**attempt, "outcome": "provider_error",
                                        **({"http_status": status} if status else {}),
                                        **_safe_provider_error(gateway)},)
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
