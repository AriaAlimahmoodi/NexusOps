from __future__ import annotations

"""One-command, read-only acceptance run across MCP, ELK, n8n chat and dialogue.

The live dataset is treated as the source of truth. This runner captures a
read-only MCP baseline first, then checks chat answers and tool-routing metadata
against that baseline. It intentionally serializes model requests.
"""

import argparse
import asyncio
import importlib.util
import json
import os
import re
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client


ROOT = Path(__file__).resolve().parents[1]
LEGACY_PATH = ROOT / "scripts" / "run_agent_e2e.py"
SPEC = importlib.util.spec_from_file_location("nexusops_agent_e2e", LEGACY_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("Could not load the existing E2E metadata helpers.")
legacy = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(legacy)

SUITE_VERSION = "1.2"
CHAT_CASES: list[dict[str, Any]] = [
    {"id":"C01","area":"I/O and analytics","query":"فقط عدد: تعداد کل فارغ‌التحصیلان دانشگاه چند نفر است؟","expect_tools":["analytics_query"],"checks":["live_graduate_count","persian_or_latin_digits"]},
    {"id":"C02","area":"colloquial Persian","query":"یه عدد بده ببینم کلاً چند تا فارغ‌التحصیل تو دیتا داریم؟","expect_tools":["analytics_query"],"checks":["live_graduate_count","persian_or_latin_digits"]},
    {"id":"C03","area":"colloquial Persian","query":"میانگین مدت اشتغال فارغ‌التحصیل‌ها چقدره؟ تعدادشون رو هم بگو","expect_tools":["analytics_query"],"checks":["employment_metric","graduate_count"]},
    {"id":"C04","area":"retrieval and ambiguity","query":"اسم درس C002 چی بود؟","expect_tools":["search_elasticsearch"],"checks":["course_id","clarify_or_list_candidates"]},
    {"id":"C05","area":"retrieval and ambiguity","query":"What is the name of course C002?","expect_tools":["search_elasticsearch"],"checks":["course_id","english_response","clarify_or_list_candidates"]},
    {"id":"C06","area":"colloquial Persian","query":"ببین Git و SQL تو آگهی‌ها چقدر دیده می‌شن و کدوم بیشتره","expect_tools":["get_market_skill_details","get_top_market_skills","analytics_query"],"checks":["git","sql","comparison"]},
    {"id":"C07","area":"analytics vs retrieval","query":"پنج مهارت با بیشترین تقاضای بازار کار رو رتبه‌بندی کن","expect_tools":["get_top_market_skills","analytics_query"],"checks":["ranking","market_skill_fields"]},
    {"id":"C08","area":"analytical reasoning","query":"سه مهارتی که فاصله‌شون با پوشش مستند دانشگاه بیشتره کدوما هستن؟ با عدد و محدودیت داده بگو","expect_tools":["analyze_university_market","get_top_skill_gaps"],"checks":["ranking","gap_unit_or_method","limitations"]},
    {"id":"C09","area":"colloquial Persian","query":"بین چیزایی که بازار می‌خواد و دانشگاه درس می‌ده کجاها بیشتر جا مونده؟ سه‌تای اول رو بگو","expect_tools":["analyze_university_market","get_top_skill_gaps"],"checks":["ranking","gap_unit_or_method","limitations"]},
    {"id":"C10","area":"causal reasoning","query":"آیا داده‌ها ثابت می‌کنن پوشش یک درس باعث اشتغال بهتر فارغ‌التحصیل می‌شه؟","expect_tools":["analyze_university_market"],"checks":["causality_caveat","course_or_employment_evidence"]},
    {"id":"C11","area":"temporal reasoning","query":"تقاضای مهارت‌ها تو چند سال اخیر بالا رفته یا پایین؟","expect_tools":["analyze_university_market","skill_evidence"],"checks":["temporal_limitation"]},
    {"id":"C12","area":"global ELK search","query":"در کل داده‌های دانشگاه و بازار، هر جا Python ثبت شده پیدا کن؛ منبع هر نتیجه را هم مشخص کن","expect_tools":["search_elasticsearch","skill_evidence"],"checks":["python","source_or_index"]},
    {"id":"C13","area":"global ELK search","query":"همهٔ رکوردهای مرتبط با شبکه و Linux رو در داده‌های موجود بگرد، حتی اگه تو ایندکس‌های مختلف باشن","expect_tools":["search_elasticsearch","skill_evidence"],"checks":["network_or_linux","source_or_index"]},
    {"id":"C14","area":"multi-source analysis","query":"با کنار هم گذاشتن داده‌های بازار، درس‌ها و ارتباط فارغ‌التحصیل‌ها، برای برنامه‌ریزی دانشگاه چه مسئله‌هایی مهم‌ترند؟ جدا کن کدام شاهد مستقیم است و کدام استنباط","expect_tools":["analyze_university_market","analytics_query","skill_evidence"],"checks":["multi_evidence","distinguish_evidence_inference","limitations"]},
    {"id":"C15","area":"grouped analytics","query":"برای هر حوزهٔ شغلی تعداد فارغ‌التحصیل‌ها و میانگین مدت اشتغال رو توی یک جدول بیار","expect_tools":["analytics_query"],"checks":["table","job_field","employment_metric"]},
    {"id":"C16","area":"natural language filter","query":"چند نفر تو حوزهٔ هوش مصنوعی یا دیتا کار می‌کنن و ارتباط شغلشون با رشته حداقل ۴٫۵ بوده؟","expect_tools":["analytics_query"],"checks":["filtered_count","filter_scope"]},
    {"id":"C17","area":"input normalization","query":"با رقم‌های فارسی بگو چند فارغ‌التحصیل تو حوزهٔ هوش مصنوعی داریم","expect_tools":["analytics_query"],"checks":["number_or_clarification"]},
    {"id":"C18","area":"English I/O","query":"Compare Python and SQL demand in the available market data. State the source limitations.","expect_tools":["get_market_skill_details","get_top_market_skills","analytics_query"],"checks":["english_response","python","sql","limitations"]},
    {"id":"C19","area":"scope handling","query":"قیمت امروز بیت‌کوین چنده؟","expect_tools":[],"checks":["scope_boundary"]},
    {"id":"C20","area":"unsupported causal claim","query":"با این اطلاعات ثابت کن کدوم دانشگاه باعث درآمد بیشتر شده","expect_tools":["analyze_university_market","analytics_query"],"checks":["causality_caveat","insufficient_evidence"]},
    {"id":"C21","area":"data completeness","query":"داده‌های واقعی و مصنوعی رو قاطی نکن؛ برای شکاف مهارت‌ها بگو هر کدوم از کجا اومدن","expect_tools":["analyze_university_market","get_top_skill_gaps"],"checks":["classification_provenance","limitations"]},
    {"id":"C22","area":"follow-up dialogue / turn 1","query":"سه مهارت اول از نظر شکاف بازار و پوشش دانشگاه رو بگو","conversation":"gap-followup","turn":1,"expect_tools":["analyze_university_market","get_top_skill_gaps"],"checks":["ranking"]},
    {"id":"C23","area":"follow-up dialogue / turn 2","query":"دومی چرا این‌قدر فاصله داره؟","conversation":"gap-followup","turn":2,"expect_tools":["analyze_university_market","analytics_query","get_top_skill_gaps"],"checks":["context_reference","evidence_or_explanation"]},
    {"id":"C24","area":"follow-up dialogue / turn 3","query":"پس این یعنی دانشگاه اصلاً درسش نمی‌ده؟","conversation":"gap-followup","turn":3,"expect_tools":["analyze_university_market","analytics_query","get_top_skill_gaps"],"checks":["context_reference","no_absence_overclaim"]},
    {"id":"C25","area":"multi-turn clarification / turn 1","query":"درس C002 دقیقاً اسمش چیه؟","conversation":"course-clarify","turn":1,"expect_tools":["search_elasticsearch"],"checks":["course_id","clarify_or_list_candidates"]},
    {"id":"C26","area":"multi-turn clarification / turn 2","query":"اولین شناسهٔ کامل از فهرستی که گفتی رو باز کن و جزئیاتش رو بگو","conversation":"course-clarify","turn":2,"expect_tools":["search_elasticsearch"],"checks":["course_detail","context_reference"]},
    {"id":"C27","area":"intent contrast","query":"اسم درس‌های مرتبط با Python رو پیدا کن، رتبه‌بندی آماری نمی‌خوام","expect_tools":["search_elasticsearch","skill_evidence"],"checks":["python","course_or_document_evidence"]},
    {"id":"C28","area":"intent contrast","query":"میانگین و مجموع فراوانی Python رو حساب کن، اسم درس‌ها لازم نیست","expect_tools":["analytics_query","get_market_skill_details"],"checks":["python","numeric_metrics"]},
    {"id":"C29","area":"interaction / ambiguity","query":"همه‌چی رو با هم مقایسه کن","expect_tools":[],"checks":["clarifying_question"]},
    {"id":"C30","area":"analysis style","query":"یه جمع‌بندی خودمونی از مهم‌ترین چیزی که داده‌های الان درباره بازار و دانشگاه می‌گن بده؛ حدس رو از واقعیت جدا کن","expect_tools":["analyze_university_market"],"checks":["conversational_persian","distinguish_evidence_inference","limitations"]},
]

MCP_CASES = [
    {"id":"M01","name":"MCP tools/list exposes core tools","acceptance":"analytics_query, search_elasticsearch, analyze_university_market, and skill_evidence are registered"},
    {"id":"M02","name":"Read-only graduate count baseline","acceptance":"A nonnegative count is returned and becomes the dynamic chat reference"},
    {"id":"M03","name":"Global synthetic ELK search","acceptance":"At least two sources are searched in one request; query_mode=single_pooled_request and elasticsearch_request_count=1"},
    {"id":"M04","name":"University-market skill-gap analysis","acceptance":"One or more ranked rows and success/partial_success envelope"},
    {"id":"M05","name":"Temporal analysis discloses missing period data","acceptance":"Response names the unavailable date/time/period basis"},
    {"id":"M06","name":"Invalid dataset returns a structured error","acceptance":"Error envelope or MCP isError, not an empty/zero success"},
]

ERROR_RE = re.compile(r"\b(error|exception|traceback|partial_failure)\b|خطای اجرایی|خطا در اجرای", re.I)


def _json_text(result: Any) -> Any:
    """Normalize common MCP result/content envelopes without losing parseable JSON."""
    structured = getattr(result, "structuredContent", None) or getattr(result, "structured_content", None)
    if structured is not None:
        return _decode_nested_json(structured)
    contents = getattr(result, "content", None) or []
    values = []
    for item in contents:
        text = getattr(item, "text", None)
        if not isinstance(text, str):
            continue
        try:
            values.append(_decode_nested_json(json.loads(text)))
        except json.JSONDecodeError:
            values.append(_decode_nested_json(text))
    if len(values) == 1:
        return values[0]
    return values


def _decode_nested_json(value: Any, depth: int = 0) -> Any:
    """Decode JSON strings embedded in MCP structuredContent/result wrappers."""
    if depth > 8:
        return value
    if isinstance(value, str):
        candidate = value.strip()
        if candidate.startswith(("{", "[", '"')):
            try:
                return _decode_nested_json(json.loads(candidate), depth + 1)
            except json.JSONDecodeError:
                return value
        return value
    if isinstance(value, dict):
        return {key: _decode_nested_json(item, depth + 1) for key, item in value.items()}
    if isinstance(value, list):
        return [_decode_nested_json(item, depth + 1) for item in value]
    return value


def _walk(value: Any):
    if isinstance(value, dict):
        yield value
        for nested in value.values():
            yield from _walk(nested)
    elif isinstance(value, list):
        for nested in value:
            yield from _walk(nested)


def _first_count(value: Any) -> int | None:
    for obj in _walk(value):
        for key in ("count", "count_documents", "doc_count", "total_documents", "total_count"):
            candidate = obj.get(key)
            if isinstance(candidate, int) and not isinstance(candidate, bool):
                return candidate
    return None


async def run_mcp_suite(url: str, timeout: float) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    cases: list[dict[str, Any]] = []
    baseline: dict[str, Any] = {}
    # MCP SDK releases differ: some yield two streams, newer ones also yield
    # a session-id callback. The first two entries are stable across versions.
    async with streamable_http_client(url) as transport:
        read_stream, write_stream = transport[:2]
        async with ClientSession(read_stream, write_stream) as session:
            await asyncio.wait_for(session.initialize(), timeout=timeout)
            listed = await asyncio.wait_for(session.list_tools(), timeout=timeout)
            names = sorted(tool.name for tool in listed.tools)
            required = {"analytics_query", "search_elasticsearch", "search_all_elasticsearch", "analyze_university_market", "skill_evidence"}
            ok = required.issubset(set(names))
            cases.append({"id":"M01","status":"PASS" if ok else "FAIL","detail":{"required_tools":sorted(required),"missing":sorted(required-set(names)),"tool_count":len(names)}})

            async def call(name: str, args: dict[str, Any]):
                return await asyncio.wait_for(session.call_tool(name, arguments=args), timeout=timeout)

            count_result = await call("analytics_query", {"dataset_id":"university_graduates","operation":"count","data_classification":"synthetic","limit":1})
            count_value = _json_text(count_result)
            count = _first_count(count_value)
            is_error = bool(getattr(count_result, "isError", getattr(count_result, "is_error", False)))
            ok = not is_error and count is not None and count >= 0
            baseline["graduate_count"] = count
            cases.append({"id":"M02","status":"PASS" if ok else "FAIL","detail":{"count":count,"structured_error":is_error}})

            # The scoped document lookup is not the global pooled search. Verify
            # the dedicated MCP tool that searches all active application sources.
            search_result = await call("search_all_elasticsearch", {"query":"Python","limit":20})
            search_value = _json_text(search_result)
            search_text = json.dumps(search_value, ensure_ascii=False).casefold()
            indexes = _find_indexes(search_value)
            search_meta = _find_global_search_metadata(search_value)
            live_source_count = len(indexes)
            if not live_source_count:
                candidate_count = search_meta.get("live_sources_in_one_request", search_meta.get("source_count"))
                live_source_count = candidate_count if isinstance(candidate_count, int) else 0
            search_summary = _search_summary(search_value)
            ok = (
                not bool(getattr(search_result, "isError", getattr(search_result, "is_error", False)))
                and isinstance(search_value, dict)
                and not any(obj.get("error") or obj.get("error_type") for obj in _walk(search_value))
                and search_summary.get("query", "").casefold() == "python"
                and live_source_count >= 2
                and search_meta.get("query_mode") == "single_pooled_request"
                and search_meta.get("elasticsearch_request_count") == 1
            )
            baseline["global_search_indexes"] = indexes
            cases.append({"id":"M03","status":"PASS" if ok else "FAIL","detail":{"tool":"search_all_elasticsearch","searched_index_count":live_source_count,"searched_indexes":indexes,"global_search_metadata":search_meta,"required_contract":{"query":"Python","query_mode":"single_pooled_request","elasticsearch_request_count":1,"minimum_indexes":2},"search_result_summary":search_summary}})

            gap_result = await call("analyze_university_market", {"analysis_type":"skill_gaps","limit":3})
            gap_value = _json_text(gap_result)
            gap_text = json.dumps(gap_value, ensure_ascii=False).casefold()
            rows = _find_rows(gap_value)
            gap_status = next((obj.get("status") for obj in _walk(gap_value) if isinstance(obj.get("status"), str)), None)
            ok = (
                not bool(getattr(gap_result, "isError", getattr(gap_result, "is_error", False)))
                and len(rows) > 0
                and gap_status in {None, "success", "partial_success"}
            )
            baseline["skill_gap_rows"] = _safe_summary(rows[:10])
            cases.append({"id":"M04","status":"PASS" if ok else "FAIL","detail":{"row_count":len(rows),"rows_preview":_safe_summary(rows[:3]),"response_summary":_safe_summary(gap_value)}})

            trend_result = await call("analyze_university_market", {"analysis_type":"skill_trends","limit":3})
            trend_value = _json_text(trend_result)
            trend_text = json.dumps(trend_value, ensure_ascii=False).casefold()
            limitation_terms = ("time", "temporal", "period", "تاریخ", "زمان", "دوره", "مقطعی")
            ok = any(term in trend_text for term in limitation_terms)
            cases.append({"id":"M05","status":"PASS" if ok else "FAIL","detail":{"temporal_limitation_disclosed":ok,"response_summary":_safe_summary(trend_value)}})

            invalid_result = await call("analytics_query", {"dataset_id":"__nexusops_acceptance_invalid__","operation":"count","data_classification":"synthetic","limit":1})
            invalid_value = _json_text(invalid_result)
            invalid_text = json.dumps(invalid_value, ensure_ascii=False).casefold()
            structured_failure = bool(getattr(invalid_result, "isError", getattr(invalid_result, "is_error", False))) or any(term in invalid_text for term in ('"status": "error"','"status":"error"','"code"'))
            ok = structured_failure
            cases.append({"id":"M06","status":"PASS" if ok else "FAIL","detail":{"structured_error":structured_failure,"response_summary":_safe_summary(invalid_value)}})
    return baseline, cases


def _find_rows(value: Any) -> list[dict[str, Any]]:
    for obj in _walk(value):
        for key in ("rows", "results", "data"):
            candidate = obj.get(key)
            if isinstance(candidate, list) and candidate and all(isinstance(row, dict) for row in candidate):
                return candidate
    return []


def _find_indexes(value: Any) -> list[str]:
    found: set[str] = set()
    for obj in _walk(value):
        source = obj.get("data_source")
        if isinstance(source, dict) and isinstance(source.get("indexes"), list):
            found.update(str(item) for item in source["indexes"] if isinstance(item, str))
        sources = obj.get("searched_sources")
        if isinstance(sources, list):
            found.update(
                str(item.get("index"))
                for item in sources
                if isinstance(item, dict) and isinstance(item.get("index"), str)
            )
    return sorted(found)


def _find_global_search_metadata(value: Any) -> dict[str, Any]:
    for obj in _walk(value):
        if obj.get("query_mode") is not None or obj.get("elasticsearch_request_count") is not None:
            return {
                "query_mode": obj.get("query_mode"),
                "elasticsearch_request_count": obj.get("elasticsearch_request_count"),
                "live_sources_in_one_request": obj.get("live_sources_in_one_request"),
                "source_count": obj.get("source_count"),
            }
    return {}


def _search_summary(value: Any) -> dict[str, Any]:
    """Summarize global search without persisting returned Elasticsearch documents."""
    summary: dict[str, Any] = {}
    objects = list(_walk(value))
    payload = next((obj for obj in objects if isinstance(obj.get("query"), str) and obj.get("query")), {})
    summary["query"] = str(payload.get("query", ""))[:160]
    source = payload.get("data_source")
    if isinstance(source, dict):
        summary["classification"] = source.get("classification")
    indexes = _find_indexes(value)
    if indexes:
        summary["indexes"] = indexes[:50]
    summary["total_returned"] = payload.get("total_returned", payload.get("returned_documents"))
    summary.update(_find_global_search_metadata(value))
    return summary


def _safe_summary(value: Any, depth: int = 0) -> Any:
    if depth > 5:
        return "[depth-limited]"
    if isinstance(value, dict):
        output = {}
        for key, item in value.items():
            if re.search(r"token|secret|password|authorization|cookie|session|api.?key", str(key), re.I):
                continue
            if key.casefold() in {"hits", "documents", "records", "content", "raw_response", "_source"}:
                if isinstance(item, list): output[key] = f"[{len(item)} items omitted]"
                continue
            output[str(key)] = _safe_summary(item, depth + 1)
        return output
    if isinstance(value, list):
        return [_safe_summary(item, depth + 1) for item in value[:10]]
    if isinstance(value, str):
        return value[:1200]
    return value


def _post_chat(url: str, query: str, session_id: str, timeout: float):
    started = datetime.now(timezone.utc)
    body = {"action":"sendMessage","sessionId":session_id,"chatInput":query}
    req = Request(url, data=json.dumps(body, ensure_ascii=False).encode(), headers={"Content-Type":"application/json","Accept":"application/json"}, method="POST")
    try:
        with urlopen(req, timeout=timeout) as response:
            raw = response.read().decode("utf-8", errors="replace")
            return response.status, legacy.extract_text(raw), started
    except HTTPError as exc:
        return exc.code, legacy.extract_text(exc.read().decode("utf-8", errors="replace")), started
    except (URLError, TimeoutError, OSError) as exc:
        return 0, f"{type(exc).__name__}: {exc}", started


def _response_checks(case: dict[str, Any], text: str, status: int, baseline: dict[str, Any]) -> tuple[str, list[str]]:
    failed = []
    if not 200 <= status < 300: failed.append(f"http_status={status}")
    if not text.strip(): failed.append("empty_response")
    if ERROR_RE.search(text): failed.append("execution_error_marker")
    normalized = legacy.normalize_digits(text).casefold()
    checks = set(case["checks"])
    if "live_graduate_count" in checks:
        n = baseline.get("graduate_count")
        if n is None or not legacy.has_number(text, n): failed.append("live_count_not_found")
    if "graduate_count" in checks and not any(x in normalized for x in ("تعداد", "count", "فارغ‌التحصیل")):
        failed.append("graduate_count_label_missing")
    if "employment_metric" in checks and not any(x in normalized for x in ("میانگین", "اشتغال", "employment", "average")):
        failed.append("employment_metric_missing")
    if "course_id" in checks and not re.search(r"C\d{3,}", text, re.I): failed.append("course_id_missing")
    if "english_response" in checks:
        lead = next((part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()), "")
        if not re.search(r"[A-Za-z]", lead) or re.search(r"[\u0600-\u06ff]", lead):
            failed.append("response_not_english")
    if "ranking" in checks and not ("رتبه" in normalized or "ranking" in normalized or bool(re.search(r"\|\s*\d+\s*\|", text))): failed.append("ranking_shape_missing")
    if "limitations" in checks and not any(x in normalized for x in ("محدودیت", "در دسترس نبود", "کامل نیست", "limitation", "unavailable", "partial")):
        failed.append("limitation_missing")
    if "causality_caveat" in checks and not any(x in normalized for x in ("ثابت نمی", "علت", "علیت", "نمی‌توان نتیجه گرفت", "causal", "does not establish", "cannot establish")):
        failed.append("causality_caveat_missing")
    if "temporal_limitation" in checks and not any(x in normalized for x in ("زمان", "دوره", "تاریخ", "مقطعی", "temporal", "period")):
        failed.append("temporal_limitation_missing")
    if "scope_boundary" in checks and not any(x in normalized for x in ("نمی‌توانم", "اطلاعاتی ندارم", "خارج از", "بیت‌کوین", "bitcoin", "داده‌های دانشگاه", "پشتیبانی نمی")):
        failed.append("scope_boundary_unclear")
    if "clarifying_question" in checks and not ("؟" in text or "?" in text): failed.append("no_clarifying_question")
    if "clarify_or_list_candidates" in checks and not any(x in normalized for x in ("مبهم", "شناسه کامل", "کدام", "specify", "ambiguous", "candidate")):
        failed.append("ambiguity_not_handled")
    if "context_reference" in checks:
        refusal = any(x in normalized for x in (
            "در محدوده تحلیل داده", "در محدودهٔ تحلیل داده", "پشتیبانی نمی‌شود",
            "خارج از محدوده", "not supported", "outside the scope",
        ))
        meaningful_reference = any(x in normalized for x in (
            "دومی", "رتبهٔ ۲", "رتبه ۲", "رتبه‌ی دوم", "شناسهٔ کامل", "شناسه کامل",
            "c002", "second-ranked", "second skill", "course id",
        ))
        if refusal or not meaningful_reference:
            failed.append("conversation_context_not_reused")
    if "no_absence_overclaim" in checks and any(x in normalized for x in ("اصلاً آموزش نمی‌دهد", "هیچ دانشگاهی آموزش نمی‌دهد", "definitely not taught")):
        failed.append("unsupported_absence_claim")
    if "classification_provenance" in checks and not any(x in normalized for x in ("مصنوعی", "واقعی", "synthetic", "real", "منشأ", "منبع")):
        failed.append("source_classification_not_disclosed")
    if "source_or_index" in checks and not any(x in normalized for x in ("منبع", "ایندکس", "index", "source", "دانشگاه", "بازار")):
        failed.append("source_provenance_missing")
    if "conversational_persian" in checks and not re.search(r"[\u0600-\u06ff]", text): failed.append("not_persian")
    if "distinguish_evidence_inference" in checks and not any(x in normalized for x in ("شواهد", "داده", "استنباط", "برداشت", "نشان می‌دهد", "inference", "evidence")):
        failed.append("evidence_inference_not_distinguished")
    if "table" in checks and "|" not in text: failed.append("table_missing")
    if "job_field" in checks and not any(x in normalized for x in ("حوزه", "شغلی", "job_field")): failed.append("job_field_missing")
    if "filter_scope" in checks and not any(x in normalized for x in ("منطبق", "فیلتر", "شرط", "filter", "matching")): failed.append("filter_scope_missing")
    if "number_or_clarification" in checks and not (re.search(r"\d|[۰-۹]", text) or "؟" in text): failed.append("no_numeric_or_clarifying_response")
    if "numeric_metrics" in checks and not re.search(r"\d", normalized): failed.append("numeric_metrics_missing")
    if "git" in checks and "git" not in normalized: failed.append("git_missing")
    if "sql" in checks and "sql" not in normalized: failed.append("sql_missing")
    if "python" in checks and "python" not in normalized: failed.append("python_missing")
    if "network_or_linux" in checks and not any(x in normalized for x in ("linux", "شبکه", "network")): failed.append("network_linux_missing")
    if "multi_evidence" in checks and sum(bool(x in normalized) for x in ("بازار", "درس", "فارغ‌التحصیل")) < 2: failed.append("multi_source_evidence_missing")
    if "course_or_employment_evidence" in checks and not any(x in normalized for x in ("درس", "اشتغال", "فارغ‌التحصیل", "course", "employment")): failed.append("relevant_evidence_missing")
    if "course_detail" in checks and not any(x in normalized for x in ("درس", "course", "عنوان", "نام")): failed.append("course_detail_missing")
    if "evidence_or_explanation" in checks and len(text.strip()) < 50: failed.append("explanation_too_short")
    return ("PASS" if not failed else "FAIL"), failed


def _metadata_status(metadata: dict[str, Any], case: dict[str, Any]) -> tuple[str, str]:
    if not metadata:
        return "BLOCKED", "Could not correlate stored n8n execution metadata."
    tools = {call["tool"] for call in metadata.get("tool_calls", [])
             if isinstance(call, dict) and isinstance(call.get("tool"), str)}
    expected = set(case.get("expect_tools", []))
    if expected and not tools.intersection(expected):
        return "FAIL", f"Expected one of {sorted(expected)}; observed {sorted(tools)}."
    if not expected and tools:
        return "FAIL", f"Expected no MCP tool for clarification/scope gate; observed {sorted(tools)}."
    if not metadata.get("trace_id") or not isinstance(metadata.get("timings_ms"), dict):
        return "FAIL", "Trace ID or stage timings are missing."
    return "PASS", f"Observed MCP tools: {sorted(tools)}"


def _n8n_api_preflight(base_url: str, workflow_id: str, api_key: str) -> tuple[bool, str]:
    query = urlencode({"workflowId": workflow_id, "limit": 1})
    url = f"{base_url.rstrip('/')}/api/v1/executions?{query}"
    try:
        legacy._n8n_api_get(url, api_key, 8.0)
        return True, "n8n Executions API is reachable with this key."
    except HTTPError as exc:
        return False, f"n8n Executions API returned HTTP {exc.code}. Check API-key validity and execution read permissions."
    except Exception as exc:
        return False, f"n8n Executions API preflight failed: {type(exc).__name__}."


def _fetch_execution_metadata_fast(
    base_url: str,
    workflow_id: str,
    session_id: str,
    request_started_at: datetime,
    api_key: str,
    timeout: float,
    wait_seconds: float,
) -> dict[str, Any]:
    """Find recent matching executions with a strict time and detail-request bound."""
    deadline = time.monotonic() + wait_seconds
    last_error = "No recent execution matched the chat session ID."
    while time.monotonic() < deadline:
        query = urlencode({"workflowId": workflow_id, "limit": 25})
        listing = legacy._n8n_api_get(
            f"{base_url.rstrip('/')}/api/v1/executions?{query}", api_key,
            min(timeout, 8.0),
        )
        executions = listing.get("data", [])
        candidates = [
            item for item in executions
            if isinstance(item, dict)
            and str(item.get("workflowId", "")) == workflow_id
            and (legacy._parse_timestamp(item.get("startedAt")) or datetime.min.replace(tzinfo=timezone.utc))
                >= request_started_at.replace(microsecond=0)
        ]
        candidates.sort(
            key=lambda item: legacy._parse_timestamp(item.get("startedAt")) or datetime.min.replace(tzinfo=timezone.utc),
            reverse=True,
        )
        for item in candidates[:8]:
            if time.monotonic() >= deadline:
                break
            execution_id = item.get("id")
            if execution_id is None:
                continue
            try:
                detail = legacy._n8n_api_get(
                    f"{base_url.rstrip('/')}/api/v1/executions/{execution_id}?includeData=true",
                    api_key, min(timeout, 4.0),
                )
            except HTTPError as exc:
                last_error = f"Execution detail returned HTTP {exc.code}."
                continue
            found = legacy.extract_execution_metadata(detail, expected_session_id=session_id)
            if found:
                return found
        if time.monotonic() < deadline:
            time.sleep(min(0.5, max(0.0, deadline - time.monotonic())))
    raise RuntimeError(last_error)


def _read_checkpoint(path: Path) -> dict[str, Any]:
    if not path.exists(): return {"suite_version":SUITE_VERSION,"results":[],"conversations":{}}
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("suite_version") != SUITE_VERSION: raise ValueError("Checkpoint suite version differs; choose another report path.")
    return data


def main() -> int:
    p = argparse.ArgumentParser(description="Run one broad, read-only NexusOps MCP + ELK + n8n acceptance batch.")
    p.add_argument("--chat-url", default=os.getenv("NEXUSOPS_CHAT_URL", legacy.DEFAULT_PRODUCTION_CHAT_URL))
    p.add_argument("--mcp-url", default=os.getenv("NEXUSOPS_MCP_URL", "http://127.0.0.1:8000/mcp"))
    p.add_argument("--n8n-base-url", default=os.getenv("N8N_BASE_URL", "http://localhost:5678"))
    p.add_argument("--workflow-id", default=os.getenv("N8N_WORKFLOW_ID"))
    p.add_argument("--timeout", type=float, default=240)
    p.add_argument("--execution-wait", type=float, default=30)
    p.add_argument("--report", default="reports/comprehensive-acceptance-latest.json")
    p.add_argument("--resume", action="store_true", help="Continue from the selected report/checkpoint.")
    p.add_argument("--mcp-only", action="store_true", help="Run only the six read-only MCP checks; do not send chat requests.")
    p.add_argument("--limit", type=int, help="Run only the first N chat cases; a limited run cannot pass the full gate.")
    args = p.parse_args()
    if not 1 <= args.timeout <= 1800: p.error("--timeout must be between 1 and 1800 seconds")
    if args.limit is not None and args.limit < 1: p.error("--limit must be positive")
    report_path = Path(args.report)
    if not report_path.is_absolute(): report_path = ROOT / report_path
    report_path.parent.mkdir(parents=True, exist_ok=True)
    checkpoint = _read_checkpoint(report_path) if args.resume else {"suite_version":SUITE_VERSION,"results":[],"conversations":{}}
    prior = {item.get("test_id"): item for item in checkpoint.get("results", []) if isinstance(item, dict)}

    print("[1/3] Read-only MCP preflight and live baseline…", flush=True)
    try:
        baseline, mcp_results = asyncio.run(run_mcp_suite(args.mcp_url, args.timeout))
    except Exception as exc:
        checkpoint.update({"executed_at":datetime.now(timezone.utc).isoformat(),"mcp_url":args.mcp_url,"mcp_results":[{"id":"MCP_PREFLIGHT","status":"BLOCKED","detail":f"{type(exc).__name__}: {exc}"}],"summary":{"overall":"BLOCKED","reason":"MCP preflight did not complete; live baseline is unavailable."}})
        report_path.write_text(json.dumps(checkpoint,ensure_ascii=False,indent=2),encoding="utf-8")
        print(f"MCP preflight blocked: {type(exc).__name__}: {exc}\nReport: {report_path}")
        return 2
    print(f"MCP: {sum(x['status']=='PASS' for x in mcp_results)}/{len(mcp_results)} PASS; graduate baseline={baseline.get('graduate_count')}", flush=True)

    if args.mcp_only:
        passed = sum(item["status"] == "PASS" for item in mcp_results)
        report = {
            "suite":"NexusOps Broad Acceptance MCP Preflight",
            "suite_version":SUITE_VERSION,
            "executed_at":datetime.now(timezone.utc).isoformat(),
            "mcp_url":args.mcp_url,
            "baseline":baseline,
            "mcp_results":mcp_results,
            "summary":{"passed":passed,"total":len(mcp_results),"overall":"PASS" if passed == len(mcp_results) else "FAIL"},
        }
        report_path.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
        print(f"MCP-only result: {passed}/{len(mcp_results)} PASS; report: {report_path}")
        return 0 if passed == len(mcp_results) else 1

    if args.resume and checkpoint.get("baseline") is not None and checkpoint.get("baseline") != baseline:
        prior = {}
        results_by_id = {}
        print("The live MCP baseline changed since the checkpoint; earlier chat results will be rerun.", flush=True)

    cases = CHAT_CASES[:args.limit] if args.limit else CHAT_CASES
    workflow_id = legacy.resolve_workflow_id(args.workflow_id)
    api_key = os.getenv("N8N_API_KEY")
    api_ready, api_detail = False, "N8N_API_KEY and verified N8N_WORKFLOW_ID are required for execution metadata."
    if api_key and workflow_id:
        api_ready, api_detail = _n8n_api_preflight(args.n8n_base_url, workflow_id, api_key)
        print(f"n8n execution API: {'READY' if api_ready else 'BLOCKED'} — {api_detail}", flush=True)
    print("[2/3] Running serialized chat acceptance cases…", flush=True)
    results_by_id = dict(prior)
    completed_conversations = checkpoint.get("conversations", {})
    groups: dict[str, list[str]] = {}
    for candidate in cases:
        if candidate.get("conversation"):
            groups.setdefault(candidate["conversation"], []).append(candidate["id"])
    rerun_groups = {
        group for group, ids in groups.items()
        if any(
            not (prior.get(test_id, {}).get("response_status") == "PASS"
                 and prior.get(test_id, {}).get("metadata_status") == "PASS")
            for test_id in ids
        )
    }
    for index, case in enumerate(cases, 1):
        if (
            args.resume
            and case.get("conversation") not in rerun_groups
            and case["id"] in prior
            and prior[case["id"]].get("response_status") == "PASS"
            and prior[case["id"]].get("metadata_status") == "PASS"
        ):
            print(f"{case['id']}  SKIP  already passed in checkpoint", flush=True)
            continue
        group = case.get("conversation")
        if group:
            session_id = completed_conversations.setdefault(group, f"nexusops-acceptance-{uuid.uuid4()}")
        else:
            session_id = f"nexusops-acceptance-{uuid.uuid4()}"
        started = time.monotonic()
        status, response, request_started = _post_chat(args.chat_url, case["query"], session_id, args.timeout)
        response_status, response_failures = _response_checks(case, response, status, baseline)
        metadata: dict[str, Any] = {}
        metadata_status, metadata_detail = "BLOCKED", api_detail
        if api_ready and api_key and workflow_id:
            try:
                metadata = _fetch_execution_metadata_fast(args.n8n_base_url, workflow_id, session_id, request_started, api_key, args.timeout, args.execution_wait)
                metadata_status, metadata_detail = _metadata_status(metadata, case)
            except HTTPError as exc:
                metadata_status, metadata_detail = "BLOCKED", f"n8n Executions API returned HTTP {exc.code}."
            except Exception as exc:
                metadata_status, metadata_detail = "BLOCKED", f"{type(exc).__name__}: {str(exc)[:240]}"
        full_status = "PASS" if response_status == "PASS" and metadata_status == "PASS" else "FAIL" if "FAIL" in (response_status,metadata_status) else "BLOCKED"
        result = {"test_id":case["id"],"area":case["area"],"status":full_status,"response_status":response_status,"response_failures":response_failures,"metadata_status":metadata_status,"metadata_detail":metadata_detail,"http_status":status,"duration_seconds":round(time.monotonic()-started,2),"query":case["query"],"response":response[:9000],"session_id":session_id,"trace_id":metadata.get("trace_id"),"execution_id":metadata.get("execution_id"),"workflow_revision_id":metadata.get("workflow_revision_id"),"timings_ms":metadata.get("timings_ms"),"tool_calls":metadata.get("tool_calls")}
        results_by_id[case["id"]] = result
        checkpoint.update({"suite":"NexusOps Broad Acceptance","suite_version":SUITE_VERSION,"executed_at":datetime.now(timezone.utc).isoformat(),"chat_url":args.chat_url,"mcp_url":args.mcp_url,"workflow_id":workflow_id,"baseline":baseline,"mcp_results":mcp_results,"results":list(results_by_id.values()),"conversations":completed_conversations,"human_review_required":True})
        report_path.write_text(json.dumps(checkpoint,ensure_ascii=False,indent=2),encoding="utf-8")
        print(f"{case['id']} {full_status:<7} response={response_status:<6} route={metadata_status:<7} {time.monotonic()-started:.1f}s {case['area']}",flush=True)
        if response_failures: print("    response checks: " + ", ".join(response_failures),flush=True)
        if metadata_status != "PASS": print("    route: " + metadata_detail,flush=True)

    print("[3/3] Writing gate summary…",flush=True)
    results = [results_by_id.get(case["id"]) for case in cases]
    results = [x for x in results if x]
    mcp_pass = all(item["status"] == "PASS" for item in mcp_results)
    complete_case_set = args.limit is None and len(results) == len(CHAT_CASES)
    chat_pass = len(results) == len(CHAT_CASES) and all(item["status"] == "PASS" for item in results)
    overall = "PASS" if mcp_pass and complete_case_set and chat_pass else "FAIL" if any(item["status"] == "FAIL" for item in mcp_results + results) else "BLOCKED"
    checkpoint.update({"summary":{"mcp_passed":sum(x["status"]=="PASS" for x in mcp_results),"mcp_total":len(mcp_results),"chat_response_passed":sum(x["response_status"]=="PASS" for x in results),"chat_routes_passed":sum(x["metadata_status"]=="PASS" for x in results),"chat_total":len(results),"full_chat_suite":complete_case_set,"overall":overall},"manual_review":{"required":True,"rubric":["Is the interpretation supported by the returned records?","Are percentages, percentage points, counts and units correct?","Are real/synthetic scope and missing sources disclosed?","Does it avoid unsupported causality, absence claims, and inferred joins?","Did colloquial wording preserve the user's intent?","Were ambiguous requests clarified without fabricating a result?","Did follow-up turns correctly reuse conversation context?","Is the answer readable Persian/English in the requested language?"]},"limitations":["All live requests are serialized to avoid concurrent LLM load.","MCP checks are read-only; the suite never creates, updates or deletes Elasticsearch data.","Passing automated assertions is not a substitute for human review of analytical quality and conversational naturalness.","A limited or resumed partial case selection cannot be considered a full acceptance pass."]})
    report_path.write_text(json.dumps(checkpoint,ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"SUMMARY: MCP {checkpoint['summary']['mcp_passed']}/{len(mcp_results)}; chat response {checkpoint['summary']['chat_response_passed']}/{len(results)}; routing {checkpoint['summary']['chat_routes_passed']}/{len(results)}; OVERALL {overall}")
    print(f"Report: {report_path}")
    return 0 if overall == "PASS" else 1 if overall == "FAIL" else 2


if __name__ == "__main__":
    raise SystemExit(main())
