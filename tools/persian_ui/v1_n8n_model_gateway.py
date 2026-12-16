"""Restricted OpenAI-compatible facade for the existing V1 understanding gateway."""

from __future__ import annotations

import hmac
import json
import time
from uuid import uuid4

from fastapi import APIRouter, Request
from tools.runtime.runtime_logging import configure_component_logging
from fastapi.responses import JSONResponse

from tools.conversation_gateway import (
    ModelProtectedIdentityError,
    ModelRateLimitError,
    ModelTransportUnavailable,
)

MODEL_ID = "nexusops-v1-understanding"
BASE_PATH = "/api/v1/n8n-model/v1"
MAX_BODY_BYTES = 32768
MAX_MESSAGES = 8
MAX_QUESTION_BYTES = 4096
logger = configure_component_logging(__name__)


def _validate_token(token: str) -> None:
    if (not isinstance(token, str) or len(token) < 32 or not token.isascii()
            or any(char.isspace() for char in token)):
        raise ValueError("Configure a dedicated ASCII V1 model adapter token of at least 32 characters.")


def _error(status: int, code: str, message: str, *, headers=None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        headers={"Cache-Control": "no-store", **(headers or {})},
        content={"error": {"message": message, "type": "nexusops_error", "code": code}},
    )


class _CompletionContractError(ValueError):
    """Safe, fixed identifier for a failed OpenAI-compatible response contract."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


def _chat_completion(classification) -> dict:
    """Wrap the gateway's validated canonical proposal in Chat Completions format."""
    proposal = getattr(classification, "proposal", None)
    if not isinstance(proposal, dict):
        raise _CompletionContractError("proposal_not_object")
    if set(proposal) != {"dialogue_acts", "goals", "reply"}:
        raise _CompletionContractError("proposal_keys_invalid")
    if not isinstance(proposal["dialogue_acts"], list):
        raise _CompletionContractError("dialogue_acts_not_list")
    if not isinstance(proposal["goals"], list):
        raise _CompletionContractError("goals_not_list")
    if len(proposal["goals"]) > 4:
        raise _CompletionContractError("goal_limit_exceeded")
    prompt_tokens = classification.input_tokens
    completion_tokens = classification.output_tokens
    prompt_tokens = prompt_tokens if type(prompt_tokens) is int and prompt_tokens >= 0 else 0
    completion_tokens = completion_tokens if type(completion_tokens) is int and completion_tokens >= 0 else 0
    return {
        "id": "chatcmpl-" + uuid4().hex,
        "object": "chat.completion",
        "created": int(time.time()),
        "model": classification.model,
        "choices": [{
            "index": 0,
            "message": {"role": "assistant", "content": json.dumps(proposal, ensure_ascii=False)},
            "finish_reason": "stop",
        }],
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "total_tokens": prompt_tokens + completion_tokens,
        },
        "nexusops": {
            "provider": classification.provider,
            "model": classification.model,
            "routing_reason": classification.routing_reason,
            "task": "understanding",
        },
    }


