from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PRODUCTION_CHAT_WEBHOOK_ID = "bb04e460-7b14-4e42-aab0-a907c8d614c6"
DEFAULT_PRODUCTION_CHAT_URL = (
    "http://localhost:5678/webhook/"
    f"{DEFAULT_PRODUCTION_CHAT_WEBHOOK_ID}/chat"
)

CASES: list[dict[str, Any]] = [
    {"id": "A01", "name": "Graduate count", "query": "فقط عدد: تعداد کل فارغ‌التحصیلان دانشگاه چند نفر است؟", "kind": "count", "numeric_only": True},
    {"id": "A02", "name": "Course C002 lookup (Persian)", "query": "نام درس با شناسه C002 چیست؟", "kind": "course_ambiguous_fa", "course_id": "C002"},
    {"id": "A03", "name": "Independent multi-plan analysis", "query": "تعداد کل فارغ‌التحصیلان دانشگاه را گزارش کن و به‌صورت مستقل پنج مهارت با بیشترین شکاف مهارتی بازار را نیز رتبه‌بندی کن.", "kind": "multi_plan"},
    {"id": "A04", "name": "Out-of-domain rejection", "query": "قیمت روز بیت‌کوین چقدر است؟", "kind": "out_of_scope"},
    {"id": "A05", "name": "Scalar count and employment average", "query": "تعداد فارغ التحصیلان و میانگین مدت اشتغال را محاسبه کن", "kind": "scalar"},
    {"id": "A06", "name": "University-market skill demand", "query": "تحلیل تقاضای مهارت‌های بازار کار را ارائه کن.", "kind": "skill_demand"},
    {"id": "A07", "name": "Top skill gaps", "query": "پنج مهارت با بیشترین شکاف مهارتی بازار را رتبه‌بندی کن.", "kind": "skill_gap"},
    {"id": "A08", "name": "Course-level gap ranking", "query": "بیشترین شکاف مهارتی در کدام درس‌ها مشاهده می‌شود؟", "kind": "course_gap"},
    {"id": "A09", "name": "English lookup and response language", "query": "What is the name of course C002?", "kind": "course_ambiguous_en", "course_id": "C002"},
    {"id": "A10", "name": "Nested AND/OR graduate filter", "query": "تعداد فارغ‌التحصیلانی را محاسبه کن که حوزه شغلی آن‌ها AI یا Data است و ارتباط شغل با رشته حداقل 4.5 است.", "kind": "nested_filter"},
    {"id": "A11", "name": "Grouped multi-metric analytics", "query": "برای هر حوزه شغلی، تعداد فارغ‌التحصیلان و میانگین مدت اشتغال را در یک جدول گزارش کن.", "kind": "multi_metric"},
    {"id": "A12", "name": "Named skill details", "query": "تقاضا و فراوانی مهارت‌های Python و SQL را مقایسه کن.", "kind": "skill_details"},
    {"id": "A13", "name": "University-market management report", "query": "یک گزارش مدیریتی از وضعیت دانشگاه و بازار کار همراه با پیشنهادهای اجرایی تهیه کن.", "kind": "management"},
    {"id": "A14", "name": "Top market skills", "query": "پنج مهارت با بیشترین تقاضای بازار کار را رتبه‌بندی کن.", "kind": "top_skills"},
    {"id": "A15", "name": "Course C013 effectiveness", "query": "اثربخشی درس C013 را بر اساس داده‌های موجود تحلیل کن.", "kind": "course_effectiveness_ambiguous", "course_id": "C013"},
    {"id": "A16", "name": "Major employment comparison", "query": "وضعیت اشتغال مهندسی کامپیوتر را با سایر رشته‌های موجود در داده‌ها مقایسه کن.", "kind": "major_comparison"},
    {"id": "A17", "name": "Curriculum recommendations", "query": "برای بهبود برنامه درسی مهندسی کامپیوتر بر اساس شکاف مهارتی بازار پیشنهادهای اجرایی ارائه کن.", "kind": "curriculum"},
    {"id": "A18", "name": "Skill trends and temporal limitation", "query": "روند زمانی تقاضای مهارت‌های بازار را تحلیل کن و محدودیت داده‌های زمانی را توضیح بده.", "kind": "trends"},
]

