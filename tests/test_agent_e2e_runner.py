from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "run_agent_e2e.py"
SPEC = importlib.util.spec_from_file_location("run_agent_e2e", SCRIPT)
assert SPEC and SPEC.loader
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def test_suite_contains_exactly_a01_through_a18_in_order():
    assert [case["id"] for case in runner.CASES] == [f"A{i:02d}" for i in range(1, 19)]


def test_suite_uses_unique_session_per_chat_request(monkeypatch):
    captured = []

    class FakeResponse:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'{"output":"ok"}'

    def fake_urlopen(request, timeout):
        import json
        captured.append(json.loads(request.data.decode("utf-8")))
        return FakeResponse()

    monkeypatch.setattr(runner, "urlopen", fake_urlopen)
    case = runner.CASES[0]
    runner.post_chat("http://localhost/chat", case, 1)
    runner.post_chat("http://localhost/chat", case, 1)

    assert captured[0]["action"] == "sendMessage"
    assert captured[0]["chatInput"] == case["query"]
    assert captured[0]["sessionId"] != captured[1]["sessionId"]


def test_response_extraction_handles_chat_trigger_shapes():
    assert runner.extract_text('{"output":"hello"}') == "hello"
    assert runner.extract_text({"data": {"message": "hello"}}) == "hello"
    assert runner.extract_text([{"text": "one"}, {"text": "two"}]) == "one\ntwo"


def test_numeric_evaluator_normalizes_persian_digits_and_decimal_separator():
    case = {"kind": "scalar", "count": 30, "average": 6.93}
    verdict, _ = runner.evaluate(case, "تعداد: ۳۰ و میانگین: ۶٫۹۳", 200)
    assert verdict == "PASS"


def test_numeric_evaluators_use_independent_reference_and_separate_format():
    reference = runner.load_reference(
        ROOT / "docs" / "verification" / "agent-e2e-live-reference-v1.json"
    )
    count_case = {"kind": "count", "numeric_only": True}
    assert runner.evaluate(count_case, "۱۲۵۶", 200, reference)[0] == "PASS"
    assert runner.evaluate(count_case, "تعداد فارغ‌التحصیلان: ۱۲۵۶", 200, reference)[0] == "FAIL"
    assert runner.evaluate(
        {"kind": "scalar"},
        "تعداد: 1,256؛ میانگین مدت اشتغال: 6.37 ماه",
        200,
        reference,
    )[0] == "PASS"
    assert runner.evaluate(
        {"kind": "scalar"},
        "تعداد: 30؛ میانگین مدت اشتغال: 6.93 ماه",
        200,
        reference,
    )[0] == "FAIL"


def test_ambiguous_course_ids_require_all_independently_known_candidates():
    reference = runner.load_reference(
        ROOT / "docs" / "verification" / "agent-e2e-live-reference-v1.json"
    )
    candidates = reference["short_course_id_candidates"]["C002"]
    response = "شناسه کوتاه C002 مبهم است: " + "، ".join(candidates)
    assert runner.evaluate(
        {"kind": "course_ambiguous_fa", "course_id": "C002"},
        response,
        200,
        reference,
    )[0] == "PASS"
    assert runner.evaluate(
        {"kind": "course_ambiguous_fa", "course_id": "C002"},
        "C002 نام درس ساختمان داده است.",
        200,
        reference,
    )[0] == "FAIL"


def test_english_ambiguity_allows_original_language_course_titles():
    reference = runner.load_reference(
        ROOT / "docs" / "verification" / "agent-e2e-live-reference-v1.json"
    )
    candidates = reference["short_course_id_candidates"]["C002"]
    response = (
        "Short course ID C002 is ambiguous. Specify one full course ID.\n"
        + "\n".join(f"| {candidate} | نام درس |" for candidate in candidates)
    )
    assert runner.evaluate(
        {"kind": "course_ambiguous_en", "course_id": "C002"},
        response,
        200,
        reference,
    )[0] == "PASS"
    assert runner.evaluate(
        {"kind": "course_ambiguous_en", "course_id": "C002"},
        "شناسه کوتاه C002 مبهم است.",
        200,
        reference,
    )[0] == "FAIL"


