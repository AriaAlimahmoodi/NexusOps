from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.run_agent_e2e import DEFAULT_PRODUCTION_CHAT_URL, load_reference

REFERENCE_PATH = PROJECT_ROOT / "docs" / "verification" / "agent-e2e-live-reference-v1.json"


def build_cases(run_token: str) -> list[dict[str, str]]:
    """Build independent conversations covering English and Persian paths."""
    return [
        {
            "test_id": "C01",
            "kind": "numeric_count",
            "expected_language": "en",
            "session_id": f"nexusops-concurrency-{run_token}-C01",
            "chat_input": "Only the number: How many total graduates are in the synthetic university dataset?",
        },
        {
            "test_id": "C02",
            "kind": "course_ambiguity",
            "expected_language": "fa",
            "session_id": f"nexusops-concurrency-{run_token}-C02",
            "chat_input": "در داده‌های synthetic دانشگاهی، شناسه کوتاه C002 به چند درس اشاره دارد؟ اگر مبهم است همه شناسه‌های کامل را بگو.",
        },
        {
            "test_id": "C03",
            "kind": "skill_gap",
            "expected_language": "fa",
            "session_id": f"nexusops-concurrency-{run_token}-C03",
            "chat_input": "پنج مهارت با بیشترین شکاف مهارتی در داده‌های synthetic را رتبه‌بندی کن.",
        },
    ]


def get_chat_endpoint() -> str:
    endpoint = os.getenv(
        "NEXUSOPS_PRODUCTION_CHAT_URL",
        DEFAULT_PRODUCTION_CHAT_URL,
    )
    parsed = urlparse(endpoint)
    expected = urlparse(DEFAULT_PRODUCTION_CHAT_URL)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in {"localhost", "127.0.0.1"}
        or parsed.port != expected.port
        or parsed.path != expected.path
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise RuntimeError("Production Chat URL must use the verified local Chat Trigger route.")
    return endpoint