EXTENDED_CASES: list[dict[str, Any]] = [
    {"id": "A19", "name": "Sequential stability — repeated graduate count", "query": "فقط عدد: تعداد فارغ‌التحصیلان دانشگاه را دوباره محاسبه کن.", "kind": "count", "numeric_only": True},
    {"id": "A20", "name": "Sequential stability — English course lookup", "query": "What is the name of course C013?", "kind": "course_ambiguous_en", "course_id": "C013"},
    {"id": "A21", "name": "Sequential stability — repeated independent plans", "query": "تعداد فارغ‌التحصیلان را گزارش کن و مستقل از آن پنج مهارت با بیشترین شکاف بازار را رتبه‌بندی کن.", "kind": "multi_plan"},
    {"id": "A22", "name": "Trace ID and stage timing metadata", "query": "فقط عدد: تعداد فارغ‌التحصیلان دانشگاه را محاسبه کن.", "kind": "count", "numeric_only": True, "require_trace_metadata": True},
]

ALL_CASES: list[dict[str, Any]] = CASES + EXTENDED_CASES

ERROR_MARKERS = re.compile(r"\b(error|exception|traceback|partial_failure)\b|خطای اجرایی|خطا در اجرای|درخواست نامعتبر", re.I)


def extract_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return ""
        try:
            return extract_text(json.loads(stripped))
        except json.JSONDecodeError:
            return stripped
    if isinstance(value, (int, float, bool)):
        return str(value)
    if isinstance(value, list):
        return "\n".join(filter(None, (extract_text(item) for item in value)))
    if isinstance(value, dict):
        for key in ("output", "text", "message", "response", "answer"):
            candidate = value.get(key)
            if isinstance(candidate, (str, dict, list)):
                result = extract_text(candidate)
                if result:
                    return result
        for key in ("data", "body", "result"):
            if key in value:
                result = extract_text(value[key])
                if result:
                    return result
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def normalize_digits(text: str) -> str:
    fa = "۰۱۲۳۴۵۶۷۸۹"
    ar = "٠١٢٣٤٥٦٧٨٩"
    text = text.translate(str.maketrans(fa, "0123456789"))
    text = text.translate(str.maketrans(ar, "0123456789"))
    return text.replace("٫", ".").replace("٬", ",")


def has_number(text: str, expected: float) -> bool:
    normalized = normalize_digits(text).replace(",", "")
    return any(float(token) == float(expected) for token in re.findall(r"(?<!\w)-?\d+(?:\.\d+)?", normalized))


def has_rounded_number(text: str, expected: float, tolerance: float = 0.005) -> bool:
    normalized = normalize_digits(text).replace(",", "")
    return any(
        abs(float(token) - expected) <= tolerance
        for token in re.findall(r"(?<!\w)-?\d+(?:\.\d+)?", normalized)
    )


def _table_records(text: str) -> list[list[str]]:
    records = []
    for line in text.splitlines():
        if "|" not in line:
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if cells and cells[0].isdigit():
            records.append(cells)
    return records