def test_skill_and_course_rankings_match_independent_unique_aggregations():
    reference = runner.load_reference(
        ROOT / "docs" / "verification" / "agent-e2e-live-reference-v1.json"
    )
    rows = ["| رتبه | مهارت | بیشینه شکاف |", "|---|---|---:|"]
    rows.extend(
        f"| {index} | {item['skill']} | {item['maximum_market_gap']} |"
        for index, item in enumerate(reference["top_skill_gaps"], 1)
    )
    assert runner.evaluate(
        {"kind": "skill_gap"}, "\n".join(rows), 200, reference
    )[0] == "PASS"
    duplicate_rows = rows.copy()
    duplicate_rows[4] = "| 3 | algorithms | 4.41 |"
    assert runner.evaluate(
        {"kind": "skill_gap"}, "\n".join(duplicate_rows), 200, reference
    )[0] == "FAIL"
    top_course = reference["top_course_gaps"][0]
    assert runner.evaluate(
        {"kind": "course_gap"},
        f"بیشترین شکاف: {top_course['course_id']} ({top_course['maximum_market_gap']})",
        200,
        reference,
    )[0] == "PASS"


def test_nested_filter_zero_and_major_narrative_use_matching_reference_rows():
    reference = runner.load_reference(
        ROOT / "docs" / "verification" / "agent-e2e-live-reference-v1.json"
    )
    assert runner.evaluate(
        {"kind": "nested_filter"},
        "تعداد رکوردهای منطبق: ۰",
        200,
        reference,
    )[0] == "PASS"
    assert runner.evaluate(
        {"kind": "nested_filter"},
        "تعداد فارغ‌التحصیلان: ۱۲۵۶",
        200,
        reference,
    )[0] == "FAIL"
    assert runner.evaluate(
        {"kind": "major_comparison"},
        "برای مهندسی کامپیوتر، در 1000 رکورد داده وجود دارد. "
        "مقایسه وضعیت اشتغال و فارغ‌التحصیلان با سایر رشته‌ها.",
        200,
        reference,
    )[0] == "PASS"
    assert runner.evaluate(
        {"kind": "major_comparison"},
        "برای مهندسی کامپیوتر، در 1256 رکورد داده وجود دارد. "
        "مقایسه وضعیت اشتغال و فارغ‌التحصیلان با سایر رشته‌ها.",
        200,
        reference,
    )[0] == "FAIL"


def test_evaluator_rejects_non_success_http_and_empty_responses():
    case = {"kind": "count", "count": 30}
    assert runner.evaluate(case, "تعداد 30", 500)[0] == "FAIL"
    assert runner.evaluate(case, "", 200)[0] == "FAIL"


def test_partial_suite_can_never_be_reported_as_full_acceptance():
    # Full acceptance requires all 22 responses and their execution metadata.
    source = SCRIPT.read_text(encoding="utf-8")
    assert 'full_suite = args.start_at is None and len(execution_cases) == len(ALL_CASES)' in source
    assert '"overall": "PASS" if full_suite and overall_passed == len(results) else "FAIL"' in source


def test_skill_demand_evaluator_does_not_conflate_postings_with_market_metrics():
    case = {"kind": "skill_demand"}
    response = (
        "داده‌های synthetic نشان می‌دهند شمار آگهی‌های مصنوعی برای هر مهارت؛ "
        "میانگین تقاضا و فراوانی در خروجی ابزار ارائه نشده و این شمارها "
        "برآورد بازار کار ایران نیستند."
    )
    assert runner.evaluate(case, response, 200)[0] == "PASS"
    assert runner.evaluate(
        case,
        "| مهارت | میانگین امتیاز تقاضا | مجموع فراوانی |\\n|---|---:|---:|\\n| DevOps | 4.9 | 790 |",
        200,
    )[0] == "FAIL"


def test_top_market_skill_evaluator_requires_demand_and_frequency_evidence():
    case = {"kind": "top_skills"}
    response = "| مهارت | میانگین امتیاز تقاضا | مجموع فراوانی |\\n|---|---:|---:|\\n| SQL | 4.73 | 2480 |"
    assert runner.evaluate(case, response, 200)[0] == "PASS"
    assert runner.evaluate(case, "| مهارت | توضیح |\\n|---|---|\\n| SQL | پرتقاضا |", 200)[0] == "FAIL"


def test_grouped_multi_metric_evaluator_requires_count_average_and_dimension():
    case = {"kind": "multi_metric"}
    response = "| حوزه شغلی | تعداد رکورد | میانگین مدت اشتغال |\\n|---|---:|---:|\\n| AI | 5 | 9.4 |"
    assert runner.evaluate(case, response, 200)[0] == "PASS"


