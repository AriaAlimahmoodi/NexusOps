import copy
import importlib.util
import json
import shutil
from pathlib import Path

import pytest

from scripts.patch_analysis_review_workflow import INTENT_MARKER, MARKER, ROUTE_MARKER, patch_workflow

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / "tests" / "fixtures" / "workflows" / "agentic-workflow-pre-operational.json"


def patched():
    return patch_workflow(copy.deepcopy(json.loads(WORKFLOW.read_text(encoding="utf-8-sig"))))


def test_critic_is_only_connected_to_analysis_branch():
    workflow = patched()
    connections = workflow["connections"]
    assert connections["Prepare LLM Context"]["main"][0][0]["node"] == "Analysis Requested?"
    branches = connections["Analysis Requested?"]["main"]
    # n8n IF output 0 is true; analysis requests must call the analyst.
    assert branches[0][0]["node"] == "Answer Writer"
    # Output 1 is false; ordinary data requests bypass both LLM calls.
    assert branches[1][0]["node"] == "Finalize Analysis Review"
    assert connections["Answer Writer"]["main"][0][0]["node"] == "Analysis Critic"


def test_critic_uses_separate_qwen_model_and_evidence_context():
    workflow = patched()
    nodes = {node["name"]: node for node in workflow["nodes"]}
    assert nodes["Ollama Analysis Critic Model"]["parameters"]["model"] == "qwen3:8b"
    critic_options = nodes["Ollama Analysis Critic Model"]["parameters"]["options"]
    analyst_options = nodes["Ollama Chat Model1"]["parameters"]["options"]
    assert critic_options["think"] is False
    assert critic_options["numPredict"] == 512
    assert analyst_options["think"] is True
    assert analyst_options["numPredict"] == 2048
    prompt = nodes["Analysis Critic"]["parameters"]["text"]
    assert MARKER in prompt
    assert 'Prepare LLM Context' in prompt
    assert 'Analyst draft' in prompt
    assert 'Return exactly one JSON object' in prompt


def test_compose_uses_the_reviewed_analysis_text():
    workflow = patched()
    nodes = {node["name"]: node for node in workflow["nodes"]}
    assert 'const a=$("Finalize Analysis Review").all().map(x=>x.json);' in nodes["Compose Final"]["parameters"]["jsCode"]


def test_review_validator_replaces_internal_missing_group_token():
    workflow = patched()
    nodes = {node["name"]: node for node in workflow["nodes"]}
    validator = nodes["Validate Analysis Review"]["parameters"]["jsCode"]
    assert "__NEXUSOPS_MISSING_GROUP__" in validator
    assert '"ثبت نشده"' in validator
    assert '"not recorded"' in validator


def test_patching_an_already_patched_workflow_is_idempotent():
    workflow = patched()
    before = json.dumps(workflow, ensure_ascii=False, sort_keys=True)
    after = patch_workflow(workflow)
    assert json.dumps(after, ensure_ascii=False, sort_keys=True) == before


def test_three_skill_limit_patch_tolerates_n8n_export_whitespace():
    workflow = json.loads(WORKFLOW.read_text(encoding="utf-8-sig"))
    if isinstance(workflow, list):
        workflow = workflow[0]
    validator = next(node for node in workflow["nodes"] if node["name"] == "Validate Plan")
    validator["parameters"]["jsCode"] = validator["parameters"]["jsCode"].replace(
        'has("پنج مهارت","۵ مهارت","five skills")?5:10',
        'has( "پنج مهارت", "۵ مهارت", "five skills" ) ? 5 : 10',
    )
    patched_workflow = patch_workflow(workflow)
    patched_validator = next(
        node for node in patched_workflow["nodes"] if node["name"] == "Validate Plan"
    )["parameters"]["jsCode"]
    assert 'has("سه مهارت","۳ مهارت","three skills")?3:10' in patched_validator


def test_three_skill_limit_patch_supports_plain_default_fallback():
    workflow = json.loads(WORKFLOW.read_text(encoding="utf-8-sig"))
    if isinstance(workflow, list):
        workflow = workflow[0]
    validator = next(node for node in workflow["nodes"] if node["name"] == "Validate Plan")
    validator["parameters"]["jsCode"] = validator["parameters"]["jsCode"].replace(
        'const domainLimit=Number(domainLimitMatch?.[1]??domainLimitMatch?.[2]??(has("پنج مهارت","۵ مهارت","five skills")?5:10));',
        'const domainLimit=Number(domainLimitMatch?.[1]??domainLimitMatch?.[2]??10);',
    )
    patched_workflow = patch_workflow(workflow)
    patched_validator = next(
        node for node in patched_workflow["nodes"] if node["name"] == "Validate Plan"
    )["parameters"]["jsCode"]
    assert '??(has("سه مهارت","۳ مهارت","three skills")?3:10)' in patched_validator