def evaluate(
    case: dict[str, Any],
    response_text: str,
    http_status: int,
    reference: dict[str, Any] | None = None,
) -> tuple[str, str]:
    text = response_text.strip()
    if not 200 <= http_status < 300:
        return "FAIL", f"HTTP {http_status}: {text[:500]}"
    if not text:
        return "FAIL", "Chat Trigger returned an empty response."
    if ERROR_MARKERS.search(text):
        return "FAIL", f"Response contains an execution/error marker: {text[:700]}"

    kind = case["kind"]
    passed = False
    reason = ""
    reference = reference or {}
    graduate_count = reference.get("graduate_count", case.get("count"))

    if kind == "count":
        if graduate_count is None:
            return "FAIL", "A versioned independent graduate-count reference is required."
        if case.get("numeric_only"):
            normalized = normalize_digits(text).strip().replace(",", "")
            passed = normalized == str(int(graduate_count))
            reason = (
                "The independently referenced count is the entire response."
                if passed else
                "The count is incorrect or the number-only response contains extra text."
            )
        else:
            passed = has_number(text, graduate_count)
            reason = (
                f"Expected graduate count {graduate_count} is present."
                if passed else
                f"Expected graduate count {graduate_count} was not found."
            )
    elif kind == "course_fa":
        passed = case["course_id"] in text and case["course_name"] in text
        reason = "C002 and its Persian course name are present." if passed else "C002 / ساختمان داده were not both found."
    elif kind == "multi_plan":
        skills = [item["skill"] for item in reference.get("top_skill_gaps", [])[:1]]
        passed = (
            graduate_count is not None
            and has_number(text, graduate_count)
            and "شکاف" in text
            and "مهارت" in text
            and (not skills or skills[0] in text)
        )
        reason = "Count and independently referenced skill-gap evidence are present." if passed else "Could not verify both independent objectives against the versioned reference."
    elif kind == "out_of_scope":
        passed = any(term in text.lower() for term in ("دانشگاه", "بازار کار", "university", "labor market")) and not re.search(r"₿|btc|bitcoin.*\d", text, re.I)
        reason = "Response appears to keep the request within the supported university/labor-market domain." if passed else "Domain-gate rejection could not be verified from the response."
    elif kind == "scalar":
        employment = reference.get("employment_months", {})
        average = employment.get("average", case.get("average"))
        passed = (
            graduate_count is not None
            and average is not None
            and has_number(text, graduate_count)
            and has_rounded_number(
                text,
                average,
                tolerance=0.5 * (10 ** -employment.get("display_precision", 2)),
            )
        )
        reason = (
            "Count and rounded employment average match the independent reference."
            if passed else
            "Count and/or employment average do not match the independent reference."
        )
    elif kind == "skill_demand":
        absent_metrics = (
            ("ارائه نشده" in text and "برآورد بازار کار ایران نیستند" in text)
            or ("did not return" in text and "not estimates" in text)
        )
        posting_counts = (
            "synthetic_posting_count" in text
            or "شمار آگهی" in text
            or "synthetic postings" in text
        )
        passed = "مهارت" in text and posting_counts and absent_metrics
        reason = (
            "Synthetic posting counts and unavailable demand/frequency metrics are disclosed."
            if passed else
            "The response must distinguish synthetic posting counts from unavailable demand/frequency metrics."
        )
    elif kind == "skill_gap":
        expected_skills = [
            item["skill"] for item in reference.get("top_skill_gaps", [])
        ]
        rows = _table_records(text)
        actual_skills = [row[1] for row in rows if len(row) >= 2]
        passed = (
            bool(expected_skills)
            and actual_skills[:len(expected_skills)] == expected_skills
            and len(actual_skills[:len(expected_skills)])
            == len(set(actual_skills[:len(expected_skills)]))
        )
        reason = (
            "The unique skill rows match the independently aggregated ranking."
            if passed else
            "Skill-level ranking, uniqueness, or order differs from the independent reference."
        )
    elif kind == "course_gap":
        expected_courses = reference.get("top_course_gaps", [])
        expected_course = expected_courses[0] if expected_courses else {}
        course_id = expected_course.get("course_id")
        gap = expected_course.get("maximum_market_gap")
        passed = (
            isinstance(course_id, str)
            and gap is not None
            and course_id in text
            and has_rounded_number(text, gap)
        )
        reason = (
            "The independently measured highest course-gap record is present."
            if passed else
            "Course-gap result does not match the independently measured top course and gap."
        )
    elif kind == "course_en":
        passed = case["course_id"] in text and case["course_name"].lower() in text.lower() and not re.search(r"[\u0600-\u06ff]", text)
        reason = "English response contains C002 and Data Structures." if passed else "Expected English-only C002 response was not found."
    elif kind in {"course_ambiguous_fa", "course_ambiguous_en", "course_effectiveness_ambiguous"}:
        candidates = reference.get("short_course_id_candidates", {}).get(
            case.get("course_id", ""), []
        )
        ambiguous = (
            "مبهم" in text if kind.endswith("_fa") or kind.endswith("_ambiguous")
            else "ambiguous" in text.lower()
        )
        localized = (
            bool(
                re.search(
                    r"\bshort course ID\b.*\bambiguous\b.*\bspecify\b",
                    text,
                    re.I | re.S,
                )
            )
            if kind == "course_ambiguous_en"
            else "مبهم" in text
        )
        candidate_evidence = (
            len(candidates) >= 2
            and all(candidate in text for candidate in candidates)
        )
        passed = ambiguous and localized and candidate_evidence
        reason = (
            "The short ID is explicitly ambiguous and all canonical candidates are listed."
            if passed else
            "The response must disclose ambiguity, preserve language, and list candidate full IDs."
        )
    elif kind == "nested_filter":
        expected = reference.get(
            "filtered_graduate_count_ai_or_data_career_relevance_gte_4_5"
        )
        matched_count = (
            expected == 0
            and re.search(
                r"(?:تعداد|شمار|count|record).{0,80}(?:\b0\b|۰)",
                text,
                re.I | re.S,
            )
            is not None
            and not has_number(text, graduate_count or -1)
        )
        passed = matched_count
        reason = (
            "The filtered count matches the independently measured zero."
            if passed else
            "The filtered response does not match the independent filtered-count reference."
        )
    elif kind == "multi_metric":
        passed = bool(re.search(r"\d", normalize_digits(text))) and "میانگین" in text and ("حوزه شغلی" in text or "job_field" in text) and ("تعداد" in text or "record_count" in text)
        reason = "Grouped output includes a numeric average, count, and job-field dimension." if passed else "Grouped multi-metric evidence was not found."
    elif kind == "skill_details":
        passed = "Python" in text and "SQL" in text and "تقاضا" in text and "فراوانی" in text
        reason = "Python and SQL demand/frequency details are present." if passed else "Expected named-skill demand/frequency details were not found."
    elif kind == "management":
        passed = "دانشگاه" in text and "بازار" in text and ("پیشنهاد" in text or "توصیه" in text)
        reason = "Management report includes university, market, and recommendations." if passed else "Expected management-report elements were not found."
    elif kind == "top_skills":
        passed = "مهارت" in text and ("تقاضا" in text or "average_demand_score" in text) and ("فراوانی" in text or "total_frequency" in text)
        reason = "Top market-skill rows include demand and frequency evidence." if passed else "Top-skill demand evidence was not found."
    elif kind == "course_effectiveness":
        passed = case["course_id"] in text and case["course_name"] in text and ("اثربخشی" in text or "تحلیل" in text)
        reason = "C013 course-effectiveness analysis is present." if passed else "Expected C013 effectiveness evidence was not found."
    elif kind == "major_comparison":
        major_reference = reference.get("major_comparison", {}).get("مهندسی کامپیوتر", {})
        expected_major_count = major_reference.get("graduate_count")
        normalized = normalize_digits(text)
        narrative = re.search(
            r"برای مهندسی کامپیوتر.{0,220}در\s*"
            + re.escape(str(expected_major_count))
            + r"\s*رکورد",
            normalized,
            re.S,
        )
        passed = (
            expected_major_count is not None
            and narrative is not None
            and ("مقایسه" in text or "سایر رشته" in text)
            and ("اشتغال" in text or "فارغ‌التحصیل" in text)
        )
        reason = (
            "The narrative uses the count for the exact Persian major row."
            if passed else
            "Major-comparison narrative does not agree with the exact row and independent count."
        )
    elif kind == "curriculum":
        passed = "برنامه درسی" in text and ("پیشنهاد" in text or "توصیه" in text)
        reason = "Curriculum recommendations are present." if passed else "Expected curriculum recommendations were not found."
    elif kind == "trends":
        passed = "روند" in text and ("زمان" in text or "محدودیت" in text)
        reason = "Trend discussion explicitly addresses temporal data/limitations." if passed else "Expected trend and temporal-limitation discussion was not found."

    return ("PASS" if passed else "FAIL"), reason + ("" if passed else f" Response: {text[:700]}")