def test_english_course_lookup_evaluator_accepts_only_english_evidence():
    case = {"kind": "course_en", "course_id": "C002", "course_name": "Data Structures"}
    assert runner.evaluate(case, "C002 — Data Structures", 200)[0] == "PASS"
    assert runner.evaluate(case, "C002 — Data Structures; ساختمان داده", 200)[0] == "FAIL"


def test_workflow_id_is_never_guessed_from_repository_export(monkeypatch):
    monkeypatch.delenv("N8N_WORKFLOW_ID", raising=False)
    assert runner.resolve_workflow_id() is None
    assert runner.resolve_workflow_id("AXPFfETDMRCczlY5") == "AXPFfETDMRCczlY5"


def test_execution_metadata_lookup_paginates_and_matches_session(monkeypatch):
    request_started = runner.datetime.now(runner.timezone.utc)
    calls = []
    timing_data = {
        "pre_answer_pipeline": 20,
        "answer_generation_and_compose": 50,
        "total_workflow": 70,
    }
    execution_data = {
        "id": 77,
        "workflowId": "workflow-live",
        "data": {
            "workflowData": {
                "id": "workflow-live",
                "versionId": "revision-2",
            },
            "resultData": {
                "runData": {
                    "Prepare Input": [{
                        "data": {"main": [[{"json": {
                            "sessionId": "session-unique",
                            "traceId": "nx-test",
                        }}]]}
                    }],
                    "Build Tool Call": [{
                        "data": {"main": [[{"json": {
                            "selectedTool": "get_top_skill_gaps",
                            "requestArguments": {
                                "index": "skill_mapping_synthetic",
                                "data_classification": "synthetic",
                                "authorization": "never-retain",
                                "_source": {"private": "never-retain"},
                            },
                        }}]]}
                    }],
                    "Compose Final": [{
                        "data": {"main": [[{"json": {
                            "traceId": "nx-test",
                            "timingsMs": timing_data,
                            "toolTimings": [{"tool": "get_top_skill_gaps", "durationMs": 5}],
                        }}]]}
                    }],
                }
            }
        },
    }

    def fake_get(url, api_key, timeout):
        parsed = urlparse(url)
        if parsed.path.endswith("/executions"):
            query = parse_qs(parsed.query)
            calls.append(query)
            if query.get("cursor") == ["page-2"]:
                return {
                    "data": [{
                        "id": 77,
                        "workflowId": "workflow-live",
                        "startedAt": (request_started + runner.timedelta(seconds=1)).isoformat(),
                    }]
                }
            return {"data": [], "nextCursor": "page-2"}
        assert parsed.path.endswith("/executions/77")
        return execution_data

    monkeypatch.setattr(runner, "_n8n_api_get", fake_get)
    found = runner.fetch_execution_metadata(
        "http://localhost:5678",
        "workflow-live",
        "session-unique",
        request_started,
        "not-printed-test-key",
        5,
        wait_seconds=1,
    )
    assert [call.get("cursor") for call in calls] == [None, ["page-2"]]
    assert found["execution_id"] == "77"
    assert found["trace_id"] == "nx-test"
    assert found["session_id"] == "session-unique"
    assert found["workflow_id"] == "workflow-live"
    assert found["workflow_revision_id"] == "revision-2"
    assert found["tool_timings"] == [{"tool": "get_top_skill_gaps", "duration_ms": 5}]
    assert found["tool_calls"] == [{
        "tool": "get_top_skill_gaps",
        "arguments": {
            "index": "skill_mapping_synthetic",
            "data_classification": "synthetic",
        },
    }]


def test_execution_metadata_uses_n8n_api_workflow_version_field():
    timing_data = {
        "pre_answer_pipeline": 20,
        "answer_generation_and_compose": 50,
        "total_workflow": 70,
    }
    execution_data = {
        "id": 78,
        "workflowId": "workflow-live",
        "workflowVersionId": "revision-api",
        "data": {
            "resultData": {
                "runData": {
                    "Prepare Input": [{
                        "json": {
                            "sessionId": "session-api",
                            "traceId": "nx-api",
                        }
                    }],
                    "Compose Final": [{
                        "json": {
                            "traceId": "nx-api",
                            "timingsMs": timing_data,
                            "toolTimings": [{
                                "tool": "get_top_skill_gaps",
                                "durationMs": 5,
                            }],
                        }
                    }],
                }
            }
        },
    }

    found = runner.extract_execution_metadata(
        execution_data,
        expected_session_id="session-api",
    )

    assert found["workflow_id"] == "workflow-live"
    assert found["workflow_revision_id"] == "revision-api"
    assert found["execution_id"] == "78"