def test_upgrade_repairs_existing_intent_marker_and_unsanitized_token():
    workflow = patched()
    nodes = {node["name"]: node for node in workflow["nodes"]}
    prepare_js = nodes["Prepare Input"]["parameters"]["jsCode"]
    intent_line = next(line for line in prepare_js.splitlines() if "const domainAnalysisIntent=" in line)
    reduced_line = intent_line.split(" || /(?:کمترین پوشش", 1)[0].rstrip()
    if "//" in reduced_line:
        reduced_line = reduced_line.split("//", 1)[0].rstrip()
    reduced_line += "; // NEXUSOPS_ANALYSIS_INTENT_V2"
    nodes["Prepare Input"]["parameters"]["jsCode"] = prepare_js.replace(intent_line, reduced_line)

    review_js = nodes["Validate Analysis Review"]["parameters"]["jsCode"]
    review_js = review_js.replace(
        '  .replace(/__NEXUSOPS_MISSING_GROUP__/g, language === "en" ? "not recorded" : "ثبت نشده");',
        '; // old token marker __NEXUSOPS_MISSING_GROUP__',
        1,
    )
    nodes["Validate Analysis Review"]["parameters"]["jsCode"] = review_js

    upgraded = patch_workflow(workflow)
    upgraded_nodes = {node["name"]: node for node in upgraded["nodes"]}
    assert "کمترین پوشش" in upgraded_nodes["Prepare Input"]["parameters"]["jsCode"]
    assert '.replace(/__NEXUSOPS_MISSING_GROUP__/g' in upgraded_nodes["Validate Analysis Review"]["parameters"]["jsCode"]


def test_known_temporal_and_causal_intents_get_evidence_limited_routes():
    workflow = patched()
    nodes = {node["name"]: node for node in workflow["nodes"]}
    validator = nodes["Validate Plan"]["parameters"]["jsCode"]
    assert ROUTE_MARKER in validator
    assert 'return domainPlan("skill_trends")' in validator
    assert 'return domainPlan("course_effectiveness")' in validator
    assert 'return domainPlan("skill_gaps")' in validator
    assert 'has("سه مهارت","۳ مهارت","three skills")?3' in validator
    assert '"skill", "git", "python", "sql", "linux"' in validator
    prepared_input = nodes["Prepare Input"]["parameters"]["jsCode"]
    assert INTENT_MARKER in prepared_input
    assert "باعث|سبب|علت" in prepared_input


def test_colloquial_questions_enable_analysis_and_route_with_expected_scope():
    workflow = patched()
    nodes = {node["name"]: node for node in workflow["nodes"]}
    validator = nodes["Validate Plan"]["parameters"]["jsCode"]
    prepared_input = nodes["Prepare Input"]["parameters"]["jsCode"]
    assert "NEXUSOPS_COLLOQUIAL_ROUTES_V5" in validator
    assert 'return domainPlan("skill_gaps", 3)' in validator
    assert "داره بیشتر می‌شه" in validator
    assert "کمک می‌کنه" in validator
    assert "NEXUSOPS_COLLOQUIAL_INTENT_V2" in prepared_input
    assert "کم یاد می.?دن" in prepared_input
    assert "کمک می.?کن" in prepared_input


def test_non_analysis_requests_skip_both_llm_calls():
    workflow = patched()
    connections = workflow["connections"]
    assert connections["Prepare LLM Context"]["main"][0][0]["node"] == "Analysis Requested?"
    assert connections["Analysis Requested?"]["main"][0][0]["node"] == "Answer Writer"
    assert connections["Analysis Requested?"]["main"][1][0]["node"] == "Finalize Analysis Review"
    assert connections["Answer Writer"]["main"][0][0]["node"] == "Analysis Critic"


def test_temporal_and_causal_questions_build_supported_domain_plans(tmp_path):
    if shutil.which("node") is None:
        pytest.skip("Node.js is required for the n8n Code node route test")
    workflow = patched()
    workflow_file = tmp_path / "workflow.json"
    workflow_file.write_text(json.dumps(workflow, ensure_ascii=False), encoding="utf-8")
    helper_path = ROOT / "tests" / "test_n8n_workflow_runtime.py"
    spec = importlib.util.spec_from_file_location("n8n_workflow_runtime_helper", helper_path)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    helper.WORKFLOW_PATH = workflow_file

    cases = (
        ("آیا تقاضای Git در بازار ایران طی سال‌های اخیر روند صعودی داشته است؟", "skill_trends"),
        ("آیا داده‌های موجود ثابت می‌کنند پوشش یک درس باعث اشتغال بهتر فارغ‌التحصیلان می‌شود؟", "course_effectiveness"),
        ("سه مهارت پرتقاضای بازار ایران با کمترین پوشش مستند دروس را رتبه‌بندی کن و با شواهد توضیح بده.", "skill_gaps"),
    )
    for question, analysis_type in cases:
        prepared = helper._run_node_code(
            "Prepare Input", [{"json": {"chatInput": question}}]
        )[0]["json"]
        assert prepared["includeAnalysis"] is True
        validated = helper._run_node_code(
            "Validate Plan", [{"json": {"text": "unsupported"}}],
            {"Prepare Input": [{"json": prepared}]},
        )[0]["json"]
        assert validated["valid"] is True
        assert validated["plan"]["tool"] == "analyze_university_market"
        assert validated["plan"]["arguments"]["analysis_type"] == analysis_type
        if analysis_type == "skill_gaps":
            assert validated["plan"]["arguments"]["limit"] == 3