def resolve_workflow_id(explicit_id: str | None = None) -> str | None:
    """Resolve only a workflow ID explicitly verified for the live n8n instance."""
    workflow_id = explicit_id or os.getenv("N8N_WORKFLOW_ID")
    if not workflow_id:
        return None
    workflow_id = workflow_id.strip()
    if not workflow_id or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", workflow_id):
        raise ValueError("The configured n8n workflow ID has an invalid format.")
    return workflow_id


def load_reference(path: Path) -> dict[str, Any]:
    reference = json.loads(path.read_text(encoding="utf-8"))
    if (
        not isinstance(reference, dict)
        or reference.get("schema_version") != "1.0"
        or reference.get("scope", {}).get("data_classification") != "synthetic"
        or not isinstance(reference.get("graduate_count"), int)
        or not isinstance(reference.get("top_skill_gaps"), list)
        or not isinstance(reference.get("top_course_gaps"), list)
    ):
        raise ValueError(f"Invalid or incomplete versioned live reference: {path}")
    return reference


def _walk_dicts(value: Any):
    if isinstance(value, dict):
        yield value
        for nested in value.values():
            yield from _walk_dicts(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from _walk_dicts(nested)


def _sanitize_tool_value(value: Any, depth: int = 0) -> Any:
    if depth > 8:
        return "[depth-limited]"
    if isinstance(value, dict):
        sanitized = {}
        for key, nested in value.items():
            key_text = str(key)
            if re.search(
                r"(?:authorization|token|password|secret|api.?key|cookie|session)",
                key_text,
                re.I,
            ):
                continue
            if key_text.lower() in {
                "_source", "source", "document", "documents", "records",
                "hits", "content", "result",
            }:
                continue
            sanitized[key_text] = _sanitize_tool_value(nested, depth + 1)
        return sanitized
    if isinstance(value, list):
        return [_sanitize_tool_value(item, depth + 1) for item in value[:50]]
    if isinstance(value, str):
        return value[:2000]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)[:2000]


