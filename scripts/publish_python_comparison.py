"""Publish the Python market and curriculum comparison route to local n8n."""

import argparse
import getpass
import json
from datetime import datetime
from pathlib import Path
import subprocess
import time
from urllib.request import Request, urlopen


TOOL = "compare_skill_market_curriculum"

ROUTE = r'''
// NEXUSOPS_PYTHON_COMPARISON_V1
if (/\bpython\b|پایتون/iu.test(q) &&
    /بازار|آگهی|market|job postings?/iu.test(q) &&
    /درس|دانشگاه|آموزش|curriculum|courses?/iu.test(q) &&
    /مقایسه|هم.?راستا|compare|coverage|پوشش/iu.test(q)) {
  return direct("compare_skill_market_curriculum", {
    skill_id: "python",
    market_scope: realOnly && !syntheticOnly ? "real" :
      syntheticOnly && !realOnly ? "synthetic" : "both"
  });
}
'''

RENDER = r'''
  if (selectedTool === "compare_skill_market_curriculum" &&
      ["success","partial","unavailable"].includes(data.status)) {
    const en = requestLanguage === "en";
    const labels = {
      market_real: en ? "Real job postings" : "آگهی‌های واقعی بازار کار",
      market_synthetic: en ? "Synthetic job postings" : "آگهی‌های مصنوعی بازار کار",
      curriculum_real: en ? "Reviewed national curriculum" : "برنامهٔ درسی ملی واقعی",
      curriculum_synthetic: en ? "Synthetic curriculum" : "برنامهٔ درسی مصنوعی"
    };
    const lines = [];
    for (const [section, item] of Object.entries(data.sections ?? {})) {
      if (!labels[section]) continue;
      const unit = item.unit === "postings" ? (en ? "postings" : "آگهی") :
        (en ? "program–course pairs" : "زوج برنامه–درس");
      const share = Number.isFinite(item.share_pct) ? " (" + item.share_pct + "%)" : "";
      const sources = Object.entries(item.evidence_documents ?? item.source_counts ?? {})
        .map(([source, count]) => source + " (" + count + ")");
      lines.push("**" + labels[section] + "**: " + item.matching_count +
        (en ? " of " : " از ") + item.total_count + " " + unit + share);
      const index = [item.index ?? item.catalog_index, item.evidence_index].filter(Boolean).join(" / ");
      if (index || sources.length) lines.push((en ? "Source: " : "منشأ: ") +
        [index, sources.join(", ")].filter(Boolean).join(" — "));
      if (item.source_counts_complete === false || item.unmatched_evidence_keys > 0) {
        lines.push(en ? "Source or evidence coverage is incomplete." : "پوشش منشأ یا شواهد کامل نیست.");
      }
      lines.push("");
    }
    for (const section of Object.keys(data.unavailable ?? {})) {
      if (labels[section]) lines.push((en ? "Unavailable: " : "در دسترس نبود: ") + labels[section], "");
    }
    lines.push(en
      ? "Posting share and documented course coverage have different denominators. An explicit mention does not establish proficiency or market alignment."
      : "سهم آگهی‌ها و پوشش مستند دروس مخرج‌های متفاوتی دارند. اشارهٔ صریح در سند، مهارت دانشجو یا هم‌راستایی با بازار را ثابت نمی‌کند.");
    result = {rows: [], columns: [], tableMarkdown: lines.join("\n"),
      extra: {comparison_sections: data.sections, limitations: data.limitations}};
  } else
'''