def build_router(gateway, token: str) -> APIRouter:
    """Expose one fixed understanding task; provider and model remain server-owned."""
    _validate_token(token)
    router = APIRouter(prefix=BASE_PATH)

    def authorized(request: Request) -> bool:
        scheme, separator, presented = request.headers.get("authorization", "").partition(" ")
        return (bool(separator) and scheme.casefold() == "bearer"
                and hmac.compare_digest(presented.encode("utf-8"), token.encode("ascii")))

    @router.get("/models")
    async def list_models(request: Request):
        if not authorized(request):
            return _error(401, "unauthorized", "Authentication required.")
        return JSONResponse(
            headers={"Cache-Control": "no-store"},
            content={"object": "list", "data": [{
                "id": MODEL_ID, "object": "model", "created": 0, "owned_by": "nexusops",
            }]},
        )

    @router.post("/chat/completions")
    async def chat_completions(request: Request):
        if not authorized(request):
            return _error(401, "unauthorized", "Authentication required.")
        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > MAX_BODY_BYTES:
                    return _error(413, "request_too_large", "Request exceeds the adapter limit.")
            except ValueError:
                return _error(400, "invalid_request", "Invalid request length.")
        body = await request.body()
        if len(body) > MAX_BODY_BYTES:
            return _error(413, "request_too_large", "Request exceeds the adapter limit.")
        try:
            value = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError):
            return _error(400, "invalid_request", "Invalid JSON request.")
        if not isinstance(value, dict) or value.get("model") != MODEL_ID:
            return _error(400, "unsupported_model", "Only the V1 understanding model is available.")
        if value.get("stream", False) is not False:
            return _error(400, "unsupported_streaming", "Streaming is not supported.")
        if any(key in value for key in (
            "tools", "tool_choice", "functions", "function_call", "provider", "task",
        )):
            return _error(400, "unsupported_request", "The requested model operation is not available.")
        messages = value.get("messages")
        if (not isinstance(messages, list) or not 1 <= len(messages) <= MAX_MESSAGES
                or any(not isinstance(item, dict) or not isinstance(item.get("role"), str)
                       or item["role"] not in {"system", "user"}
                       or not isinstance(item.get("content"), str) for item in messages)):
            return _error(400, "invalid_messages", "Expected bounded text system/user messages.")
        user_messages = [item["content"] for item in messages if item["role"] == "user"]
        if len(user_messages) != 1 or not user_messages[0].strip():
            return _error(400, "invalid_messages", "Exactly one nonempty user message is required.")
        question = user_messages[0]
        try:
            question_bytes = question.encode("utf-8")
        except UnicodeEncodeError:
            return _error(400, "invalid_messages", "The user message is not valid UTF-8 text.")
        if len(question_bytes) > MAX_QUESTION_BYTES:
            return _error(413, "question_too_large", "Question exceeds the V1 understanding limit.")

        try:
            # This is the already-composed SerializedGateway/HybridModelGateway;
            # it shares the runtime quota, cooldown, failover and attribution state.
            classification = gateway.classify(question)
        except ModelRateLimitError as exc:
            headers = {}
            if exc.retry_after is not None:
                from math import ceil
                headers["Retry-After"] = str(ceil(exc.retry_after))
            return _error(429, "rate_limited", "The V1 model quota is temporarily unavailable.", headers=headers)
        except ModelProtectedIdentityError:
            return _error(502, "invalid_model_response", "The V1 model response failed validation.")
        except ValueError:
            return _error(502, "invalid_model_response", "The V1 model response failed validation.")
        except ModelTransportUnavailable:
            return _error(503, "model_unavailable", "The V1 model service is unavailable.")
        except Exception:
            return _error(503, "model_unavailable", "The V1 model service is unavailable.")

        try:
            completion = _chat_completion(classification)
        except _CompletionContractError as exc:
            logger.info("%s", json.dumps({
                "event": "nexusops_v1_n8n_model_rejected",
                "stage": "chat_completion",
                "error_code": exc.code,
            }, ensure_ascii=True, separators=(",", ":")))
            return _error(502, "invalid_model_response", "The V1 model response failed validation.")
        except (AttributeError, TypeError, ValueError) as exc:
            logger.info("%s", json.dumps({
                "event": "nexusops_v1_n8n_model_rejected",
                "stage": "chat_completion",
                "error_code": "completion_metadata_invalid",
                "error_type": type(exc).__name__,
            }, ensure_ascii=True, separators=(",", ":")))
            return _error(502, "invalid_model_response", "The V1 model response failed validation.")
        attribution = {
            "event": "nexusops_v1_n8n_model_completed",
            "trace_id": completion["id"],
            "provider": classification.provider,
            "model": classification.model,
            "routing_reason": classification.routing_reason,
            "task": "understanding",
        }
        logger.info("%s", json.dumps(attribution, ensure_ascii=True, separators=(",", ":")))
        return JSONResponse(
            headers={"Cache-Control": "no-store", "X-NexusOps-Trace-ID": completion["id"]},
            content=completion,
        )

    return router