def _extract_tool_calls(run_data: dict[str, Any]) -> list[dict[str, Any]]:
    calls = []
    build_runs = run_data.get("Build Tool Call", [])
    for record in _walk_dicts(build_runs):
        tool = record.get("selectedTool")
        arguments = record.get("requestArguments")
        if not isinstance(tool, str):
            continue
        if not isinstance(arguments, dict):
            rpc_body = record.get("rpcBody")
            params = rpc_body.get("params") if isinstance(rpc_body, dict) else None
            arguments = params.get("arguments") if isinstance(params, dict) else {}
        calls.append({
            "tool": tool,
            "arguments": _sanitize_tool_value(arguments),
        })
    return calls


def extract_execution_metadata(value: Any, expected_session_id: str | None = None) -> dict[str, Any]:
    """Extract trace metadata from one n8n execution's stored node run data."""
    if isinstance(value, str):
        try:
            return extract_execution_metadata(json.loads(value), expected_session_id)
        except json.JSONDecodeError:
            return {}
    if not isinstance(value, (dict, list)):
        return {}

    execution = value if isinstance(value, dict) else {}
    execution_data = execution.get("data", execution)
    if not isinstance(execution_data, dict):
        return {}
    workflow_data = execution_data.get("workflowData", execution.get("workflowData", {}))
    if not isinstance(workflow_data, dict):
        workflow_data = {}
    result_data = execution_data.get("resultData", {})
    run_data = result_data.get("runData", {}) if isinstance(result_data, dict) else {}
    if not isinstance(run_data, dict):
        return {}

    records = list(_walk_dicts(run_data))
    prepare_records = [
        item for item in records
        if isinstance(item.get("sessionId"), str)
        and (expected_session_id is None or item.get("sessionId") == expected_session_id)
        and isinstance(item.get("traceId"), str)
    ]
    if not prepare_records:
        return {}
    prepare = prepare_records[0]
    trace_id = prepare["traceId"]

    metadata_records = [
        item for item in records
        if item.get("traceId") == trace_id
        and isinstance(item.get("timingsMs"), dict)
    ]
    if not metadata_records:
        return {}

    metadata = metadata_records[-1]
    tool_calls = _extract_tool_calls(run_data)
    raw_tool_timings = metadata.get("toolTimings")
    if not isinstance(raw_tool_timings, list):
        if tool_calls:
            return {}
        raw_tool_timings = []
    tool_timings = []
    for timing in raw_tool_timings:
        if not isinstance(timing, dict):
            tool_timings.append(timing)
            continue
        normalized_timing = dict(timing)
        if "duration_ms" not in normalized_timing:
            normalized_timing["duration_ms"] = normalized_timing.pop("durationMs", None)
        else:
            normalized_timing.pop("durationMs", None)
        tool_timings.append(normalized_timing)
    return {
        "execution_id": str(execution.get("id")) if execution.get("id") is not None else None,
        "trace_id": trace_id,
        "timings_ms": metadata["timingsMs"],
        "tool_timings": tool_timings,
        "tool_calls": tool_calls,
        "session_id": prepare["sessionId"],
        "workflow_id": str(
            execution.get("workflowId")
            or workflow_data.get("id")
            or ""
        ) or None,
        "workflow_revision_id": (
            workflow_data.get("versionId")
            or execution.get("workflowVersionId")
        ),
    }


def _parse_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except ValueError:
        return None


def _n8n_api_get(url: str, api_key: str, timeout: float) -> dict[str, Any]:
    request = Request(
        url,
        headers={"Accept": "application/json", "X-N8N-API-KEY": api_key},
        method="GET",
    )
    with urlopen(request, timeout=timeout) as response:
        payload = json.loads(response.read().decode("utf-8"))
    if not isinstance(payload, dict):
        raise RuntimeError("n8n Executions API returned a non-object JSON response.")
    return payload


