"""Add the operational MCP path to a private export of the active n8n workflow."""
import argparse
from copy import deepcopy
import json
from pathlib import Path
from uuid import uuid4

CHAIN = (
    "Split Plans", "Prepare MCP Session", "MCP Initialize", "MCP Parse Init", "Init OK?",
    "MCP Initialized Notify", "Validate Initialized Notification", "Initialized Notification OK?",
    "Build Tool Call", "MCP Call Tool", "MCP Parse Result",
)
PLAN = """
const p = $input.first().json;
const input = $("When chat message received").first().json;
const dataset = String(input.datasetId ?? "").trim();
return [{json: {...p, valid: true, plan: {tool: "answer_operational_chat",
  arguments: {question: p.question, dataset_id: dataset}}}}];
"""
DECODE = """
const r = $input.first().json;
const p = $("Prepare Input").first().json;
let result = null;
if (r.ok) {
  result = r.data?.result ?? r.data;
  if (typeof result === "string") {
    try { result = JSON.parse(result); } catch { result = null; }
  }
}
return [{json: {...p, unsupported: result?.status === "unsupported", result,
                traceId: p.traceId, executionId: String($execution.id)}}];
"""
REPLY = r"""
const {result, traceId, executionId} = $input.first().json;
const valid = result?.status === "success" && typeof result.answer === "string" &&
              result.evidence && result.dataset_id;
let output = valid ? result.answer : "پاسخ تحلیلی با شواهد معتبر در دسترس نیست.";
if (valid && result.evidence.metric === "demand_count" &&
    /فقط\s+(?:تعداد|عدد|رقم)/u.test($("Prepare Input").first().json.question)) {
  output = String(result.evidence.matched_postings);
}
return [{json: {output, traceId, executionId, successfulResults: valid ? 1 : 0,
  failedResults: valid ? 0 : 1, datasetId: result?.dataset_id,
  evidence: valid ? {...result.evidence, mcp_tool: "answer_operational_chat",
    mcp_trace_id: result.trace_id, dataset_id: result.dataset_id} : {status: "unavailable"}}}];
"""


def patch(workflow):
    nodes, edges = workflow["nodes"], workflow["connections"]
    by_name = {n["name"]: n for n in nodes}
    if "Operational Plan" in by_name:
        raise ValueError("Already patched")
    rename = {name: "Operational " + name for name in CHAIN}

    def wire(source, *outputs):
        edges[source] = {"main": [[{"node": node, "type": "main", "index": 0} for node in group]
                                  for group in outputs]}

    def code(name, js, position):
        nodes.append({"id": str(uuid4()), "name": name, "type": "n8n-nodes-base.code",
                      "typeVersion": 2, "position": position, "parameters": {"jsCode": js}})

    for original in CHAIN:
        clone = deepcopy(by_name[original])
        clone.update(name=rename[original], id=str(uuid4()),
                     position=[clone["position"][0], clone["position"][1] - 720])
        raw = json.dumps(clone["parameters"], ensure_ascii=False)
        for old, new in rename.items():
            raw = raw.replace("\\\"" + old + "\\\"", "\\\"" + new + "\\\"")
            raw = raw.replace("'" + old + "'", "'" + new + "'")
        clone["parameters"] = json.loads(raw)
        if original == "Build Tool Call":
            js = clone["parameters"]["jsCode"]
            clone["parameters"]["jsCode"] = js.replace('const allowed=[', 'const allowed=["answer_operational_chat",')
        nodes.append(clone)
        outputs = [[rename.get(e["node"], e["node"]) for e in group] for group in edges[original]["main"]]
        wire(clone["name"], *outputs)
    code("Operational Plan", PLAN, [300, -720])
    code("Operational Decode", DECODE, [2300, -720])
    code("Operational Reply", REPLY, [2700, -720])
    branch = deepcopy(by_name["Init OK?"])
    branch.update(id=str(uuid4()), name="Operational Unsupported?", position=[2500, -720])
    branch["parameters"]["conditions"]["conditions"][0].update(
        id=str(uuid4()), leftValue="={{$json.unsupported}}")
    nodes.append(branch)
    wire("Prepare Input", ["Operational Plan"])
    wire("Operational Plan", [rename["Split Plans"]])
    wire(rename["MCP Parse Result"], ["Operational Decode"])
    wire("Operational Decode", ["Operational Unsupported?"])
    wire("Operational Unsupported?", ["Domain Gate"], ["Operational Reply"])
    workflow.pop("versionId", None)
    workflow.pop("activeVersionId", None)
    workflow["active"] = False
    return workflow


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    workflows = json.loads(args.export.read_bytes())
    if len(workflows) != 1:
        raise ValueError("Expected one workflow")
    args.output.write_text(json.dumps([patch(workflows[0])], ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
