from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest


WORKFLOW_PATH = (
    Path(__file__).resolve().parents[1]
    / "workflows"
    / "nexusops-agentic-workflow.json"
)
NODE = shutil.which("node")


def _workflow():
    return json.loads(WORKFLOW_PATH.read_text(encoding="utf-8"))


def _run_node_code(
    node_name: str,
    input_items: list[dict],
    node_outputs: dict[str, list[dict]] | None = None,
    run_index: int = 0,
):
    if NODE is None:
        pytest.skip("Node.js is required to execute n8n Code node contract tests.")

    workflow = _workflow()
    node = next(item for item in workflow["nodes"] if item["name"] == node_name)
    outputs = dict(node_outputs or {})
    if node_name == "Compose Final":
        outputs.setdefault("Prepare Input", [{"json": {"traceId": None}}])
    payload = {
        "code": node["parameters"]["jsCode"],
        "inputItems": input_items,
        "nodeOutputs": outputs,
        "runIndex": run_index,
    }
    runner = r"""
const fs = require("node:fs");
const payload = JSON.parse(fs.readFileSync(0, "utf8"));
const inputItems = payload.inputItems || [];
const $input = {
  first: () => inputItems[0],
  all: () => inputItems
};
const $ = (name) => {
  const items = payload.nodeOutputs[name] || [];
  return {
    first: () => items[0],
    last: () => items[items.length - 1],
    all: () => items
  };
};
const result = new Function("$input", "$", "$runIndex", payload.code)(
  $input,
  $,
  payload.runIndex ?? 0
);
process.stdout.write(JSON.stringify(result));
"""
    completed = subprocess.run(
        [NODE, "-e", runner],
        input=json.dumps(payload, ensure_ascii=False),
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(completed.stdout)


def _prepare(question: str) -> dict:
    result = _run_node_code(
        "Prepare Input",
        [{"json": {"chatInput": question}}],
    )
    return result[0]["json"]


def _compose(formatted: list[dict], prepared: dict) -> str:
    result = _run_node_code(
        "Compose Final",
        formatted,
        {
            "Format Result": formatted,
            "Prepare Input": [{"json": prepared}],
            "Answer Writer": [],
        },
    )
    return result[0]["json"]["output"]


@pytest.mark.parametrize(
    ("classification", "source_shape", "expected_source"),
    [
        ("synthetic", "direct", True),
        ("synthetic", "snapshot", True),
        ("real", "direct", False),
        (None, "direct", False),
    ],
)
def test_final_response_labels_only_explicitly_synthetic_sources(
    classification, source_shape, expected_source
):
    formatted = {
        "json": {
            "selectedTool": "analytics_query",
            "executionSuccess": True,
            "recognized": True,
            "countValue": 1256,
            "operation": "count",
            "queryJson": json.dumps({
                "dataset_id": "university_graduates",
                "operation": "count",
                "data_classification": classification,
            }),
            "factsJson": json.dumps({
                "dataset_id": "university_graduates",
                "count": 1256,
                "rows": [],
            }),
            "rows": [],
            "columns": [],
            "tableMarkdown": "",
            "totalRecords": 1256,
            "shownRecords": 0,
            "planIndex": 0,
            "toolRoundTripMs": 12,
        }
    }
    source = {"index": "university_graduates_synthetic"}
    if classification is not None:
        source["classification"] = classification
    result_data = (
        {"snapshot": {"data_source": source}}
        if source_shape == "snapshot"
        else {"data_source": source}
    )
    result = _run_node_code(
        "Compose Final",
        [formatted],
        {
            "Format Result": [formatted],
            "Prepare Input": [{
                "json": {
                    "language": "fa",
                    "includeAnalysis": False,
                    "numericOnly": False,
                    "traceId": "nx-test",
                }
            }],
            "Answer Writer": [],
            "MCP Parse Result": [{
                "json": {
                    "data": {"result": result_data}
                }
            }],
        },
    )[0]["json"]["output"]

    has_source_label = "synthetic" in result and "university_graduates_synthetic" in result
    assert has_source_label is expected_source


def test_course_identifier_lookup_bypasses_an_unsupported_llm_plan():
    question = "نام درس با شناسه C002 چیست؟"
    prepared = _prepare(question)
    unsupported_plan = {
        "tool": "unsupported",
        "arguments": {},
        "unsupported_reason": "The local planner could not resolve this request.",
    }
    validated = _run_node_code(
        "Validate Plan",
        [{"json": {"text": json.dumps(unsupported_plan)}}],
        {"Prepare Input": [{"json": prepared}]},
    )[0]["json"]

    assert validated["valid"] is True
    assert validated["plan"]["tool"] == "search_elasticsearch"
    assert validated["plan"]["arguments"]["query"] == "C002"
    assert validated["plan"]["arguments"]["data_classification"] == "synthetic"


def test_concurrent_english_graduate_count_bypasses_malformed_planner_output():
    question = (
        "Only the number: How many total graduates are in the synthetic "
        "university dataset?"
    )
    validated = _run_node_code(
        "Validate Plan",
        [{"json": {"text": "invalid concurrent planner output"}}],
        {"Prepare Input": [{"json": _prepare(question)}]},
    )[0]["json"]

    assert validated["valid"] is True
    assert validated["plan"]["tool"] == "analytics_query"
    assert validated["plan"]["arguments"]["dataset_id"] == "university_graduates"
    assert validated["plan"]["arguments"]["operation"] == "count"
    assert validated["plan"]["arguments"]["data_classification"] == "synthetic"


def test_concurrent_short_course_ambiguity_bypasses_planner_and_is_synthetic():
    question = (
        "در داده‌های synthetic دانشگاهی، شناسه کوتاه C002 به چند درس اشاره "
        "دارد؟ اگر مبهم است همه شناسه‌های کامل را بگو."
    )
    validated = _run_node_code(
        "Validate Plan",
        [{"json": {"text": "invalid concurrent planner output"}}],
        {"Prepare Input": [{"json": _prepare(question)}]},
    )[0]["json"]

    assert validated["valid"] is True
    assert validated["plan"]["tool"] == "search_elasticsearch"
    assert validated["plan"]["arguments"] == {
        "query": "C002",
        "data_classification": "synthetic",
    }


def test_top_skill_gap_fallback_requires_synthetic_classification():
    question = "پنج مهارت با بیشترین شکاف مهارتی بازار را رتبه‌بندی کن."
    unsupported_plan = {
        "tool": "unsupported",
        "arguments": {},
        "unsupported_reason": "The local planner could not resolve this request.",
    }
    validated = _run_node_code(
        "Validate Plan",
        [{"json": {"text": json.dumps(unsupported_plan)}}],
        {"Prepare Input": [{"json": _prepare(question)}]},
    )[0]["json"]

    assert validated["valid"] is True
    assert validated["plan"]["tool"] == "get_top_skill_gaps"
    assert validated["plan"]["arguments"]["data_classification"] == "synthetic"


def test_course_gap_plan_sorts_by_aggregated_gap_before_limiting_buckets():
    question = "بیشترین شکاف مهارتی در کدام درس‌ها مشاهده می‌شود؟"
    validated = _run_node_code(
        "Validate Plan",
        [{"json": {"text": "unsupported"}}],
        {"Prepare Input": [{"json": _prepare(question)}]},
    )[0]["json"]

    assert validated["valid"] is True
    arguments = validated["plan"]["arguments"]
    assert validated["plan"]["tool"] == "analytics_query"
    assert arguments["dataset_id"] == "skill_mapping"
    assert arguments["group_by"] == ["course_id", "course_name"]
    assert arguments["metrics"][0] == {
        "function": "max",
        "field": "market_gap",
        "alias": "max_market_gap",
    }
    assert arguments["sort"][0] == {
        "field": "max_market_gap",
        "order": "desc",
    }


def test_nested_graduate_filter_is_preserved_in_deterministic_count_plan():
    question = (
        "تعداد فارغ‌التحصیلانی را محاسبه کن که حوزه شغلی آن‌ها AI یا Data است "
        "و ارتباط شغل با رشته حداقل 4.5 است."
    )
    validated = _run_node_code(
        "Validate Plan",
        [{"json": {"text": "unsupported"}}],
        {"Prepare Input": [{"json": _prepare(question)}]},
    )[0]["json"]

    assert validated["valid"] is True
    arguments = validated["plan"]["arguments"]
    assert validated["plan"]["tool"] == "analytics_query"
    assert arguments["operation"] == "count"
    assert arguments["filters"]["conditions"] == [
        {"field": "career_relevance", "operator": "gte", "value": 4.5}
    ]
    assert arguments["filters"]["groups"] == [{
        "logic": "or",
        "conditions": [
            {"field": "job_field", "operator": "eq", "value": "AI"},
            {"field": "job_field", "operator": "eq", "value": "Data"},
        ],
        "groups": [],
    }]


def test_analytics_fallback_uses_top_level_mcp_classification_argument():
    question = "تعداد فارغ‌التحصیلان دانشگاه چقدر است؟"
    unsupported_plan = {
        "tool": "unsupported",
        "arguments": {},
        "unsupported_reason": "The local planner could not resolve this request.",
    }
    validated = _run_node_code(
        "Validate Plan",
        [{"json": {"text": json.dumps(unsupported_plan)}}],
        {"Prepare Input": [{"json": _prepare(question)}]},
    )[0]["json"]

    assert validated["valid"] is True
    assert validated["plan"]["tool"] == "analytics_query"
    assert validated["plan"]["arguments"]["data_classification"] == "synthetic"


def test_analytics_plan_rejects_classification_only_nested_in_options():
    raw_plan = {
        "tool": "analytics_query",
        "arguments": {
            "dataset_id": "university_graduates",
            "operation": "count",
            "options": {"data_classification": "synthetic"},
        },
        "unsupported_reason": None,
    }
    validated = _run_node_code(
        "Validate Plan",
        [{"json": {"text": json.dumps(raw_plan)}}],
        {"Prepare Input": [{"json": _prepare("Count university graduates.")}]},
    )[0]["json"]

    assert validated["valid"] is False
    assert any("data_classification must be synthetic or real" in error for error in validated["errors"])


def test_synthetic_only_request_cannot_route_to_unscoped_skill_evidence():
    validated = _run_node_code(
        "Validate Plan",
        [{"json": {"text": "unsupported"}}],
        {"Prepare Input": [{"json": _prepare(
            "synthetic-only: show FPGA skill indicators"
        )}]},
    )[0]["json"]

    assert validated["valid"] is False
    assert "skill_evidence cannot serve synthetic-only requests." in validated["errors"]


def test_search_plan_requires_explicit_classification_and_preserves_real_scope():
    question = "Search course records."
    raw_plan = {
        "tool": "search_elasticsearch",
        "arguments": {"query": "course"},
        "unsupported_reason": None,
    }
    missing = _run_node_code(
        "Validate Plan",
        [{"json": {"text": json.dumps(raw_plan)}}],
        {"Prepare Input": [{"json": _prepare(question)}]},
    )[0]["json"]
    assert missing["valid"] is False

    raw_plan["arguments"]["data_classification"] = "real"
    real = _run_node_code(
        "Validate Plan",
        [{"json": {"text": json.dumps(raw_plan)}}],
        {"Prepare Input": [{"json": _prepare(question)}]},
    )[0]["json"]
    assert real["valid"] is True
    assert real["plan"]["arguments"]["data_classification"] == "real"


def test_combined_count_and_skill_gap_ranking_reaches_a_localized_final_table():
    question = (
        "تعداد کل فارغ‌التحصیلان دانشگاه را گزارش کن و به‌صورت مستقل "
        "پنج مهارت با بیشترین شکاف مهارتی بازار را نیز رتبه‌بندی کن."
    )
    prepared = _prepare(question)
    count_arguments = {
        "dataset_id": "university_graduates",
        "operation": "count",
        "data_classification": "synthetic",
    }
    gaps = {
        "analysis": "top_skill_gaps",
        "ranking_unit": "skill",
        "description": "Each result is a skill ranked by university-market gap.",
        "limit": 5,
        "results": [
            {
                "ranked_skill": "Kubernetes",
                "associated_course_id": "C013",
                "associated_course_name": "رایانش ابری",
                "course_coverage": 1,
                "market_demand": 4.654321,
                "market_gap": 3.65,
            },
            {
                "ranked_skill": "DevOps",
                "associated_course_id": "C013",
                "associated_course_name": "رایانش ابری",
                "course_coverage": 1.5,
                "market_demand": 4.9,
                "market_gap": 3.4,
            },
            {
                "ranked_skill": "Docker",
                "associated_course_id": "C013",
                "associated_course_name": "رایانش ابری",
                "course_coverage": 1.5,
                "market_demand": 4.55,
                "market_gap": 3.05,
            },
            {
                "ranked_skill": "Data Engineering",
                "associated_course_id": "C004",
                "associated_course_name": "پایگاه داده",
                "course_coverage": 2,
                "market_demand": 4.8,
                "market_gap": 2.8,
            },
            {
                "ranked_skill": "Cloud Computing",
                "associated_course_id": "C013",
                "associated_course_name": "رایانش ابری",
                "course_coverage": 2.5,
                "market_demand": 4.8,
                "market_gap": 2.3,
            },
        ],
    }
    build_items = [
        {
            "json": {
                "rpcId": 1,
                "selectedTool": "analytics_query",
                "rpcBody": {"params": {"arguments": count_arguments}},
                "question": question,
                "responseMode": "ranking",
                "planIndex": 0,
                "planCount": 2,
                "planId": "plan_1",
            }
        },
        {
            "json": {
                "rpcId": 2,
                "selectedTool": "get_top_skill_gaps",
                "rpcBody": {"params": {"arguments": {
                    "limit": 5,
                    "data_classification": "synthetic",
                }}},
                "question": question,
                "responseMode": "ranking",
                "planIndex": 1,
                "planCount": 2,
                "planId": "plan_2",
            }
        },
    ]
    responses = [
        {
            "json": {
                "ok": True,
                "data": {
                    "status": "success",
                    "dataset_id": "university_graduates",
                    "operation": "count",
                    "result": {"count": 30},
                    "metadata": {"total_records": 30},
                },
                "selectedTool": "analytics_query",
                "requestArguments": count_arguments,
                "rpcId": 1,
                "planIndex": 0,
                "planCount": 2,
                "planId": "plan_1",
                "question": question,
                "responseMode": "ranking",
            }
        },
        {
            "json": {
                "ok": True,
                "data": {"result": gaps},
                "selectedTool": "get_top_skill_gaps",
                "requestArguments": {
                    "limit": 5,
                    "data_classification": "synthetic",
                },
                "rpcId": 2,
                "planIndex": 1,
                "planCount": 2,
                "planId": "plan_2",
                "question": question,
                "responseMode": "ranking",
            }
        },
    ]

    formatted = _run_node_code(
        "Format Result",
        responses,
        {"Build Tool Call": build_items},
    )
    assert all(item["json"]["recognized"] is True for item in formatted)
    assert all(item["json"]["executionSuccess"] is True for item in formatted)
    assert formatted[1]["json"]["rows"][0]["market_demand"] == 4.654321

    output = _compose(formatted, prepared)
    assert "30" in output
    assert "Kubernetes" in output
    assert "Data Engineering" in output
    assert "Cloud Computing" in output
    assert "4.65" in output
    assert "| رتبه | مهارت |" in output
    assert "ساختار پاسخ شناسایی نشد" not in output
    assert "پاسخ خام ابزار" not in output


def test_course_lookup_result_keeps_the_exact_course_id_and_name():
    course_id = "SYN-IR-SUT-BSC-CE-C001"
    question = f"نام درس با شناسه {course_id} چیست؟"
    prepared = _prepare(question)
    build = {
        "json": {
            "rpcId": 1,
            "selectedTool": "search_elasticsearch",
            "rpcBody": {"params": {"arguments": {
                "query": course_id,
                "data_classification": "synthetic",
            }}},
            "question": question,
            "responseMode": "combined",
            "planIndex": 0,
            "planCount": 1,
            "planId": "plan_1",
        }
    }
    response = {
        "json": {
            "ok": True,
            "data": {
                "query": course_id,
                "total_returned": 1,
                "results": [
                    {
                        "index": "university_courses",
                        "id": course_id,
                        "score": 1.0,
                        "data": {
                            "course_id": course_id,
                            "course_name": "ساختمان داده",
                            "course_category": "Core",
                            "credits": 3,
                            "skills": ["Data Structures", "Algorithms"],
                        },
                    }
                ],
            },
            "selectedTool": "search_elasticsearch",
            "requestArguments": {
                "query": course_id,
                "data_classification": "synthetic",
            },
            "rpcId": 1,
            "planIndex": 0,
            "planCount": 1,
            "planId": "plan_1",
            "question": question,
            "responseMode": "combined",
        }
    }
    formatted = _run_node_code(
        "Format Result",
        [response],
        {"Build Tool Call": [build]},
    )
    assert formatted[0]["json"]["recognized"] is True
    output = _compose(formatted, prepared)
    assert course_id in output
    assert "ساختمان داده" in output
    assert "شواهد درس" in output


def test_numeric_only_count_returns_only_the_scalar():
    prepared = _prepare("فقط عدد: تعداد کل فارغ‌التحصیلان دانشگاه چند نفر است؟")
    assert prepared["numericOnly"] is True
    count_arguments = {
        "dataset_id": "university_graduates",
        "operation": "count",
    }
    build = {
        "json": {
            "rpcId": 1,
            "selectedTool": "analytics_query",
            "rpcBody": {"params": {"arguments": count_arguments}},
            "question": prepared["question"],
            "responseMode": "calculation",
            "planIndex": 0,
            "planCount": 1,
            "planId": "plan_1",
        }
    }
    response = {
        "json": {
            "ok": True,
            "data": {
                "status": "success",
                "dataset_id": "university_graduates",
                "operation": "count",
                "result": {"count": 30},
            },
            "selectedTool": "analytics_query",
            "requestArguments": count_arguments,
            "rpcId": 1,
            "planIndex": 0,
            "planCount": 1,
            "question": prepared["question"],
            "responseMode": "calculation",
        }
    }
    formatted = _run_node_code(
        "Format Result",
        [response],
        {"Build Tool Call": [build]},
    )
    assert _compose(formatted, prepared) == "30"


def test_english_course_lookup_preserves_request_language():
    course_id = "SYN-IR-SUT-BSC-CE-C001"
    question = f"What is the name of course {course_id}?"
    prepared = _prepare(question)
    assert prepared["language"] == "en"
    build = {
        "json": {
            "rpcId": 1,
            "selectedTool": "search_elasticsearch",
            "rpcBody": {"params": {"arguments": {
                "query": course_id,
                "data_classification": "synthetic",
            }}},
            "question": question,
            "responseMode": "combined",
            "planIndex": 0,
            "planCount": 1,
            "planId": "plan_1",
        }
    }
    response = {
        "json": {
            "ok": True,
            "data": {
                "query": course_id,
                "total_returned": 1,
                "results": [
                    {
                        "index": "university_courses",
                        "id": course_id,
                        "score": 1.0,
                        "data": {
                            "course_id": course_id,
                            "course_name": "Data Structures",
                            "course_category": "Core",
                            "credits": 3,
                            "skills": ["Data Structures", "Algorithms"],
                        },
                    }
                ],
            },
            "selectedTool": "search_elasticsearch",
            "requestArguments": {
                "query": course_id,
                "data_classification": "synthetic",
            },
            "rpcId": 1,
            "planIndex": 0,
            "planCount": 1,
            "planId": "plan_1",
            "question": question,
            "responseMode": "combined",
        }
    }
    formatted = _run_node_code(
        "Format Result",
        [response],
        {"Build Tool Call": [build]},
    )
    output = _compose(formatted, prepared)
    assert "Results:" in output
    assert "Course name" in output
    assert "Data Structures" in output
    assert "نتایج درخواست شما" not in output
    assert "نام درس" not in output



def test_persian_request_keeps_persian_language_with_english_technical_terms():
    prepared = _prepare("لطفاً وضعیت Elasticsearch و MCP را برای دانشگاه بررسی کن.")
    assert prepared["language"] == "fa"


def test_english_request_is_detected_as_english():
    prepared = _prepare("Please analyze the university graduates dataset and report the average.")
    assert prepared["language"] == "en"


def test_mcp_parse_result_rejects_an_unmatched_json_rpc_id():
    request = {
        "rpcId": 1, "chatSessionId": "chat-a", "mcpSessionId": "mcp-a",
        "planIndex": 0, "planCount": 1, "planId": "plan-1",
        "selectedTool": "analytics_query",
        "rpcBody": {"params": {"arguments": {"dataset_id": "university_graduates", "operation": "count"}}},
    }
    response = {"json": {"statusCode": 200, "body": {
        "jsonrpc": "2.0", "id": 99,
        "result": {"structuredContent": {"count": 30}},
    }}}
    with pytest.raises(subprocess.CalledProcessError):
        _run_node_code("MCP Parse Result", [response], {"Build Tool Call": [{"json": request}]})


def test_prepare_llm_context_rejects_a_missing_plan_response():
    prepared = _prepare("تعداد فارغ‌التحصیلان و میانگین مدت اشتغال را گزارش کن.")
    item = {"json": {
        "question": prepared["question"], "responseMode": "combined",
        "planIndex": 0, "planCount": 2, "planId": "plan-1", "rpcId": 1,
        "chatSessionId": None, "mcpSessionId": None,
        "executionSuccess": True, "recognized": True, "factsJson": "{}",
    }}
    with pytest.raises(subprocess.CalledProcessError):
        _run_node_code("Prepare LLM Context", [item], {
            "Prepare Input": [{"json": prepared}],
            "MCP Parse Init": [{"json": {"ok": True, "sessionId": None}}],
        })


def test_prepare_llm_context_rejects_duplicate_plan_indexes():
    prepared = _prepare("تعداد فارغ‌التحصیلان و میانگین مدت اشتغال را گزارش کن.")
    base = {
        "question": prepared["question"], "responseMode": "combined",
        "planCount": 2, "chatSessionId": None, "mcpSessionId": None,
        "executionSuccess": True, "recognized": True, "factsJson": "{}",
    }
    items = [
        {"json": {**base, "planIndex": 0, "planId": "plan-1", "rpcId": 1}},
        {"json": {**base, "planIndex": 0, "planId": "plan-2", "rpcId": 2}},
    ]
    with pytest.raises(subprocess.CalledProcessError):
        _run_node_code("Prepare LLM Context", items, {
            "Prepare Input": [{"json": prepared}],
            "MCP Parse Init": [{"json": {"ok": True, "sessionId": None}}],
        })


def test_course_identifier_lookup_uses_only_the_canonical_course_record():
    course_id = "SYN-IR-SUT-BSC-CE-C001"
    question = f"نام درس با شناسه {course_id} چیست؟"
    prepared = _prepare(question)
    build = {"json": {
        "rpcId": 1, "selectedTool": "search_elasticsearch",
        "rpcBody": {"params": {"arguments": {"query": course_id}}},
        "question": question, "responseMode": "combined",
        "planIndex": 0, "planCount": 1, "planId": "plan-1",
    }}
    response = {"json": {
        "ok": True, "data": {
            "query": course_id, "total_returned": 3, "results": [
                {"index": "course_graduate_records", "id": f"{course_id}-G0001",
                 "data": {"course_id": course_id, "course_name": "ساختمان دادهها و الگوریتمها", "course_relevance": 4.5}},
                {"index": "university_courses", "id": f"{course_id}-duplicate",
                 "data": {"course_id": course_id, "course_name": "ساختمان دادهها و الگوریتمها", "course_category": "Core", "credits": 3}},
                {"index": "university_courses", "id": course_id,
                 "data": {"course_id": course_id, "course_name": "ساختمان دادهها و الگوریتمها", "course_category": "Core", "credits": 3}},
            ],
        },
        "selectedTool": "search_elasticsearch", "requestArguments": {"query": course_id},
        "rpcId": 1, "planIndex": 0, "planCount": 1, "planId": "plan-1",
        "question": question, "responseMode": "combined",
    }}
    formatted = _run_node_code("Format Result", [response], {"Build Tool Call": [build]})
    assert formatted[0]["json"]["recognized"] is True
    rows = formatted[0]["json"]["rows"]
    assert len(rows) == 1
    assert rows[0]["index"] == "university_courses"
    assert rows[0]["data"]["course_name"] == "ساختمان دادهها و الگوریتمها"
    assert formatted[0]["json"]["totalRecords"] == 1


def test_short_course_lookup_reports_ambiguity_instead_of_selecting_a_candidate():
    question = "نام درس با شناسه C002 چیست؟"
    prepared = _prepare(question)
    candidates = [
        {
            "course_id": "SYN-IR-FUM-MSC-SW-C002",
            "course_name": "الگوریتم‌های پیشرفته",
        },
        {
            "course_id": "SYN-IR-SUT-BSC-CE-C002",
            "course_name": "طراحی الگوریتم",
        },
    ]
    response = {"json": {
        "ok": True,
        "data": {
            "query": "C002",
            "entity_resolution": {
                "status": "ambiguous",
                "requested_course_id": "C002",
                "resolved_course_id": None,
                "candidates": candidates,
            },
            "total_returned": len(candidates),
            "results": [
                {"index": "university_courses", "id": item["course_id"], "data": item}
                for item in candidates
            ],
        },
        "selectedTool": "search_elasticsearch",
        "requestArguments": {"query": "C002", "data_classification": "synthetic"},
        "rpcId": 1,
        "planIndex": 0,
        "planCount": 1,
        "planId": "plan-1",
        "question": question,
        "responseMode": "combined",
    }}
    formatted = _run_node_code(
        "Format Result",
        [response],
        {"Build Tool Call": [{"json": {
            "rpcId": 1,
            "planIndex": 0,
            "planCount": 1,
            "planId": "plan-1",
            "question": question,
            "responseMode": "combined",
            "selectedTool": "search_elasticsearch",
            "rpcBody": {"params": {"arguments": {
                "query": "C002",
                "data_classification": "synthetic",
            }}},
        }}]},
    )

    facts = json.loads(formatted[0]["json"]["factsJson"])
    assert facts["entity_resolution_status"] == "ambiguous"
    output = _compose(formatted, prepared)
    assert "مبهم است" in output
    assert "هیچ دوره‌ای انتخاب نشده است" in output
    assert all(item["course_id"] in output for item in candidates)


def test_course_effectiveness_formatter_discloses_c013_ambiguity_in_persian():
    question = "اثربخشی درس C013 را بر اساس داده‌های موجود تحلیل کن."
    candidates = [
        {"course_id": "SYN-IR-FUM-MSC-SW-C013", "course_name": "رایانش ابری"},
        {"course_id": "SYN-IR-SUT-MSC-SW-C013", "course_name": "رایانش ابری"},
        {"course_id": "SYN-IR-SUT-PHD-SW-C013", "course_name": "رایانش ابری"},
    ]
    response = {"json": {
        "ok": True,
        "data": {
            "analysis_type": "course_effectiveness",
            "status": "insufficient_data",
            "entity_resolution": {
                "status": "ambiguous",
                "requested_course_id": "C013",
                "resolved_course_id": None,
                "candidates": candidates,
            },
            "data_source": {
                "classification": "synthetic",
                "indexes": ["university_courses_synthetic"],
            },
        },
        "selectedTool": "analyze_university_market",
        "requestArguments": {
            "analysis_type": "course_effectiveness",
            "course_id": "C013",
            "data_classification": "synthetic",
        },
        "rpcId": 1,
        "planIndex": 0,
        "planCount": 1,
        "planId": "plan-1",
        "question": question,
        "responseMode": "analysis",
    }}
    formatted = _run_node_code(
        "Format Result",
        [response],
        {"Build Tool Call": [{"json": {
            "rpcId": 1,
            "planIndex": 0,
            "planCount": 1,
            "planId": "plan-1",
            "question": question,
            "responseMode": "analysis",
            "selectedTool": "analyze_university_market",
            "rpcBody": {"params": {"arguments": {
                "analysis_type": "course_effectiveness",
                "course_id": "C013",
                "data_classification": "synthetic",
            }}},
        }}]},
    )

    facts = json.loads(formatted[0]["json"]["factsJson"])
    assert facts["entity_resolution_status"] == "ambiguous"
    output = _compose(formatted, _prepare(question))
    assert "مبهم است" in output
    assert "هیچ دوره‌ای انتخاب نشده است" in output
    assert all(candidate["course_id"] in output for candidate in candidates)


def test_numeric_only_count_does_not_append_synthetic_provenance():
    prepared = _prepare(
        "فقط عدد: تعداد کل فارغ‌التحصیلان دانشگاه چند نفر است؟"
    )
    formatted = {"json": {
        "selectedTool": "analytics_query",
        "executionSuccess": True,
        "recognized": True,
        "countValue": 1256,
        "operation": "count",
        "queryJson": json.dumps({
            "dataset_id": "university_graduates",
            "operation": "count",
            "data_classification": "synthetic",
        }),
        "planIndex": 0,
        "planCount": 1,
        "planId": "plan-1",
    }}
    output = _run_node_code(
        "Compose Final",
        [formatted],
        {
            "Format Result": [formatted],
            "Prepare Input": [{"json": prepared}],
            "Answer Writer": [],
            "MCP Parse Result": [{"json": {"data": {"result": {
                "data_source": {
                    "classification": "synthetic",
                    "index": "university_graduates_synthetic",
                }
            }}}}],
        },
    )[0]["json"]["output"]

    assert output == "1256"


def test_skill_demand_composer_reports_posting_count_and_missing_market_metrics():
    prepared = _prepare("تحلیل تقاضای مهارت‌های بازار کار را ارائه کن.")
    prepared["includeAnalysis"] = True
    formatted = {"json": {
        "selectedTool": "analyze_university_market",
        "executionSuccess": True,
        "analysisType": "skill_demand",
        "factsJson": json.dumps({
            "analysis_type": "skill_demand",
            "rows": [{
                "skill": "algorithms",
                "synthetic_posting_count": 300,
            }],
            "interpretation": "English fallback text must not be used.",
        }),
        "rows": [{"skill": "algorithms", "synthetic_posting_count": 300}],
        "tableMarkdown": "| مهارت | شمار آگهی |",
        "queryJson": json.dumps({"analysis_type": "skill_demand"}),
        "planIndex": 0,
        "planCount": 1,
        "planId": "plan-1",
    }}

    output = _compose([formatted], prepared)

    assert "امتیاز تقاضا و فراوانی بازار" in output
    assert "ارائه نشده‌اند" in output
    assert "برآورد بازار کار ایران نیستند" in output
    assert "English fallback text" not in output


def test_major_comparison_narrative_uses_the_matching_persian_row():
    prepared = _prepare(
        "وضعیت اشتغال مهندسی کامپیوتر را با سایر رشته‌های موجود مقایسه کن."
    )
    prepared["includeAnalysis"] = True
    rows = [
        {
            "major": "Synthetic Computer Engineering",
            "graduate_count": 256,
            "average_employment_months": None,
            "average_career_relevance": None,
        },
        {
            "major": "مهندسی کامپیوتر",
            "graduate_count": 1000,
            "average_employment_months": 6.37,
            "average_career_relevance": 0.86,
        },
    ]
    formatted = {"json": {
        "selectedTool": "analyze_university_market",
        "executionSuccess": True,
        "factsJson": json.dumps({
            "analysis_type": "major_comparison",
            "rows": rows,
        }, ensure_ascii=False),
        "rows": rows,
        "tableMarkdown": "",
        "queryJson": json.dumps({"analysis_type": "major_comparison"}),
        "planIndex": 0,
        "planCount": 1,
        "planId": "plan-1",
    }}

    output = _compose([formatted], prepared)

    assert "برای مهندسی کامپیوتر" in output
    assert "در 1000 رکورد" in output
    assert "در 256 رکورد" not in output


def test_mcp_parse_result_preserves_request_identity_for_http_transport_errors():
    request = {
        "rpcId": 7, "chatSessionId": "chat-a", "mcpSessionId": "mcp-a",
        "planIndex": 0, "planCount": 1, "planId": "plan-1",
        "selectedTool": "analytics_query",
        "rpcBody": {"params": {"arguments": {"dataset_id": "university_graduates", "operation": "count"}}},
    }
    response = {"json": {"statusCode": 503, "body": "MCP unavailable"}}
    parsed = _run_node_code(
        "MCP Parse Result", [response], {"Build Tool Call": [{"json": request}]}
    )[0]["json"]
    assert parsed["ok"] is False
    assert parsed["rpcId"] == 7
    assert parsed["planId"] == "plan-1"
    assert "MCP HTTP 503" in parsed["error"]


def test_jobvision_fpga_systemverilog_reaches_mcp_and_preserves_zero():
    from server import _skill_evidence

    question = "تقاضای SystemVerilog در آگهی‌های FPGA ایران چقدر است؟"
    prepared = _prepare(question)
    validated = _run_node_code(
        "Validate Plan", [{"json": {"text": "unsupported"}}],
        {"Prepare Input": [{"json": prepared}]},
    )[0]["json"]
    assert validated["valid"] is True
    assert validated["plan"]["tool"] == "skill_evidence"
    evidence = _skill_evidence(**validated["plan"]["arguments"])
    formatted = [{"json": {"selectedTool": "skill_evidence"}}]
    final = _run_node_code(
        "Compose Final", formatted,
        {"Format Result": formatted, "MCP Parse Result": [{"json": {"ok": True, "data": evidence}}]},
    )[0]["json"]

    market = json.loads(final["output"])["market"]
    assert market["scope"]["role"] == "fpga"
    assert market["scope"]["first_activation_month"] == "2022-04"
    assert market["scope"]["last_activation_month"] == "2024-03"
    assert market["demand_count"]["result"] == 0
    assert market["all_postings"]["denominator"] == 120
    assert market["postings_with_recorded_skills"]["denominator"] == 98
    assert market["postings_without_description"] == 120
    assert market["posting_evidence"]["description"] is None


def test_fpga_syllabus_question_preserves_review_statuses_in_chat():
    from server import _skill_evidence

    question = "برای FPGA شواهد سرفصل ECE 2031 و ECE 385 را نشان بده"
    prepared = _prepare(question)
    validated = _run_node_code(
        "Validate Plan", [{"json": {"text": "unsupported"}}],
        {"Prepare Input": [{"json": prepared}]},
    )[0]["json"]
    assert validated["valid"] is True
    assert validated["plan"]["tool"] == "skill_evidence"
    result = _skill_evidence(**validated["plan"]["arguments"])
    formatted = [{"json": {"selectedTool": "skill_evidence"}}]
    final = _run_node_code(
        "Compose Final", formatted,
        {"Format Result": formatted, "MCP Parse Result": [{"json": {"ok": True, "data": result}}]},
    )[0]["json"]

    courses = json.loads(final["output"])["education"]["courses"]
    assert [course["course_id"] for course in courses] == ["ECE 2031", "ECE 385"]
    assert {
        (course["course_id"], row["skill_id"]): row["status"]
        for course in courses for row in course["skills"]
        if row["skill_id"] == "verilog"
    } == {
        ("ECE 2031", "verilog"): "not_mentioned_in_full_syllabus",
        ("ECE 385", "verilog"): "insufficient_course_information",
    }


@pytest.mark.parametrize("question", ["Show FPGA competency gaps", "شاخص‌های مهارت اف‌پی‌جی‌ای را نشان بده"])
def test_fpga_skill_indicators_follow_the_workflow_route(question):
    from server import _skill_evidence

    prepared = _prepare(question)
    gated = _run_node_code("Domain Gate", [{"json": prepared}])[0]["json"]
    assert gated["inScope"] is True
    route = _run_node_code(
        "Validate Plan", [{"json": {"text": "unsupported"}}],
        {"Prepare Input": [{"json": prepared}]},
    )[0]["json"]["plan"]
    assert route["tool"] == "skill_evidence"
    evidence = _skill_evidence(**route["arguments"])
    formatted = [{"json": {"selectedTool": "skill_evidence"}}]
    final = _run_node_code(
        "Compose Final", formatted,
        {"Format Result": formatted, "MCP Parse Result": [{"json": {"ok": True, "data": evidence}}]},
    )[0]["json"]
    report = json.loads(final["output"])["indicators"]
    assert report["market_scope"]["total_postings"] == 120
    assert report["skills"][1]["skill_id"] == "vhdl"
    assert report["skills"][1]["market_demand"]["result"] == 72.5
    assert report["skills"][1]["competency_gap"]["result"] is None