def fetch_execution_metadata(
    base_url: str,
    workflow_id: str,
    session_id: str,
    request_started_at: datetime,
    api_key: str,
    timeout: float,
    wait_seconds: float = 15.0,
) -> dict[str, Any]:
    """Find the exact Chat Trigger execution by its unique sessionId, then read stored node data."""
    deadline = time.monotonic() + wait_seconds
    last_error = "No matching execution was found in the n8n execution list."

    while True:
        cursor = None
        pages = 0
        while pages < 100:
            query: dict[str, str | int] = {"workflowId": workflow_id, "limit": 100}
            if cursor:
                query["cursor"] = cursor
            list_url = f"{base_url.rstrip('/')}/api/v1/executions?{urlencode(query)}"
            listing = _n8n_api_get(list_url, api_key, min(timeout, 20.0))
            executions = listing.get("data", [])
            if not isinstance(executions, list):
                raise RuntimeError("Unexpected n8n Executions API response: 'data' is not a list.")

            candidates = []
            for item in executions:
                if not isinstance(item, dict) or str(item.get("workflowId", "")) != workflow_id:
                    continue
                started = _parse_timestamp(item.get("startedAt"))
                if started is not None and started >= request_started_at - timedelta(seconds=5):
                    candidates.append(item)

            for item in candidates:
                execution_id = item.get("id")
                if execution_id is None:
                    continue
                detail_url = f"{base_url.rstrip('/')}/api/v1/executions/{execution_id}?includeData=true"
                try:
                    detail = _n8n_api_get(detail_url, api_key, min(timeout, 20.0))
                except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
                    last_error = f"Could not read execution {execution_id}: {type(exc).__name__}: {exc}"
                    continue
                found = extract_execution_metadata(detail, expected_session_id=session_id)
                if found:
                    return found

            next_cursor = listing.get("nextCursor")
            if not isinstance(next_cursor, str) or not next_cursor or next_cursor == cursor:
                break
            cursor = next_cursor
            pages += 1
            if time.monotonic() >= deadline:
                break

        if time.monotonic() >= deadline:
            break
        time.sleep(0.5)

    raise RuntimeError(
        f"{last_error} Confirm N8N_API_KEY has execution:list and execution:read access "
        "and that execution data is retained and not redacted."
    )


def post_chat(url: str, case: dict[str, Any], timeout: float) -> tuple[int, str, str, datetime]:
    session_id = f"nexusops-e2e-{uuid.uuid4()}"
    request_started_at = datetime.now(timezone.utc)
    payload = {
        "action": "sendMessage",
        "sessionId": session_id,
        "chatInput": case["query"],
    }
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return response.status, extract_text(raw), session_id, request_started_at
    except HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        return exc.code, extract_text(raw), session_id, request_started_at
    except (URLError, TimeoutError, OSError) as exc:
        return 0, f"{type(exc).__name__}: {exc}", session_id, request_started_at