COMPOSE_GUARD = r'''
// NEXUSOPS_PYTHON_COMPARISON_DETERMINISTIC_REPLY_V1
const comparisonResult = r.find(item =>
  item.selectedTool === "compare_skill_market_curriculum" &&
  item.executionSuccess === true
);
if (comparisonResult) {
  const body = String(comparisonResult.tableMarkdown ?? "").trim();
  const title = english ? "## Analysis result" : "## نتیجه تحلیل";
  const heading = english ? "Results:" : "نتایج درخواست شما:";
  const output = [heading, title, body].filter(Boolean).join("\n\n");
  const comparisonMode = comparisonResult.responseMode ?? request.responseMode ?? "combined";
  const formatMeta = $("Format Result").all().map(item => item.json ?? {});
  const requestStartedAt = Number(request.requestStartedAt);
  const formatCompletedAt = Math.max(0, ...formatMeta.map(item => Number(item.formatCompletedAt) || 0));
  const finishedAt = Date.now();
  return [{json:{
    output, text:output, responseMode:comparisonMode, language, traceId:request.traceId ?? null,
    timingsMs:{
      pre_answer_pipeline:Number.isFinite(requestStartedAt) && formatCompletedAt >= requestStartedAt ? formatCompletedAt-requestStartedAt : null,
      answer_generation_and_compose:formatCompletedAt ? Math.max(0,finishedAt-formatCompletedAt) : null,
      total_workflow:Number.isFinite(requestStartedAt) ? Math.max(0,finishedAt-requestStartedAt) : null
    },
    toolTimings:formatMeta.map(item=>({plan_index:item.planIndex ?? null,tool:item.selectedTool ?? null,duration_ms:item.toolRoundTripMs ?? null})),
    totalResults:r.length, successfulResults:1, failedResults:0,
    unrecognizedResults:comparisonResult.recognized===true?0:1,
    analysisIncluded:false, multiPlan:r.length>1
  }}];
}
'''


def replace(code, old, new):
    if code.count(old) != 1:
        raise ValueError(f"Expected one workflow anchor: {old}")
    return code.replace(old, new, 1)


def patch(workflow):
    nodes = {node["name"]: node["parameters"] for node in workflow["nodes"]}
    pre = nodes["Preplan Colloquial Skill Gaps"]
    edits = {}
    code = pre["jsCode"]
    if "NEXUSOPS_PYTHON_COMPARISON_V1" not in code:
        anchor = "const postingRanking" if "const postingRanking" in code else "if(market&&skill&&ranking&&!realOnly){"
        pre["jsCode"] = replace(code, anchor, ROUTE + "\n" + anchor)
        edits["Preplan Colloquial Skill Gaps"] = pre
    validator = nodes["Validate Plan"]
    original_validator = validator["jsCode"]
    anchor = 'else if(tool==="analyze_university_market"){'
    if 'else if(tool==="compare_skill_market_curriculum")' not in validator["jsCode"]:
        validator["jsCode"] = replace(validator["jsCode"], anchor, '''
else if(tool==="compare_skill_market_curriculum"){
  const skill = String(a?.skill_id ?? "").trim().toLowerCase();
  const scope = a?.market_scope ?? "both";
  if(skill !== "python" || !["real","synthetic","both"].includes(scope) ||
      Object.keys(a ?? {}).some(key => !["skill_id","market_scope"].includes(key))) {
    e.push("Invalid Python comparison arguments.");
  }
  args = {skill_id:skill,market_scope:scope};
}
''' + anchor)
    anchor = "let data=raw.marketPostingRoute===true"
    if 'raw.directPlan===true && extract(txt)?.tool==="compare_skill_market_curriculum"' not in validator["jsCode"]:
        if anchor not in validator["jsCode"]:
            anchor = "let data=deterministicAnalyticsPlan(q)"
        validator["jsCode"] = replace(
            validator["jsCode"], anchor,
            anchor.replace("let data=", 'let data=raw.directPlan===true && extract(txt)?.tool==="compare_skill_market_curriculum" ? extract(txt) : ', 1),
        )
    # Keep a deterministic legacy intent fallback from overwriting this exact
    # direct route when the question also matches the broad curriculum-gap rule.
    for fallback in ("if (curriculumMarketGapIntent) {", "if(curriculumMarketGapIntent){"):
        if fallback in validator["jsCode"]:
            guarded = fallback.replace("curriculumMarketGapIntent", 'curriculumMarketGapIntent && !(raw.directPlan === true && extract(txt)?.tool === "compare_skill_market_curriculum")')
            validator["jsCode"] = validator["jsCode"].replace(fallback, guarded, 1)
            break
    if validator["jsCode"] != original_validator:
        edits["Validate Plan"] = validator

    builder = nodes["Build Tool Call"]
    if f'"{TOOL}"' not in builder["jsCode"]:
        builder["jsCode"] = replace(builder["jsCode"], 'const allowed=["skill_evidence"',
                                    f'const allowed=["{TOOL}","skill_evidence"')
        edits["Build Tool Call"] = builder

    renderer = nodes["Format Result"]
    anchor = '  if ((selectedTool === "search_elasticsearch"'
    if "selectedTool === \"compare_skill_market_curriculum\"" not in renderer["jsCode"]:
        if anchor not in renderer["jsCode"]:
            anchor = '  if (selectedTool === "search_elasticsearch") {'
        renderer["jsCode"] = replace(renderer["jsCode"], anchor, RENDER + anchor)
        edits["Format Result"] = renderer

    composer = nodes["Compose Final"]
    if "NEXUSOPS_PYTHON_COMPARISON_DETERMINISTIC_REPLY_V1" not in composer["jsCode"]:
        marker = 'let analysis=a.map(x=>x.text??x.output??"").filter(x=>typeof x==="string"&&x.trim()).join("\\n\\n").trim();'
        composer["jsCode"] = replace(composer["jsCode"], marker, marker + "\n" + COMPOSE_GUARD)
        edits["Compose Final"] = composer
    return edits


