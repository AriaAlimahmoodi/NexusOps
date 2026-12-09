"""Add an analysis-only independent Ollama review stage to an exported n8n workflow."""
from __future__ import annotations

import argparse
import json
import re
import uuid
from pathlib import Path

WORKFLOW_ID = "tful5Cg4acuqsUTJ"
NAMESPACE = uuid.UUID("38d731c3-5680-47d7-b053-114fbe90a877")
MARKER = "NEXUSOPS_ANALYSIS_REVIEW_V1"
ROUTE_MARKER = "NEXUSOPS_ANALYSIS_ROUTE_FALLBACK_V2"
INTENT_MARKER = "NEXUSOPS_ANALYSIS_INTENT_V2"


def stable_id(name: str) -> str:
    return str(uuid.uuid5(NAMESPACE, name))


def js_nodes():
    review_prompt = f"""={MARKER}
NEXUSOPS_ANALYSIS_REVIEW_V2
You are the independent quality reviewer for NexusOps analytical answers.
Review the draft against the evidence context and question. Check all numbers, skill-to-value assignments, rankings, source scope, missing-data notes, and unsupported causal or absence claims. The evidence context is the only source of truth. Do not add facts or reveal chain-of-thought.
For skill-gap results, explain the ranking with the returned market share, documented course coverage, distinct course count, and reported percentage-point gap. Treat the gap as a prioritization signal. A zero documented relation means only that no explicit relation was found in the available registered evidence; never rewrite it as "the skill is not taught", "there are no courses", or an equivalent factual claim. When coverage is positive, state that evidence exists. If status is partial_success, say that configured sources were unavailable and keep the conclusion scoped to available evidence. Write fluent, concise Persian when the authoritative language is Persian; avoid leaking internal field names and English boilerplate into the interpretation.
Question: {{{{ $(\"Prepare LLM Context\").first().json.question }}}}
Authoritative language: {{{{ $(\"Prepare LLM Context\").first().json.responseLanguage }}}}
Evidence context JSON: {{{{ $(\"Prepare LLM Context\").first().json.contextJson }}}}
Analyst draft: {{{{ $json.text }}}}
Return exactly one JSON object, no Markdown, with this schema:
{{\"decision\":\"approve|revise|reject\",\"answer\":\"final concise evidence-based interpretation in the authoritative language\",\"issues\":[\"short issue descriptions\"],\"insufficient_evidence\":false}}
If the draft contains an unsupported or misattributed claim, correct it using only supplied evidence and set decision=revise. If the context cannot support a useful interpretation, set decision=reject and answer with a short explanation of the evidence limitation. For approve, answer may preserve the draft with only necessary clarity edits. Keep the answer focused, under 120 words; do not reproduce the factual result tables already rendered by Compose Final. Limit issues to four short items."""
    validate_code = r'''const fallback = language => language === "en"
  ? "Independent review could not validate the analytical interpretation from the available evidence."
  : "بازبینی مستقل نتوانست تفسیر تحلیلی را با شواهد موجود تأیید کند.";
// NEXUSOPS_REVIEW_SAFE_LANGUAGE_V1
const current = $input.first()?.json ?? {};
const raw = String(current.text ?? current.output ?? "").trim();
const language = String($("Prepare LLM Context").first()?.json?.responseLanguage ?? "fa");
const match = raw.match(/\{[\s\S]*\}/);
let parsed = null;
if (match) { try { parsed = JSON.parse(match[0]); } catch {} }
const valid = parsed &&
  ["approve", "revise", "reject"].includes(parsed.decision) &&
  typeof parsed.answer === "string" && parsed.answer.trim().length > 0 &&
  parsed.answer.length <= 12000 &&
  Array.isArray(parsed.issues) && parsed.issues.every(x => typeof x === "string") &&
  typeof parsed.insufficient_evidence === "boolean";
if (!valid) {
  return [{json:{text:fallback(language),analysisReviewStatus:"rejected_invalid_review",analysisReviewIssues:["invalid_or_missing_review_json"]}}];
}
let safeAnswer = parsed.answer.trim()
  .replace(/__NEXUSOPS_MISSING_GROUP__/g, language === "en" ? "not recorded" : "ثبت نشده");
if (language === "fa") {
  safeAnswer = safeAnswer
    .replace(/سه شکاف مهم در آموزش[^:؛]{0,100}عبارت(?:ند|اند) از/gu,
      "سه مهارت با بیشترین فاصلهٔ ثبت‌شده میان سهم بازار و پوشش مستند عبارت‌اند از")
    .replace(/(?:،|,)\s*(?:بدون درس مستند(?:\s+در دانشگاه[\u200c ]?ها)?|بدون مستندات درسی)(?:،|,)?/gu,
      "؛ در داده‌های در دسترس رابطه‌ای میان این مهارت و درس‌ها ثبت نشده؛")
    .replace(/([0-9۰-۹]+(?:[.,][0-9۰-۹]+)?)\s*[%٪]\s*درس مستند دارد/gu,
      "پوشش مستند دروس آن $1٪ است")
    .replace(/سیگنال\s+پریوریتی/gu, "شاخص اولویت‌بندی")
    .replace(/\bpriority signal\b/gi, "شاخص اولویت‌بندی")
    .replace(/%/g, "٪");
}
return [{json:{text:safeAnswer,analysisReviewStatus:parsed.decision,analysisReviewIssues:parsed.issues,insufficientEvidence:parsed.insufficient_evidence}}];'''
    passthrough_code = r'''const item = $input.first()?.json ?? {};
return [{json:{...item, text:String(item.text ?? item.output ?? "")}}];'''
    return review_prompt, validate_code, passthrough_code