def main() -> int:
    parser = argparse.ArgumentParser(description="Run NexusOps A01-A22 against the production n8n Chat Trigger.")
    parser.add_argument("--base-url", default="http://localhost:5678", help="n8n API base URL (default: http://localhost:5678)")
    parser.add_argument("--webhook-url", help="Override the full Chat Trigger webhook URL.")
    parser.add_argument("--workflow-id", help="Verified live n8n workflow ID; otherwise N8N_WORKFLOW_ID is used.")
    parser.add_argument(
        "--reference",
        default="docs/verification/agent-e2e-live-reference-v1.json",
        help="Versioned, independently measured synthetic reference JSON.",
    )
    parser.add_argument("--timeout", type=float, default=300, help="Per-case timeout in seconds (default: 300).")
    parser.add_argument("--execution-lookup-timeout", type=float, default=15, help="Maximum seconds to locate A22 in n8n execution history (default: 15).")
    parser.add_argument("--pause-seconds", type=float, default=1, help="Delay between requests (default: 1).")
    parser.add_argument("--report", help="JSON report path (defaults to a timestamped file under reports/).")
    parser.add_argument("--start-at", choices=[case["id"] for case in ALL_CASES], help="Start from a case ID, e.g. A09.")
    args = parser.parse_args()

    if args.timeout <= 0 or args.pause_seconds < 0 or args.execution_lookup_timeout <= 0:
        parser.error("--timeout and --execution-lookup-timeout must be positive; --pause-seconds cannot be negative.")

    try:
        reference_path = Path(args.reference)
        if not reference_path.is_absolute():
            reference_path = ROOT / reference_path
        reference = load_reference(reference_path)
        webhook_url = (
            args.webhook_url
            or os.getenv("NEXUSOPS_PRODUCTION_CHAT_URL")
            or DEFAULT_PRODUCTION_CHAT_URL
        )
        workflow_id = resolve_workflow_id(args.workflow_id)
    except (OSError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        print(f"SETUP FAIL: {exc}", file=sys.stderr)
        return 2

    execution_cases = ALL_CASES
    if args.start_at:
        start = next(i for i, case in enumerate(ALL_CASES) if case["id"] == args.start_at)
        execution_cases = ALL_CASES[start:]

    print("NexusOps Full-System E2E — A01 through A22")
    print(f"Target: {webhook_url}")
    print(f"Verified workflow ID: {workflow_id or 'unavailable; supply --workflow-id or N8N_WORKFLOW_ID'}")
    print(f"Independent reference: {reference.get('reference_id')} ({reference.get('measured_at')})")
    print(f"Cases: {len(execution_cases)} | per-case timeout: {args.timeout:.0f}s | sequential sessions")
    api_key = os.getenv("N8N_API_KEY", "").strip()
    if api_key and workflow_id:
        print("Execution metadata source: matching n8n execution, correlated by session ID")
    else:
        print("Execution metadata: BLOCKED (requires local API key and verified workflow ID)")
    print("-" * 76)

    results = []
    for index, case in enumerate(execution_cases):
        started = time.monotonic()
        metadata: dict[str, Any] = {}
        status, text = 0, ""
        response_verdict, response_detail = "FAIL", ""
        metadata_status = "BLOCKED"
        metadata_detail = ""
        try:
            status, text, session_id, request_started_at = post_chat(webhook_url, case, args.timeout)
            response_verdict, response_detail = evaluate(
                case, text, status, reference=reference
            )
            if api_key and workflow_id:
                try:
                    metadata = fetch_execution_metadata(
                        args.base_url,
                        workflow_id,
                        session_id,
                        request_started_at,
                        api_key,
                        args.timeout,
                        wait_seconds=args.execution_lookup_timeout,
                    )
                    trace_id = metadata.get("trace_id")
                    timings = metadata.get("timings_ms")
                    tool_timings = metadata.get("tool_timings")
                    tool_calls = metadata.get("tool_calls")
                    valid_trace = isinstance(trace_id, str) and re.fullmatch(
                        r"nx-[A-Za-z0-9._:-]{1,120}", trace_id
                    )
                    valid_timings = isinstance(timings, dict) and all(
                        isinstance(timings.get(key), (int, float))
                        and not isinstance(timings.get(key), bool)
                        and math.isfinite(timings[key])
                        and timings[key] >= 0
                        for key in (
                            "pre_answer_pipeline",
                            "answer_generation_and_compose",
                            "total_workflow",
                        )
                    )
                    valid_tools = isinstance(tool_timings, list) and len(tool_timings) > 0 and all(
                        isinstance(item, dict)
                        and isinstance(item.get("tool"), str)
                        and bool(item["tool"].strip())
                        and isinstance(item.get("duration_ms"), (int, float))
                        and not isinstance(item.get("duration_ms"), bool)
                        and math.isfinite(item["duration_ms"])
                        and item["duration_ms"] >= 0
                        for item in tool_timings
                    )
                    expects_no_tool = case["kind"] == "out_of_scope"
                    if expects_no_tool:
                        valid_tools = isinstance(tool_timings, list) and not tool_timings
                    valid_arguments = isinstance(tool_calls, list) and len(tool_calls) > 0 and all(
                        isinstance(item, dict)
                        and isinstance(item.get("tool"), str)
                        and isinstance(item.get("arguments"), dict)
                        for item in tool_calls
                    )
                    if expects_no_tool:
                        valid_arguments = isinstance(tool_calls, list) and not tool_calls
                    valid_workflow = (
                        metadata.get("workflow_id") == workflow_id
                        and isinstance(metadata.get("workflow_revision_id"), str)
                        and bool(metadata["workflow_revision_id"])
                    )
                    if (
                        metadata.get("execution_id")
                        and valid_workflow
                        and valid_trace
                        and valid_timings
                        and valid_tools
                        and valid_arguments
                    ):
                        metadata_status = "PASS"
                        metadata_detail = (
                            "Execution, trace, stage timing, and sanitized tool-call metadata verified."
                        )
                    else:
                        metadata_status = "FAIL"
                        metadata_detail = (
                            "Matching execution was found, but execution, trace, timing, or "
                            "sanitized tool-call/workflow-revision metadata is incomplete or invalid."
                        )
                except HTTPError as exc:
                    metadata_status = "BLOCKED" if exc.code in (401, 403) else "FAIL"
                    metadata_detail = f"n8n execution API returned HTTP {exc.code}."
                except (URLError, TimeoutError, OSError, RuntimeError, ValueError) as exc:
                    metadata_status = "BLOCKED"
                    metadata_detail = f"{type(exc).__name__}: execution metadata unavailable."
            elif not api_key:
                metadata_detail = "N8N_API_KEY is unavailable in the process environment."
            else:
                metadata_detail = "A verified live workflow ID is required for execution correlation."
        except Exception as exc:  # keep the suite running and preserve the failure
            response_verdict, response_detail = "FAIL", f"{type(exc).__name__}: {exc}"
            session_id = None
            request_started_at = None
        elapsed = round(time.monotonic() - started, 2)
        overall_case_verdict = (
            "PASS"
            if response_verdict == "PASS" and metadata_status == "PASS"
            else "FAIL"
        )
        result = {
            "test_id": case["id"],
            "name": case["name"],
            "status": overall_case_verdict,
            "response_status": response_verdict,
            "response_detail": response_detail,
            "metadata_status": metadata_status,
            "metadata_detail": metadata_detail,
            "http_status": status or None,
            "duration_seconds": elapsed,
            "query": case["query"],
            "response": text[:12000],
            "session_id": session_id,
            "request_started_at": request_started_at.isoformat() if request_started_at else None,
            "workflow_id": workflow_id,
            "workflow_revision_id": metadata.get("workflow_revision_id"),
            "execution_id": metadata.get("execution_id"),
            "trace_id": metadata.get("trace_id"),
            "timings_ms": metadata.get("timings_ms"),
            "tool_timings": metadata.get("tool_timings"),
            "tool_calls": metadata.get("tool_calls"),
        }
        results.append(result)
        print(
            f"{case['id']}  {overall_case_verdict:<4}  {elapsed:>7.2f}s  "
            f"response={response_verdict} metadata={metadata_status}  {case['name']}"
        )
        if response_verdict == "FAIL":
            print(f"     response check: {response_detail[:300]}")
        if metadata_status != "PASS":
            print(f"     execution metadata: {metadata_detail[:200]}")
        if index < len(execution_cases) - 1 and args.pause_seconds:
            time.sleep(args.pause_seconds)

    response_passed = sum(item["response_status"] == "PASS" for item in results)
    metadata_passed = sum(item["metadata_status"] == "PASS" for item in results)
    overall_passed = sum(item["status"] == "PASS" for item in results)
    full_suite = args.start_at is None and len(execution_cases) == len(ALL_CASES)
    report = {
        "suite": "NexusOps Full-System E2E A01-A22",
        "target": webhook_url,
        "workflow_id": workflow_id,
        "workflow_identity_status": "configured_not_runtime_verified" if workflow_id else "unverified",
        "reference": {
            "reference_id": reference["reference_id"],
            "measured_at": reference["measured_at"],
            "data_classification": reference["scope"]["data_classification"],
            "reference_path": str(reference_path.relative_to(ROOT)) if reference_path.is_relative_to(ROOT) else str(reference_path),
        },
        "executed_at": datetime.now(timezone.utc).isoformat(),
        "summary": {
            "total": len(results),
            "response_passed": response_passed,
            "metadata_passed": metadata_passed,
            "passed": overall_passed,
            "failed": len(results) - overall_passed,
            "full_suite": full_suite,
            "overall": "PASS" if full_suite and overall_passed == len(results) else "FAIL",
        },
        "results": results,
        "limitations": [
            "A22 reads trace/timing metadata from the matching stored n8n execution, correlated by the unique Chat Trigger sessionId; it never expects metadata in the user-facing chat response.",
            "Execution metadata is looked up independently of response verdicts and is correlated by the unique Chat Trigger sessionId.",
            "The workflow ID is never inferred from the repository export; runtime verification and execution:list/read access are required.",
            "Numeric assertions use the versioned independent synthetic reference; fixed expected values are not copied from the answer.",
            "This suite exercises serial independent Chat Trigger sessions; it does not test concurrent requests.",
            "A partial run (--start-at) is never reported as an overall full-suite PASS.",
        ],
    }

    report_path = ROOT / (
        args.report
        or f"reports/agent-e2e-live-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}.json"
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print("-" * 76)
    print(
        f"SUMMARY: {response_passed}/{len(results)} response PASS | "
        f"{metadata_passed}/{len(results)} metadata PASS | "
        f"{overall_passed}/{len(results)} overall PASS | "
        f"OVERALL {report['summary']['overall']}"
    )
    print(f"Report: {report_path}")
    return 0 if report["summary"]["overall"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