def normalize_digits(value: Any) -> str:
    text = str(value or "")
    text = text.translate(str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789"))
    text = text.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    return text.replace("٬", ",").replace("٫", ".")


def extract_response_text(value: Any) -> str:
    if isinstance(value, str):
        stripped = value.strip()
        if stripped:
            try:
                return extract_response_text(json.loads(stripped))
            except json.JSONDecodeError:
                return stripped
        return ""
    if isinstance(value, list):
        return "\n".join(extract_response_text(item) for item in value)
    if isinstance(value, dict):
        for key in ("output", "text", "message", "answer"):
            if isinstance(value.get(key), str):
                return value[key]
        if "data" in value:
            return extract_response_text(value["data"])
        return json.dumps(value, ensure_ascii=False, default=str)
    return "" if value is None else str(value)


def _language_matches(text: str, expected: str) -> bool:
    persian = len(re.findall(r"[\u0600-\u06FF]", text))
    latin = len(re.findall(r"[A-Za-z]", text))
    if expected == "fa":
        return persian > 0
    if expected == "en":
        return persian == 0 and (latin > 0 or bool(re.search(r"(?<!\d)\d+(?!\d)", text)))
    return False


def _ranked_entry_count(text: str) -> int:
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    numbered = [
        line for line in lines
        if re.match(r"^(?:[-*]\s*)?\d{1,2}[.)]\s+\S", line)
    ]
    bullets = [
        line for line in lines
        if re.match(r"^[-*]\s+\S", line)
    ]
    table_rows = [
        line for line in lines
        if line.startswith("|")
        and line.count("|") >= 3
        and not re.search(r"^\|\s*:?-{2,}", line)
        and not re.search(r"\b(skill|مهارت|rank|رتبه)\b", line, re.I)
    ]
    return max(len(numbered), len(bullets), len(table_rows))


def evaluate_response(
    case: dict[str, str],
    status_code: int,
    response_body: Any,
    reference: dict[str, Any] | None = None,
) -> dict[str, Any]:
    text = extract_response_text(response_body)
    normalized = normalize_digits(text)
    reference = reference or load_reference(REFERENCE_PATH)
    passed = False
    detail = ""

    if not 200 <= status_code < 300:
        detail = f"Chat Trigger returned HTTP {status_code}."
    elif not text.strip():
        detail = "Chat Trigger returned an empty response."
    elif re.search(
        r"partial_failure|incomplete|unknown response structure|integrity_failure",
        text,
        re.I,
    ):
        detail = "Response contains an incomplete-execution or integrity warning."
    elif not _language_matches(text, case.get("expected_language", "")):
        detail = f"Response language does not match expected language {case.get('expected_language')}."
    elif case["kind"] == "numeric_count":
        expected = reference.get("graduate_count")
        numeric = normalized.strip()
        number_only = re.fullmatch(r"(?:\d+|\d{1,3}(?:,\d{3})+)", numeric)
        passed = (
            isinstance(expected, int)
            and not isinstance(expected, bool)
            and number_only is not None
            and numeric.replace(",", "") == str(expected)
        )
        detail = (
            "The independent conversation returned only the versioned exact graduate count."
            if passed else "Expected an isolated number matching the versioned graduate-count reference."
        )
    elif case["kind"] == "course_ambiguity":
        candidates = reference.get("short_course_id_candidates", {}).get("C002", [])
        passed = "مبهم" in text and len(candidates) >= 2 and all(
            candidate in text for candidate in candidates
        )
        detail = (
            "The independent conversation disclosed ambiguity and listed all canonical full-ID candidates."
            if passed else "Expected Persian ambiguity disclosure with every canonical full-ID candidate."
        )
    elif case["kind"] == "skill_gap":
        expected = reference.get("top_skill_gaps", [])[:5]
        lines = [line.strip() for line in normalized.splitlines() if line.strip()]
        ranked_lines = []
        for item in expected:
            skill = str(item.get("skill", "")).casefold()
            matches = [line for line in lines if skill and skill in line.casefold()]
            if len(matches) != 1:
                ranked_lines = []
                break
            expected_gap = f"{float(item['maximum_market_gap']):.2f}"
            normalized_line = matches[0].replace(",", ".")
            if not re.search(
                rf"(?<!\d){re.escape(expected_gap)}(?!\d)",
                normalized_line,
            ):
                ranked_lines = []
                break
            ranked_lines.append(matches[0])

        entry_count = _ranked_entry_count(normalized)
        passed = (
            len(expected) == 5
            and entry_count >= 5
            and len(ranked_lines) == 5
            and [line for line in lines if any(
                item["skill"].casefold() in line.casefold()
                for item in expected
            )] == ranked_lines
        )
        detail = (
            "The independent conversation matched five unique skills and their reference gap scores in order."
            if passed else
            f"Expected the five unique reference skills and gap scores in order; detected {entry_count} visible entries."
        )

    return {
        "test_id": case["test_id"],
        "kind": case["kind"],
        "expected_language": case.get("expected_language"),
        "status": "PASS" if passed else "FAIL",
        "http_status": status_code,
        "detail": detail,
        "session_sha256": hashlib.sha256(
            case["session_id"].encode("utf-8")
        ).hexdigest(),
        "response_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        "response_length": len(text),
    }


async def invoke_case(
    client: httpx.AsyncClient,
    endpoint: str,
    case: dict[str, str],
    reference: dict[str, Any],
) -> dict[str, Any]:
    body = {
        "action": "sendMessage",
        "sessionId": case["session_id"],
        "chatInput": case["chat_input"],
    }
    started = time.perf_counter()
    try:
        response = await client.post(endpoint, json=body)
        try:
            payload = response.json()
        except ValueError:
            payload = response.text
        result = evaluate_response(case, response.status_code, payload, reference)
        result["duration_ms"] = round((time.perf_counter() - started) * 1000, 2)
        return result
    except Exception as exc:
        return {
            "test_id": case["test_id"],
            "kind": case["kind"],
            "expected_language": case.get("expected_language"),
            "status": "FAIL",
            "http_status": None,
            "detail": f"Request failed: {type(exc).__name__}.",
            "session_sha256": hashlib.sha256(
                case["session_id"].encode("utf-8")
            ).hexdigest(),
            "response_sha256": hashlib.sha256(b"").hexdigest(),
            "response_length": 0,
            "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        }


async def run_acceptance() -> dict[str, Any]:
    endpoint = get_chat_endpoint()
    reference = load_reference(REFERENCE_PATH)
    cases = build_cases(uuid.uuid4().hex[:12])
    session_ids = [case["session_id"] for case in cases]
    if len(session_ids) != len(set(session_ids)):
        raise RuntimeError("Concurrent acceptance cases must use unique session IDs.")

    timeout = httpx.Timeout(240.0, connect=10.0)
    started = time.perf_counter()
    async with httpx.AsyncClient(timeout=timeout) as client:
        results = await asyncio.gather(
            *(invoke_case(client, endpoint, case, reference) for case in cases)
        )

    passed = sum(item["status"] == "PASS" for item in results)
    failed = len(results) - passed
    return {
        "suite": "NexusOps Live Concurrent Conversation Acceptance",
        "overall": "PASS" if failed == 0 else "FAIL",
        "total": len(results),
        "passed": passed,
        "failed": failed,
        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        "results": results,
        "scope": (
            "Three independent production Chat Trigger executions are submitted "
            "concurrently with unique session IDs. The cases include an English "
            "graduate-count request and Persian ambiguity/skill-gap requests. "
            "Each response is checked for its expected language and intent-specific "
            "evidence. This is a cross-session isolation smoke test; Python-client "
            "same-conversation ordering is covered by pytest, but this harness does "
            "not claim n8n same-session ordering or full numerical parity with Kibana."
        ),
    }


def main() -> int:
    try:
        result = asyncio.run(run_acceptance())
    except Exception as exc:
        result = {
            "suite": "NexusOps Live Concurrent Conversation Acceptance",
            "overall": "FAIL",
            "error": f"{type(exc).__name__}: {str(exc)[:500]}",
        }
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("overall") == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