def test_execution_metadata_accepts_no_tool_out_of_scope_trace():
    timing_data = {
        "pre_answer_pipeline": 20,
        "answer_generation_and_compose": 10,
        "total_workflow": 30,
    }
    execution_data = {
        "id": 79,
        "workflowId": "workflow-live",
        "workflowVersionId": "revision-api",
        "data": {
            "resultData": {
                "runData": {
                    "Prepare Input": [{
                        "data": {"main": [[{"json": {
                            "sessionId": "session-out-of-scope",
                            "traceId": "nx-out-of-scope",
                        }}]]}
                    }],
                    "Out of Scope Reply": [{
                        "data": {"main": [[{"json": {
                            "traceId": "nx-out-of-scope",
                            "timingsMs": timing_data,
                        }}]]}
                    }],
                }
            }
        },
    }

    found = runner.extract_execution_metadata(
        execution_data,
        expected_session_id="session-out-of-scope",
    )

    assert found["execution_id"] == "79"
    assert found["trace_id"] == "nx-out-of-scope"
    assert found["timings_ms"] == timing_data
    assert found["tool_timings"] == []
    assert found["tool_calls"] == []


def test_execution_metadata_is_looked_up_even_when_response_assertion_fails(
    monkeypatch, tmp_path, capsys
):
    metadata = {
        "execution_id": "917",
        "workflow_id": "workflow-live",
        "workflow_revision_id": "revision-2",
        "trace_id": "nx-live-917",
        "timings_ms": {
            "pre_answer_pipeline": 1,
            "answer_generation_and_compose": 2,
            "total_workflow": 3,
        },
        "tool_timings": [{"tool": "search", "duration_ms": 1}],
        "tool_calls": [{"tool": "search", "arguments": {"index": "synthetic"}}],
    }
    lookup_calls = []
    monkeypatch.setenv("N8N_API_KEY", "never-print-this")
    monkeypatch.setattr(
        runner,
        "post_chat",
        lambda *args: (
            200,
            "not a numeric count",
            "session-a22",
            runner.datetime.now(runner.timezone.utc),
        ),
    )
    monkeypatch.setattr(
        runner,
        "fetch_execution_metadata",
        lambda *args, **kwargs: lookup_calls.append(args[2]) or metadata,
    )
    report_path = tmp_path / "a22.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_agent_e2e.py",
            "--start-at", "A22",
            "--workflow-id", "workflow-live",
            "--pause-seconds", "0",
            "--report", str(report_path),
        ],
    )
    assert runner.main() == 1
    output = capsys.readouterr().out
    assert "never-print-this" not in output
    assert lookup_calls == ["session-a22"]
    result = json.loads(report_path.read_text(encoding="utf-8"))["results"][0]
    assert result["response_status"] == "FAIL"
    assert result["metadata_status"] == "PASS"
    assert result["execution_id"] == "917"
    assert result["workflow_revision_id"] == "revision-2"


def test_out_of_scope_execution_accepts_an_expected_empty_tool_trace(
    monkeypatch, tmp_path
):
    metadata = {
        "execution_id": "1021",
        "workflow_id": "workflow-live",
        "workflow_revision_id": "revision-2",
        "trace_id": "nx-live-1021",
        "timings_ms": {
            "pre_answer_pipeline": 1,
            "answer_generation_and_compose": 2,
            "total_workflow": 3,
        },
        "tool_timings": [],
        "tool_calls": [],
    }
    monkeypatch.setenv("N8N_API_KEY", "never-print-this")
    monkeypatch.setattr(
        runner,
        "post_chat",
        lambda *args: (
            200,
            "این درخواست خارج از حوزه دانشگاه و بازار کار است.",
            "session-out-of-scope",
            runner.datetime.now(runner.timezone.utc),
        ),
    )
    monkeypatch.setattr(
        runner,
        "fetch_execution_metadata",
        lambda *args, **kwargs: metadata,
    )
    report_path = tmp_path / "out-of-scope.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "run_agent_e2e.py",
            "--start-at", "A04",
            "--workflow-id", "workflow-live",
            "--pause-seconds", "0",
            "--report", str(report_path),
        ],
    )

    assert runner.main() == 1
    result = json.loads(report_path.read_text(encoding="utf-8"))["results"][0]
    assert result["response_status"] == "PASS"
    assert result["metadata_status"] == "PASS"
    assert result["execution_id"] == "1021"
    assert result["tool_calls"] == []
