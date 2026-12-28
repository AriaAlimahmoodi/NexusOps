"""Provider-neutral LLM settings for NexusOps' OpenAI-compatible client."""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping

GROQ_OPENAI_BASE_URL = "https://api.groq.com/openai/v1"
GROQ_DEFAULT_MODEL = "openai/gpt-oss-120b"
OLLAMA_DEFAULT_BASE_URL = "http://127.0.0.1:11434/v1"
OLLAMA_DEFAULT_MODEL = "qwen3:4b"


@dataclass(frozen=True)
class LLMSettings:
    provider: str
    base_url: str
    model: str
    api_key: str
    timeout_seconds: float


def load_llm_settings(env: Mapping[str, str] | None = None) -> LLMSettings:
    """Resolve one LLM provider while preserving the previous Ollama defaults."""
    values = os.environ if env is None else env
    provider = values.get("NEXUSOPS_LLM_PROVIDER", "ollama").strip().casefold()
    if provider not in {"ollama", "groq"}:
        raise ValueError("NEXUSOPS_LLM_PROVIDER must be 'ollama' or 'groq'.")

    if provider == "groq":
        api_key = values.get("GROQ_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GROQ_API_KEY is required when NEXUSOPS_LLM_PROVIDER=groq.")
        base_url = values.get("NEXUSOPS_LLM_BASE_URL", GROQ_OPENAI_BASE_URL).strip()
        model = values.get("NEXUSOPS_LLM_MODEL", GROQ_DEFAULT_MODEL).strip()
        timeout_raw = values.get("NEXUSOPS_LLM_TIMEOUT_SECONDS", "180")
    else:
        api_key = values.get("OLLAMA_API_KEY", "ollama").strip() or "ollama"
        base_url = values.get("OLLAMA_BASE_URL", OLLAMA_DEFAULT_BASE_URL).strip()
        model = values.get("OLLAMA_MODEL", OLLAMA_DEFAULT_MODEL).strip()
        timeout_raw = values.get("NEXUSOPS_OLLAMA_TIMEOUT_SECONDS", "60")

    if not base_url or not model:
        raise ValueError("LLM base URL and model must not be empty.")
    try:
        timeout = float(timeout_raw)
    except (TypeError, ValueError):
        raise ValueError("LLM timeout must be a positive number of seconds.") from None
    if timeout <= 0:
        raise ValueError("LLM timeout must be a positive number of seconds.")
    return LLMSettings(provider, base_url.rstrip("/"), model, api_key, timeout)

V1_TASKS = {"understanding", "generation", "memory", "reasoning"}


def validate_v1_model(model: str) -> None:
    import re
    name = model.strip().casefold().split("/")[-1]
    if not name or re.search(r"qwen3[:_-]4b(?:$|[^a-z0-9])", name):
        raise ValueError("Select an explicitly authorized V1 model. Qwen3:4b is retired.")


def load_v1_settings(task="understanding", env=None) -> LLMSettings:
    if task not in V1_TASKS:
        raise ValueError("Unknown V1 model task.")
    values = dict(os.environ if env is None else env)
    prefix = "NEXUSOPS_V1_" + task.upper()
    provider = values.get(prefix + "_PROVIDER", "").strip().lower()
    model = values.get(prefix + "_MODEL", "").strip()
    if not model or provider not in {"ollama", "groq"}:
        raise ValueError(f"Configure {prefix}_PROVIDER and {prefix}_MODEL.")
    validate_v1_model(model)
    values["NEXUSOPS_LLM_PROVIDER"] = provider
    values["OLLAMA_MODEL" if provider == "ollama" else "NEXUSOPS_LLM_MODEL"] = model
    return load_llm_settings(values)


def load_v1_fallback_settings(task="understanding", env=None) -> LLMSettings:
    """An explicitly local fallback; never inherit a cloud credential or retired model."""
    if task not in V1_TASKS:
        raise ValueError("Unknown V1 model task.")
    values = dict(os.environ if env is None else env)
    prefix = "NEXUSOPS_V1_" + task.upper()
    values[prefix + "_PROVIDER"] = "ollama"
    values[prefix + "_MODEL"] = values.get(prefix + "_FALLBACK_MODEL", "qwen3:8b")
    if "NEXUSOPS_OLLAMA_TIMEOUT_SECONDS" not in values:
        values["NEXUSOPS_OLLAMA_TIMEOUT_SECONDS"] = values.get("NEXUSOPS_V1_OLLAMA_TIMEOUT_SECONDS", "180")
    return load_v1_settings(task, values)