def patch_workflow(workflow: dict) -> dict:
    if workflow.get("id") not in (None, WORKFLOW_ID):
        raise ValueError(f"Unexpected workflow ID: {workflow.get('id')}")
    nodes = workflow.get("nodes")
    connections = workflow.get("connections")
    if not isinstance(nodes, list) or not isinstance(connections, dict):
        raise ValueError("Export must contain workflow nodes and connections")
    node_map = {node.get("name"): node for node in nodes}
    required = {"Answer Writer", "Ollama Chat Model1", "Compose Final", "Prepare LLM Context", "Validate Plan"}
    missing = required - set(node_map)
    if missing:
        raise ValueError(f"Required workflow nodes missing: {sorted(missing)}")
    review_names = ("Analysis Requested?", "Validate Analysis Review", "Finalize Analysis Review", "Ollama Analysis Critic Model")
    has_critic = "Analysis Critic" in node_map
    if has_critic and not any(MARKER in json.dumps(node, ensure_ascii=False) for node in nodes if node.get("name") == "Analysis Critic"):
        raise ValueError("Analysis Critic already exists but does not match this patch")
    if not has_critic and any(name in node_map for name in review_names):
        raise ValueError("One or more review-stage node names are already in use")

    writer = node_map["Answer Writer"]
    source_model = node_map["Ollama Chat Model1"]
    if writer.get("type") != "@n8n/n8n-nodes-langchain.chainLlm":
        raise ValueError("Answer Writer is not an n8n LLM chain")
    if source_model.get("type") != "@n8n/n8n-nodes-langchain.lmChatOllama":
        raise ValueError("Expected Ollama Chat Model1 as the analyst model")

    review_prompt, validate_code, passthrough_code = js_nodes()
    if not has_critic:
        model = json.loads(json.dumps(source_model))
        model.update({
            "id": stable_id("ollama-analysis-critic-model"),
            "name": "Ollama Analysis Critic Model",
            "position": [1840, 0],
        })
        model["parameters"]["model"] = "qwen3:8b"
        model["parameters"].setdefault("options", {}).update({"think": False, "numPredict": 512})
        critic = {
            "parameters": {"promptType": "define", "text": review_prompt, "batching": {}},
            "type": "@n8n/n8n-nodes-langchain.chainLlm",
            "typeVersion": writer.get("typeVersion", 1.9),
            "position": [1952, -32],
            "id": stable_id("analysis-critic-chain"),
            "name": "Analysis Critic",
        }
        gate = {
            "parameters": {
                "conditions": {
                    "options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict", "version": 4},
                    "conditions": [{
                        "id": stable_id("analysis-requested-condition"),
                        "leftValue": '={{$json.includeAnalysis}}',
                        "rightValue": True,
                        "operator": {"type": "boolean", "operation": "equals"},
                    }],
                    "combinator": "and",
                },
                "options": {},
            },
            "type": "n8n-nodes-base.if",
            "typeVersion": 2.2,
            "position": [1536, -224],
            "id": stable_id("analysis-review-gate"),
            "name": "Analysis Requested?",
        }
        validator = {
            "parameters": {"mode": "runOnceForAllItems", "jsCode": validate_code},
            "type": "n8n-nodes-base.code",
            "typeVersion": 2,
            "position": [2160, -32],
            "id": stable_id("validate-analysis-review"),
            "name": "Validate Analysis Review",
        }
        finalizer = {
            "parameters": {"mode": "runOnceForAllItems", "jsCode": passthrough_code},
            "type": "n8n-nodes-base.code",
            "typeVersion": 2,
            "position": [2352, -224],
            "id": stable_id("finalize-analysis-review"),
            "name": "Finalize Analysis Review",
        }
        nodes.extend([gate, critic, model, validator, finalizer])

    for name in review_names + ("Analysis Critic",):
        if name not in {node.get("name") for node in nodes}:
            raise ValueError(f"Review-stage node missing after patch: {name}")
    # Upgrade existing reviewer nodes too; previously installed versions kept
    # their original, weaker prompt because only new nodes received review_prompt.
    next(node for node in nodes if node.get("name") == "Analysis Critic")["parameters"]["text"] = review_prompt
    # Bound generation to prevent open-ended local Qwen runs. Preserve reasoning
    # for the analyst; use a concise, non-thinking independent verification pass.
    analyst_options = node_map["Ollama Chat Model1"]["parameters"].setdefault("options", {})
    analyst_options.update({"think": True, "numPredict": 2048})
    critic_model_node = next(node for node in nodes if node.get("name") == "Ollama Analysis Critic Model")
    critic_options = critic_model_node["parameters"].setdefault("options", {})
    critic_options.update({"think": False, "numPredict": 512})
    review_validator_node = next(node for node in nodes if node.get("name") == "Validate Analysis Review")
    # This node is self-contained and deterministic; replacing it upgrades the
    # output safety rules on already-patched workflows as well as fresh ones.
    review_validator_node["parameters"]["jsCode"] = validate_code
    if node_map["Validate Plan"]["parameters"].get("jsCode") is None:
        raise ValueError("Validate Plan has no jsCode string")

    # Skip both language models for non-analytical requests. Analysis requests
    # call the analyst first and then the separate critic.
    connections["Prepare LLM Context"]["main"] = [[{"node": "Analysis Requested?", "type": "main", "index": 0}]]
    connections["Analysis Requested?"] = {
        "main": [
            [{"node": "Answer Writer", "type": "main", "index": 0}],
            [{"node": "Finalize Analysis Review", "type": "main", "index": 0}],
        ]
    }
    connections["Answer Writer"]["main"] = [[{"node": "Analysis Critic", "type": "main", "index": 0}]]
    connections["Analysis Critic"] = {
        "main": [[{"node": "Validate Analysis Review", "type": "main", "index": 0}]]
    }
    connections["Validate Analysis Review"] = {
        "main": [[{"node": "Finalize Analysis Review", "type": "main", "index": 0}]]
    }
    connections["Finalize Analysis Review"] = {
        "main": [[{"node": "Compose Final", "type": "main", "index": 0}]]
    }
    connections["Ollama Analysis Critic Model"] = {
        "ai_languageModel": [[{"node": "Analysis Critic", "type": "ai_languageModel", "index": 0}]]
    }
    connections["Ollama Chat Model1"]["ai_languageModel"] = [[{"node": "Answer Writer", "type": "ai_languageModel", "index": 0}]]

    compose = node_map["Compose Final"]
    code = compose.get("parameters", {}).get("jsCode", "")
    old = 'const a=$("Answer Writer").all().map(x=>x.json);'
    new = 'const a=$("Finalize Analysis Review").all().map(x=>x.json);'
    if code.count(new) == 1:
        pass
    elif code.count(old) == 1:
        compose["parameters"]["jsCode"] = code.replace(old, new, 1)
    else:
        raise ValueError(f"Compose Final source marker must occur once in old or new form; old={code.count(old)}, new={code.count(new)}")

    # Render a canonical skill-gap interpretation from the same structured rows
    # as the table. This preserves the LLM review for broader analyses while
    # keeping units, evidence-absence wording, and Persian prose exact here.
    skill_gap_marker = "// NEXUSOPS_SKILL_GAP_CANONICAL_INTERPRETATION_V3"
    previous_skill_gap_markers = (
        "// NEXUSOPS_SKILL_GAP_CANONICAL_INTERPRETATION_V2",
        "// NEXUSOPS_SKILL_GAP_CANONICAL_INTERPRETATION_V1",
    )
    code = compose["parameters"]["jsCode"]
    if skill_gap_marker not in code:
        skill_gap_branch = '''  }else if(type==="skill_gaps"){
   // NEXUSOPS_SKILL_GAP_CANONICAL_INTERPRETATION_V3
   const finiteMetric=value=>typeof value==="number"?Number.isFinite(value):typeof value==="string"&&value.trim()!==""&&Number.isFinite(Number(value));
   const rankedSkillGapRows=rows.filter(row=>row&&row.skill!=null&&
    finiteMetric(row.market_frequency_share_pct)&&
    finiteMetric(row.course_documentation_coverage_pct)&&
    finiteMetric(row.market_gap_percentage_points));
   const gapLines=rankedSkillGapRows.map((row,index)=>{
    const skillName=String(row.skill);
    const market=fmt(Number(row.market_frequency_share_pct));
    const coverage=fmt(Number(row.course_documentation_coverage_pct));
    const gap=fmt(Number(row.market_gap_percentage_points));
    const linkedValid=finiteMetric(row.courses_with_skill)&&Number(row.courses_with_skill)>=0;
    const totalValid=finiteMetric(row.course_count)&&Number(row.course_count)>=0;
    const evidence=linkedValid&&totalValid
     ?Number(row.courses_with_skill)>0
      ?"رابطهٔ مستند در "+fmt(Number(row.courses_with_skill))+" درس از "+fmt(Number(row.course_count))+" درس ثبت شده است."
      :"در داده‌های در دسترس، رابطهٔ مستندی با درس‌ها ثبت نشده است (0 از "+fmt(Number(row.course_count))+" درس)."
     :"";
    return (index+1)+". **"+skillName+"**: سهم بازار "+market+"٪؛ پوشش مستند دروس "+coverage+"٪؛ شکاف "+gap+" واحد درصد."+(evidence?" "+evidence:"");
   });
   const gapStatus=facts.status??"unknown";
   const gapSourceNotes=limitations.filter(note=>typeof note==="string"&&/(منبع|منابع|در دسترس|دسترس|خوانده نشد|unavailable|unreadable|missing|sources?)/i.test(note));
   const gapSourceIssues=Array.isArray(facts.source_issues)?facts.source_issues.filter(issue=>issue&&typeof issue==="object"):[];
   const gapSourceNames=[...new Set([
    ...gapSourceIssues.map(issue=>issue.index??issue.dataset_id).filter(name=>typeof name==="string"&&/^[a-z][a-z0-9]*(?:_[a-z0-9]+)+$/i.test(name)),
    ...gapSourceNotes.flatMap(note=>note.match(/\\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\\b/gi)??[])
   ])];
   const gapHasPartialSources=["partial_success","partial_failure"].includes(gapStatus)||gapSourceNotes.length>0||gapSourceIssues.length>0;
   const gapLocalizedSourceNotes=gapSourceNotes.filter(note=>/[\u0600-\u06FF]/.test(note));
   const gapSourceNamesLine=gapSourceNames.length?"منابع مشکل‌دار ثبت‌شده: "+gapSourceNames.join(", ")+".":"";
   const gapScope=gapHasPartialSources
    ?"**وضعیت پوشش منابع**\\n\\n"+(gapLocalizedSourceNotes.length?gapLocalizedSourceNotes.map(note=>"- "+note).join("\\n"):"بعضی منابع برنامهٔ درسی در دسترس نبودند یا خوانده نشدند.")+(gapSourceNamesLine?"\\n\\n"+gapSourceNamesLine:"")+"\\nاین رتبه‌بندی فقط منابع خوانده‌شده را پوشش می‌دهد."
    :"";
   const gapLimit="این شکاف برای اولویت‌بندی بررسی برنامهٔ درسی است؛ ثبت‌نشدن رابطه، اثبات نمی‌کند که مهارت آموزش داده نمی‌شود.";
   const gapMethod="واحد شکاف، واحد درصد است: سهم فراوانی بازار منهای پوشش مستند دروس.";
   analysis=fa
    ?"**تفسیر مبتنی بر داده‌های بازگشتی**\\n\\n"+(gapLines.join("\\n")||"ردیف معتبر شکاف مهارتی بازنگشت.")+"\\n\\n"+gapMethod+(gapScope?"\\n\\n"+gapScope:"")+"\\n\\n"+gapLimit
    :"**Interpretation of returned evidence**\\n\\n"+(gapLines.join("\\n")||"No valid skill-gap rows were returned.")+"\\n\\n"+"Gap is measured in percentage points: market frequency share minus documented course coverage."+(gapHasPartialSources?"\\n\\n**Source coverage**\\n\\nSome configured curriculum sources were unavailable or unreadable; this ranking covers only sources that were read.":"")+"\\n\\n"+"This is a prioritization signal. An undocumented relation does not prove that a skill is not taught.";
'''
        branch_start_marker = '  }else if(type==="skill_gaps"){'
        next_branch_marker = '  }else if(type==="skill_demand"){'
        previous_marker = next((marker for marker in previous_skill_gap_markers if marker in code), None)
        if previous_marker:
            old_start = code.rfind(branch_start_marker, 0, code.index(previous_marker))
            old_end = code.find(next_branch_marker, code.index(previous_marker))
            if old_start < 0 or old_end < 0 or code.count(previous_marker) != 1:
                raise ValueError("Could not safely upgrade the prior skill-gap interpretation branch")
            code = code[:old_start] + skill_gap_branch + code[old_end:]
        else:
            if code.count(next_branch_marker) != 1:
                raise ValueError(f"Skill-gap interpretation insertion marker must occur once; found {code.count(next_branch_marker)}")
            code = code.replace(next_branch_marker, skill_gap_branch + next_branch_marker, 1)
        compose["parameters"]["jsCode"] = code

    # Deterministic intent routing converts known evidence limitations into
    # analyzable MCP results instead of a generic unsupported response.
    validate_js = node_map["Validate Plan"]["parameters"]["jsCode"]
    if ROUTE_MARKER not in validate_js:
        anchor = "  // Deterministic skill-gap routing prevents the LLM from inventing unsupported"
        if validate_js.count(anchor) != 1:
            raise ValueError(f"Validate Plan insertion marker must occur once, found {validate_js.count(anchor)}")
        route_code = f'''  // {ROUTE_MARKER}
  const asksTemporalDemandTrend =
    has("مهارت", "مهارت‌ها", "skill", "git", "python", "sql", "linux", "javascript", "fpga", "systemverilog", "vhdl") &&
    has("بازار", "تقاضا", "demand", "market") &&
    has("روند", "trend", "افزایش", "کاهش", "صعودی", "نزولی", "رشد", "افت", "increase", "decrease", "growth", "decline");
  if (asksTemporalDemandTrend) return domainPlan("skill_trends");

  const asksMarketCurriculumCoverageGap =
    has("مهارت", "مهارت‌ها", "مهارت ها", "skill") &&
    has("بازار", "تقاضا", "market", "demand") &&
    has("پوشش مستند دروس", "پوشش دروس", "پوشش دانشگاه", "کمترین پوشش", "course coverage", "curriculum coverage") &&
    has("کمترین", "کافی", "شکاف", "کمبود", "gap", "under-covered", "undercovered");
  if (asksMarketCurriculumCoverageGap) return domainPlan("skill_gaps");

  const asksCourseEmploymentEffect =
    has("درس", "دروس", "course", "curriculum", "پوشش درسی", "course coverage") &&
    has("اشتغال", "استخدام", "فارغ التحصیل", "فارغ‌التحصیل", "employment", "graduate") &&
    has("باعث", "سبب", "اثر", "تاثیر", "تأثیر", "رابطه", "همبستگی", "correlation", "causality", "causal", "cause", "impact", "effect", "influence", "lead to");
  if (asksCourseEmploymentEffect) return domainPlan("course_effectiveness");

'''
        old_route_marker = "  // NEXUSOPS_ANALYSIS_ROUTE_FALLBACK_V1\n"
        if old_route_marker in validate_js:
            start = validate_js.index(old_route_marker)
            end = validate_js.index(anchor, start)
            validate_js = validate_js[:start] + route_code + validate_js[end:]
        else:
            validate_js = validate_js.replace(anchor, route_code + anchor, 1)
        node_map["Validate Plan"]["parameters"]["jsCode"] = validate_js

    # Let colloquial skill-gap routes request a concise top three.
    validate_js = node_map["Validate Plan"]["parameters"]["jsCode"]
    validate_js = validate_js.replace(
        "const domainPlan=analysis_type=>({",
        "const domainPlan=(analysis_type,requestedLimit=domainLimit)=>({",
        1,
    )
    validate_js = validate_js.replace(
        "limit:Math.max(1,Math.min(100,domainLimit))",
        "limit:Math.max(1,Math.min(100,requestedLimit))",
        1,
    )
    node_map["Validate Plan"]["parameters"]["jsCode"] = validate_js

    # Add colloquial routes before existing domain heuristics.
    validate_js = node_map["Validate Plan"]["parameters"]["jsCode"]
    colloquial_marker = "// NEXUSOPS_COLLOQUIAL_ROUTES_V5"
    if colloquial_marker not in validate_js:
        # Replace earlier generated colloquial blocks as a unit. Previous
        # versions declared generic names such as `jobMarket` in the same Code
        # node scope as existing planner bindings, which fails at runtime with
        # "Identifier has already been declared".
        route_anchor = "  // " + ROUTE_MARKER
        if validate_js.count(route_anchor) != 1:
            raise ValueError("Expected one deterministic analysis route anchor")
        for legacy_marker in (
            "  // NEXUSOPS_COLLOQUIAL_ROUTES_V4\n",
            "  // NEXUSOPS_COLLOQUIAL_ROUTES_V3\n",
            "  // NEXUSOPS_COLLOQUIAL_ROUTES_V2\n",
            "  // NEXUSOPS_COLLOQUIAL_ROUTES_V1\n",
        ):
            start = validate_js.find(legacy_marker)
            if start < 0:
                continue
            end = validate_js.find(route_anchor, start)
            if end < 0:
                raise ValueError(f"Could not find route anchor after {legacy_marker.strip()}")
            validate_js = validate_js[:start] + validate_js[end:]

        colloquial_routes = f'''  {colloquial_marker}
  {{
    const colloquialMarketV5 = has("بازار کار", "آگهی استخدام", "توی بازار", "بازار") || /آگهی.{{0,12}}استخدام/u.test(q);
    const colloquialCoursesV5 = has("دانشگاه", "سرفصل", "درس");
    if (colloquialMarketV5 && colloquialCoursesV5 &&
        has("کم درس میدن", "کم درس می دن", "کم یاد میدن", "کم یاد می دن", "کم یاد می‌دن", "جاش خالیه", "جاشون خالیه", "کم بهش می پردازن")) {{
      return domainPlan("skill_gaps", 3);
    }}
    if (colloquialMarketV5 && has("مد شده", "داره بیشتر میشه", "داره بیشتر می شه", "داره بیشتر می‌شه", "داره کمتر میشه", "داره کمتر می شه", "داره کمتر می‌شه") &&
        has("مهارت", "git", "python", "پایتون", "linux", "لینوکس", "sql")) {{
      return domainPlan("skill_trends");
    }}
    if (colloquialCoursesV5 && has("سر کار", "کار پیدا", "استخدام", "اشتغال") &&
        has("کمک می کنه", "کمک می‌کنه", "کمک میکنه", "کمک می‌کنن", "باعث میشه", "باعث می شه", "باعث می‌شه")) {{
      return domainPlan("course_effectiveness");
    }}
  }}

'''
        validate_js = validate_js.replace(route_anchor, colloquial_routes + route_anchor, 1)
        node_map["Validate Plan"]["parameters"]["jsCode"] = validate_js

    # Keep natural-language limits such as "three skills" on the deterministic
    # domain route; otherwise the fallback would silently return the default 10.
    validate_js = node_map["Validate Plan"]["parameters"]["jsCode"]
    if 'has("سه مهارت","۳ مهارت","three skills")' not in validate_js:
        # n8n exports have appeared with different whitespace in this expression;
        # match the semantic fallback instead of depending on one exact line.
        three_limit = re.compile(
            r'has\(\s*"پنج مهارت"\s*,\s*"۵ مهارت"\s*,\s*"five skills"\s*\)'
            r'\s*\?\s*5\s*:\s*10'
        )
        matches = list(three_limit.finditer(validate_js))
        replacement = 'has("پنج مهارت","۵ مهارت","five skills")?5:has("سه مهارت","۳ مهارت","three skills")?3:10'
        if len(matches) == 1:
            validate_js = three_limit.sub(replacement, validate_js, count=1)
        elif len(matches) == 0:
            # Some published drafts use a plain null-coalescing default (??10)
            # and have no explicit five-skills branch to extend.
            domain_limit_line = re.compile(r"^\s*const\s+domainLimit\s*=\s*Number\([^\n]*\);\s*$", re.M)
            lines = list(domain_limit_line.finditer(validate_js))
            if len(lines) != 1:
                raise ValueError(
                    "Could not identify one domainLimit declaration to add the three-skills default; "
                    f"found {len(lines)}"
                )
            line = lines[0].group(0)
            default_match = re.search(r"\?\?\s*10(?=\s*\)\s*;?\s*$)", line)
            if default_match is None:
                raise ValueError("domainLimit declaration has no supported default-10 fallback")
            replacement = '??(has("سه مهارت","۳ مهارت","three skills")?3:10)'
            line = line[:default_match.start()] + replacement + line[default_match.end():]
            validate_js = validate_js[:lines[0].start()] + line + validate_js[lines[0].end():]
        else:
            raise ValueError(f"Expected at most one five-skills domain limit expression, found {len(matches)}")
        node_map["Validate Plan"]["parameters"]["jsCode"] = validate_js

    # Market/curriculum gap and causal/relationship questions must set includeAnalysis so their
    # domain-tool evidence is interpreted instead of only tabulated.
    prepare_js = node_map["Prepare Input"]["parameters"].get("jsCode", "")
    intent_line = next((line for line in prepare_js.splitlines() if "const domainAnalysisIntent=" in line), None)
    if intent_line is None or prepare_js.count(intent_line) != 1:
        raise ValueError("Prepare Input domainAnalysisIntent expression must occur once")
    code_part = intent_line.split("//", 1)[0].rstrip()
    updated_intent = code_part
    intent_marker_v3 = "NEXUSOPS_COLLOQUIAL_INTENT_V3"
    if intent_marker_v3 not in prepare_js:
        causal_or_gap = (
            ' || /(?:کمترین پوشش|پوشش مستند دروس|پوشش کافی|کمبود پوشش|شکاف مهارتی|market.curriculum gap|'
            '(?=.*(?:بازار کار|بازار|آگهی.{0,12}استخدام|market))(?=.*(?:دانشگاه|درس|سرفصل|course|curriculum))'
            '(?=.*(?:کم یاد می.?دن|کم درس می.?دن|جاش خالیه|جاشون خالیه|under.covered|coverage gap))|'
            '(?=.*(?:بازار کار|بازار|آگهی.{0,12}استخدام|market))(?=.*(?:مهارت|پایتون|python|linux|sql))'
            '(?=.*(?:داره بیشتر می.?شه|داره کمتر می.?شه|روند|رشد|افت|trend|growth|decline))|'
            '(?=.*(?:دانشگاه|درس|سرفصل|course|curriculum))(?=.*(?:سر کار|کار پیدا|استخدام|اشتغال|employment))'
            '(?=.*(?:کمک می.?کن|باعث|سبب|علت|اثر|تاثیر|تأثیر|رابطه|همبستگی|causal|cause|correlation|impact|effect)))/i.test(question)'
        )
        if not code_part.rstrip().endswith(";"):
            raise ValueError("Prepare Input domainAnalysisIntent expression has no final semicolon")
        updated_intent = code_part.rstrip()[:-1] + causal_or_gap + ";"
    if updated_intent != intent_line:
        updated_intent = (
            updated_intent.split("//", 1)[0].rstrip()
            + " // " + INTENT_MARKER + " NEXUSOPS_COLLOQUIAL_INTENT_V2 " + intent_marker_v3
        )
    if updated_intent != intent_line:
        node_map["Prepare Input"]["parameters"]["jsCode"] = prepare_js.replace(intent_line, updated_intent, 1)
    # Sanitize the final output too: deterministic renderers can bypass the reviewer.
    final_code = compose["parameters"]["jsCode"]
    final_marker = "// NEXUSOPS_FINAL_MISSING_GROUP_V1"
    if final_marker not in final_code:
        output_field = re.compile(r"\boutput\s*,\s*text\s*:\s*output\b")
        replacement = "output:cleanOutput,text:cleanOutput"
        return_at = final_code.rfind("return [{json:")
        if return_at < 0:
            raise ValueError("Final output return was not found")
        tail, count = output_field.subn(replacement, final_code[return_at:])
        if count != 1:
            raise ValueError("Expected one final output/text pair for sanitization")
        final_code = final_code[:return_at] + tail
        cleanup = (
            final_marker + '\n'
            'const cleanOutput = output.replace(/__NEXUSOPS_MISSING_GROUP__/g, '
            'language === "en" ? "not recorded" : "ثبت نشده");\n'
        )
        compose["parameters"]["jsCode"] = final_code[:return_at] + cleanup + final_code[return_at:]
    return workflow


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workflow", type=Path, help="n8n workflow export JSON")
    parser.add_argument("--output", type=Path, help="patched output (default: overwrite input)")
    args = parser.parse_args()
    payload = json.loads(args.workflow.read_text(encoding="utf-8-sig"))
    was_list = isinstance(payload, list)
    if was_list:
        if len(payload) != 1:
            raise ValueError("Expected exactly one exported workflow")
        workflow = payload[0]
    else:
        workflow = payload
    patch_workflow(workflow)
    output = args.output or args.workflow
    if was_list:
        payload[0] = workflow
        serialized = payload
    else:
        serialized = workflow
    output.write_text(json.dumps(serialized, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"WORKFLOW_PATCH_VALIDATED {output}")
    print("ANALYSIS_REVIEW_NODES=5 CRITIC_MODEL=qwen3:8b ANALYSIS_ONLY_GATE=true NON_ANALYSIS_LLM_CALLS=0 INTENT_FALLBACKS=2 CAUSAL_INTENT_ANALYSIS=true")

if __name__ == "__main__":
    main()