def patch_acceptance_regressions(workflow):
    nodes = {node["name"]: node for node in workflow["nodes"]}
    pre = nodes["Preplan Colloquial Skill Gaps"]["parameters"]
    old = 'return direct("search_all_elasticsearch",{query:id,limit:5},"combined");'
    new = (
        'return direct("search_elasticsearch", {query:id, '
        'data_classification: syntheticOnly && !realOnly ? "synthetic" : '
        'realOnly || /^CSE-/i.test(id) ? "real" : "synthetic"}, "combined");'
    )
    if new not in pre["jsCode"]:
        pre["jsCode"] = replace(pre["jsCode"], old, new)

    code = pre["jsCode"]
    lookup_start = "// Exact course IDs are evidence lookups"
    if code.index(lookup_start) < code.index("const syntheticOnly="):
        # Move the existing scope declarations ahead of the early course return.
        declarations = [
            next(line for line in code.splitlines() if line.startswith(f"const {name}="))
            for name in ("realOnly", "syntheticOnly")
        ]
        for declaration in declarations:
            code = replace(code, declaration + "\n", "")
        pre["jsCode"] = replace(code, lookup_start, "\n".join(declarations) + "\n\n" + lookup_start)

    # Keep explicit temporal questions and the English explanation of the
    # skill-gap metric away from generic ranking / unsupported-plan fallbacks.
    acceptance_routes = r'''
// NEXUSOPS_ACCEPTANCE_REVIEW_ROUTES_V1
const explicitTemporalIntent = /(?:چند\s*سال\s*(?:اخیر|گذشته)|روند|رشد|افت|تغییرات\s*(?:تقاضا|بازار)|\b(?:trend|growth|decline|over time|recent years)\b)/iu.test(q);
if (market && skill && explicitTemporalIntent) {
  return [{json:{...i,directPlan:true,acceptanceReviewRoute:true,
    text:JSON.stringify({tool:"analyze_university_market",arguments:{analysis_type:"skill_trends",limit:10},unsupported_reason:null,response_mode:"analysis"})}}];
}
const englishGapLimitation = /\bskill[- ]gap\b/i.test(q) && /\blimitation\b/i.test(q);
if (englishGapLimitation) {
  return [{json:{...i,directPlan:true,acceptanceReviewRoute:true,
    text:JSON.stringify({tool:"analyze_university_market",arguments:{analysis_type:"skill_gaps",limit:5},unsupported_reason:null,response_mode:"analysis"})}}];
}
if (syntheticOnly && skill && has("شکاف","gap")) {
  return [{json:{...i,directPlan:true,acceptanceReviewRoute:true,
    text:JSON.stringify({tool:"get_top_skill_gaps",arguments:{data_classification:"synthetic",limit:3},unsupported_reason:null,response_mode:"combined"})}}];
}
'''
    if "NEXUSOPS_ACCEPTANCE_REVIEW_ROUTES_V1" not in pre["jsCode"]:
        code = pre["jsCode"]
        anchor = "const postingRanking" if "const postingRanking" in code else "if(market&&skill&&ranking&&!realOnly){"
        pre["jsCode"] = replace(code, anchor, acceptance_routes + "\n" + anchor)

    validator = nodes["Validate Plan"]["parameters"]
    validator_code = validator["jsCode"]
    old_resolution = 'let data=raw.directPlan===true && extract(txt)?.tool==="compare_skill_market_curriculum" ? extract(txt) : raw.marketPostingRoute===true ? extract(txt) : (deterministicAnalyticsPlan(q) ?? extract(txt));'
    new_resolution = 'let data=raw.acceptanceReviewRoute===true ? extract(txt) : raw.directPlan===true && extract(txt)?.tool==="compare_skill_market_curriculum" ? extract(txt) : raw.marketPostingRoute===true ? extract(txt) : (deterministicAnalyticsPlan(q) ?? extract(txt));'
    if new_resolution not in validator_code:
        validator["jsCode"] = replace(validator_code, old_resolution, new_resolution)

    # This specialized MCP tool is synthetic-only by contract. Surface that
    # provenance next to the table so the live acceptance test can verify it.
    formatter = nodes["Format Result"]["parameters"]
    provenance_render = '''result = renderTopSkillGaps(data);
    if (result) {
      const scopeLabel = requestLanguage === "en"
        ? "**Data scope:** synthetic."
        : "**دامنه داده:** synthetic (آزمایشی).";
      result.tableMarkdown = [scopeLabel, result.tableMarkdown].filter(Boolean).join("\\n\\n");
      result.extra = {...(result.extra ?? {}), data_classification:"synthetic"};
    }'''
    if '"**دامنه داده:** synthetic (آزمایشی)."' not in formatter["jsCode"]:
        formatter["jsCode"] = replace(formatter["jsCode"], "result = renderTopSkillGaps(data);", provenance_render)

    trend_annotation = r'''// NEXUSOPS_SKILL_TRENDS_LIMITATION_RENDER_V1
const trendPayload = isObject(data?.result) ? data.result : data;
if (selectedTool === "analyze_university_market" && trendPayload?.analysis_type === "skill_trends") {
  const trendNotes = requestLanguage === "en"
    ? ["**Temporal limitation:** the current result is a cross-sectional snapshot, not a time trend.",
       "- The labor-market data has no date or period field.",
       "- Growth or decline cannot be calculated reliably without observations from multiple periods."]
    : ["**محدودیت زمانی:** نتیجهٔ فعلی فقط یک نمای مقطعی است و روند زمانی را نشان نمی‌دهد.",
       "- دادهٔ بازار کار فیلد تاریخ یا دورهٔ زمانی ندارد.",
       "- بدون مشاهدهٔ داده در چند دوره، محاسبهٔ معتبر رشد یا افت ممکن نیست."];
  result = result ?? {countValue:null,rowCount:0,totalRecords:0,shown:0,columns:[],rows:[],tableMarkdown:"",extra:{}};
  result.tableMarkdown = [result.tableMarkdown, ...trendNotes].filter(Boolean).join("\n\n");
  result.extra = {...(result.extra ?? {}), analysis_type:"skill_trends",
    trend_status:trendPayload.trend_status ?? "unavailable",
    limitations:trendPayload.limitations ?? []};
}
'''
    if "NEXUSOPS_SKILL_TRENDS_LIMITATION_RENDER_V1" not in formatter["jsCode"]:
        formatter["jsCode"] = replace(
            formatter["jsCode"], "const recognized = result !== null;",
            trend_annotation + "\nconst recognized = result !== null;",
        )

    critic = nodes["Analysis Critic"]
    params = critic["parameters"]
    context = '{{ $("Prepare LLM Context").first().json.contextJson }}'
    bounded = (
        '{{ (() => { const evidence = String($("Prepare LLM Context").first().json.contextJson ?? ""); '
        'return evidence.length <= 4200 ? evidence : evidence.slice(0, 4200) '
        '+ " [EVIDENCE TRUNCATED: mark insufficient evidence if a claim cannot be verified]"; })() }}'
    )
    if bounded not in params["text"]:
        params["text"] = replace(params["text"], context, bounded)
    # The existing review validator rejects replies without a valid review object.
    critic.update(onError="continueRegularOutput", retryOnFail=True,
                  maxTries=2, waitBetweenTries=15000)
    return {name: nodes[name] for name in (
        "Preplan Colloquial Skill Gaps", "Validate Plan", "Format Result", "Analysis Critic"
    )}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:15678")
    parser.add_argument("--workflow", default="tful5Cg4acuqsUTJ")
    args = parser.parse_args()
    url = f"{args.url.rstrip('/')}/api/v1/workflows/{args.workflow}"
    key = getpass.getpass("n8n API key: ")

    def call(method="GET", body=None, suffix=""):
        payload = json.dumps(body, ensure_ascii=False).encode("utf-8") if body else None
        request = Request(url + suffix, data=payload, method=method, headers={
            "X-N8N-API-KEY": key, "Content-Type": "application/json; charset=utf-8",
        })
        with urlopen(request, timeout=60) as response:
            return json.load(response)

    workflow = call()
    if not workflow.get("active") or workflow["versionId"] != workflow.get("activeVersionId"):
        raise SystemExit("Expected an active workflow with no unpublished draft.")
    backup = Path(f"NexusOps-before-python-comparison-{datetime.now():%Y%m%d-%H%M%S}.json")
    backup.write_text(json.dumps(workflow, ensure_ascii=False), encoding="utf-8")
    print(f"BACKUP={backup}")
    regressions = patch_acceptance_regressions(workflow)
    edits = patch(workflow)
    for name in ("Preplan Colloquial Skill Gaps", "Validate Plan", "Format Result"):
        edits[name] = regressions[name]["parameters"]
    if not edits:
        print("PYTHON_COMPARISON_ALREADY_ACTIVE")
        return
    for node in edits.values():
        subprocess.run(["node", "--check"], input=node["jsCode"].encode("utf-8"), check=True)
    body = {key: workflow[key] for key in ("name", "nodes", "connections", "staticData") if key in workflow}
    body["settings"] = {key: value for key, value in workflow.get("settings", {}).items()
                        if key in {"executionOrder", "saveManualExecutions", "saveDataErrorExecution",
                                   "saveDataSuccessExecution", "executionTimeout", "timezone",
                                   "callerPolicy", "errorWorkflow"}}
    if call()["versionId"] != workflow["versionId"]:
        raise SystemExit("Workflow changed during preflight.")
    call("PUT", body, "?publishIfActive=true")
    for _ in range(15):
        current = call()
        saved = {node["name"]: node["parameters"] for node in current["nodes"]}
        saved_nodes = {node["name"]: node for node in current["nodes"]}
        critic_keys = ("parameters", "onError", "retryOnFail", "maxTries", "waitBetweenTries")
        critic_saved = all(saved_nodes["Analysis Critic"].get(key) == regressions["Analysis Critic"].get(key)
                           for key in critic_keys)
        if critic_saved and current.get("active") and current["versionId"] == current.get("activeVersionId") and all(
            saved[name]["jsCode"] == node["jsCode"] for name, node in edits.items()
        ):
            print(f"PYTHON_COMPARISON_PUBLISHED={current['versionId']}")
            return
        time.sleep(2)
    raise SystemExit(f"Publication could not be verified. Backup: {backup}")


if __name__ == "__main__":
    main()
