from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from unittest.mock import patch
from urllib.error import HTTPError


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run_comprehensive_acceptance.py"
SPEC = importlib.util.spec_from_file_location("comprehensive_acceptance", SCRIPT)
assert SPEC and SPEC.loader
suite = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(suite)


def test_suite_has_wide_unique_coverage_and_conversation_turns():
    ids = [case["id"] for case in suite.CHAT_CASES]
    assert len(ids) >= 25
    assert len(ids) == len(set(ids))
    areas = {case["area"] for case in suite.CHAT_CASES}
    assert {"colloquial Persian", "global ELK search", "analytical reasoning", "I/O and analytics"} <= areas
    turns = [case for case in suite.CHAT_CASES if case.get("conversation") == "gap-followup"]
    assert [case["turn"] for case in turns] == [1, 2, 3]


def test_mcp_suite_includes_core_discovery_analytics_search_and_error_contracts():
    assert [case["id"] for case in suite.MCP_CASES] == [f"M{i:02d}" for i in range(1, 7)]
    source = SCRIPT.read_text(encoding="utf-8")
    for required in (
        'session.list_tools()',
        '"university_graduates"',
        '"search_elasticsearch"',
        '"search_all_elasticsearch"',
        '"single_pooled_request"',
        '"elasticsearch_request_count"',
        '"skill_gaps"',
        '"skill_trends"',
        '__nexusops_acceptance_invalid__',
    ):
        assert required in source


def test_live_baseline_parser_handles_mcp_envelopes():
    assert suite._first_count({"result": {"aggregations": {"count": 11256}}}) == 11256
    assert suite._first_count({"structuredContent": {"count_documents": 1256}}) == 1256
    assert suite._first_count({"rows": [{"value": 10}]}) is None
    wrapped = {"result": json.dumps({"status":"success","count":11256})}
    decoded = suite._decode_nested_json(wrapped)
    assert decoded["result"]["count"] == 11256
    assert suite._first_count(decoded) == 11256
    class FakeMcpResult:
        structuredContent = {"result": json.dumps({"status":"success","count":11256})}
        content = []
    normalized = suite._json_text(FakeMcpResult())
    assert normalized["result"]["count"] == 11256
    assert suite._find_indexes({"data_source": {"indexes": ["courses_synthetic", "market_synthetic"]}}) == ["courses_synthetic", "market_synthetic"]
    assert suite._find_indexes({"searched_sources": [{"index":"courses_synthetic"},{"index":"market_synthetic"}]}) == ["courses_synthetic", "market_synthetic"]
    metadata = suite._find_global_search_metadata({"query_mode":"single_pooled_request","elasticsearch_request_count":1,"live_sources_in_one_request":13})
    assert metadata["query_mode"] == "single_pooled_request"
    assert metadata["elasticsearch_request_count"] == 1
    assert metadata["live_sources_in_one_request"] == 13


def test_global_search_requires_source_provenance_and_actual_term():
    case = {"checks": ["python", "source_or_index"]}
    assert suite._response_checks(case, "Python در منبع دانشگاه و بازار", 200, {})[0] == "PASS"
    assert suite._response_checks(case, "Python در چند رکورد", 200, {})[0] == "FAIL"


def test_causal_and_temporal_answers_must_state_evidence_limits():
    causal = {"checks": ["causality_caveat", "course_or_employment_evidence"]}
    assert suite._response_checks(causal, "داده‌ها رابطهٔ درس و اشتغال را توصیف می‌کنند اما علیت را ثابت نمی‌کنند.", 200, {})[0] == "PASS"
    assert suite._response_checks(causal, "این درس باعث اشتغال بهتر شده است.", 200, {})[0] == "FAIL"
    temporal = {"checks": ["temporal_limitation"]}
    assert suite._response_checks(temporal, "این داده‌ها مقطعی‌اند و تاریخ ندارند.", 200, {})[0] == "PASS"


def test_ambiguity_and_conversation_followups_are_checked():
    ambiguity = {"checks": ["course_id", "clarify_or_list_candidates"]}
    assert suite._response_checks(ambiguity, "شناسه C002 مبهم است؛ شناسهٔ کامل را مشخص کنید؟", 200, {})[0] == "PASS"
    followup = {"checks": ["context_reference", "no_absence_overclaim"]}
    assert suite._response_checks(followup, "دومی در رتبه‌بندی پوشش مستند دارد؛ نبود ثبت یعنی قطعاً آموزش داده نمی‌شود نیست.", 200, {})[0] == "PASS"
    assert suite._response_checks(followup, "دانشگاه اصلاً این را آموزش نمی‌دهد.", 200, {})[0] == "FAIL"
    assert suite._response_checks(followup, "این درخواست در محدوده تحلیل داده‌های NexusOps قرار نمی‌گیرد. لطفاً درباره مهارت‌ها سؤال کنید.", 200, {})[0] == "FAIL"


def test_tool_route_contract_requires_expected_tools_and_trace_metadata():
    case = {"expect_tools": ["analytics_query"]}
    metadata = {"tool_calls": [{"tool": "analytics_query"}], "trace_id": "nx-1", "timings_ms": {"total_workflow": 4}}
    assert suite._metadata_status(metadata, case)[0] == "PASS"
    metadata["tool_calls"] = [{"tool": "search_elasticsearch"}]
    assert suite._metadata_status(metadata, case)[0] == "FAIL"
    assert suite._metadata_status({}, case)[0] == "BLOCKED"


def test_n8n_api_preflight_reports_http_status_without_repeating_chat_calls():
    with patch.object(suite.legacy, "_n8n_api_get", side_effect=HTTPError("http://n8n/api/v1/executions", 403, "Forbidden", {}, None)):
        ready, detail = suite._n8n_api_preflight("http://n8n", "wf-1", "dummy-key")
    assert ready is False
    assert "HTTP 403" in detail
    assert "dummy-key" not in detail


def test_report_sanitizer_removes_secrets_and_raw_documents():
    safe = suite._safe_summary({"api_key":"secret", "hits":[{"_source":{"text":"private"}}], "count":2})
    assert "api_key" not in safe
    assert safe["hits"] == "[1 items omitted]"
    assert safe["count"] == 2


def test_search_report_summary_never_embeds_returned_documents():
    summary = suite._search_summary({
        "query":"Python",
        "data_source":{"classification":"synthetic","indexes":["market_synthetic"]},
        "total_returned":1,
        "results":[{"index":"market_synthetic","data":{"source":"private doc body"}}],
    })
    assert summary["indexes"] == ["market_synthetic"]
    assert summary["total_returned"] == 1
    assert "results" not in summary
    assert "private doc body" not in json.dumps(summary)


def test_global_search_summary_reads_nested_pooled_tool_payload():
    wrapped = {"result": {"query":"Python", "source_count":2, "searched_sources":[
        {"index":"courses_synthetic"}, {"index":"market_synthetic"}],
        "query_mode":"single_pooled_request", "elasticsearch_request_count":1,
        "total_returned":3, "results":[{"data":{"private":"document"}}]}}
    summary = suite._search_summary(wrapped)
    assert summary["query"] == "Python"
    assert summary["indexes"] == ["courses_synthetic", "market_synthetic"]
    assert summary["total_returned"] == 3
    assert summary["query_mode"] == "single_pooled_request"
    assert summary["elasticsearch_request_count"] == 1
    assert "results" not in summary


def test_english_ambiguity_can_preserve_non_english_course_titles():
    case = {"checks":["english_response"]}
    response = "Short course ID C002 is ambiguous. Specify a full ID.\n\n- SYN-IR-X-C002 — نام فارسی درس"
    assert suite._response_checks(case, response, 200, {})[0] == "PASS"
    assert suite._response_checks(case, "شناسه C002 مبهم است", 200, {})[0] == "FAIL"


def test_report_checkpoint_is_version_guarded(tmp_path):
    path = tmp_path / "checkpoint.json"
    assert suite._read_checkpoint(path)["suite_version"] == suite.SUITE_VERSION
    path.write_text('{"suite_version":"0.1"}', encoding="utf-8")
    try:
        suite._read_checkpoint(path)
    except ValueError as exc:
        assert "version differs" in str(exc)
    else:
        raise AssertionError("A checkpoint from another suite version must not be resumed.")


def test_chat_requests_are_explicitly_serialized_and_read_only():
    source = SCRIPT.read_text(encoding="utf-8")
    assert "All live requests are serialized" in source
    assert "never creates, updates or deletes Elasticsearch data" in source
