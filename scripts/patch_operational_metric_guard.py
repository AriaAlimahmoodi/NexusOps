"""Guard a generic row-count result from answering an unsupported average request."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


WORKFLOW_ID = "tful5Cg4acuqsUTJ"
ADAPTER_NODE = "Deliver Chat Response"
REPLY_NODE = "Operational Reply"
ANCHOR = "const valid = result?.status === \"success\""
GUARD = """const requestQuestion = String($("Prepare Input").first()?.json?.question ?? "");
const actualMetric = result?.evidence?.metric ?? "row_count";
if (result?.status === "success" &&
    result?.evidence?.row_count != null &&
    (!result?.evidence?.metric || result.evidence.metric === "row_count") &&
    /میانگین|متوسط|average|mean/iu.test(requestQuestion)) {
  const output = "\u0628\u0631\u0627\u06cc \u062f\u0631\u062e\u0648\u0627\u0633\u062a \u0645\u06cc\u0627\u0646\u06af\u06cc\u0646\u060c \u062f\u0627\u062f\u0647\u0654 \u0639\u062f\u062f\u06cc \u0645\u0639\u062a\u0628\u0631 \u0628\u0647 \u062f\u0633\u062a \u0646\u06cc\u0627\u0645\u062f\u061b \u0639\u062f\u062f \u06a9\u0644 \u0622\u06af\u0647\u06cc\u200c\u0647\u0627 \u062c\u0627\u06cc\u06af\u0632\u06cc\u0646 \u0627\u06cc\u0646 \u0645\u0639\u06cc\u0627\u0631 \u0646\u06cc\u0633\u062a.";
  return [{json: {output, traceId, executionId, successfulResults: 0,
    failedResults: 1, datasetId: result.dataset_id,
    evidence: {...result.evidence, status: "unsupported_metric_mismatch",
      requested_metric: "average", actual_metric: actualMetric,
      mcp_tool: "answer_operational_chat", mcp_trace_id: result.trace_id,
      dataset_id: result.dataset_id}}}];
}
"""


def patch(workflow: dict[str, Any]) -> dict[str, Any]:
    if workflow.get("id") != WORKFLOW_ID:
        raise ValueError(f"Unexpected workflow ID: {workflow.get('id')!r}")
    nodes = workflow.get("nodes")
    connections = workflow.get("connections")
    if not isinstance(nodes, list) or not isinstance(connections, dict):
        raise ValueError("Workflow nodes or connections are missing")
    if not any(node.get("name") == ADAPTER_NODE for node in nodes):
        raise ValueError("Unified response adapter is missing")
    replies = [node for node in nodes if node.get("name") == REPLY_NODE]
    if len(replies) != 1:
        raise ValueError("Expected exactly one operational reply node")
    code = replies[0].get("parameters", {}).get("jsCode", "")
    if code.count(ANCHOR) != 1:
        raise ValueError("Operational reply code does not match the reviewed anchor")
    if "unsupported_metric_mismatch" in code:
        start = code.find('const requestQuestion = String($("Prepare Input")')
        end = code.find(ANCHOR, start)
        if start < 0 or end < 0 or code.find('const requestQuestion = String($("Prepare Input")', start + 1) >= 0:
            raise ValueError("Existing metric guard does not match the reviewed shape")
        code = code[:start] + GUARD + code[end:]
    else:
        code = code.replace(ANCHOR, GUARD + ANCHOR, 1)
    replies[0]["parameters"]["jsCode"] = code
    if len(nodes) != 55:
        raise ValueError("Unexpected node count; refusing to patch a different graph")
    return workflow


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    document = json.loads(args.input.read_text(encoding="utf-8"))
    if isinstance(document, list):
        if len(document) != 1 or not isinstance(document[0], dict):
            raise ValueError("Expected an export containing exactly one workflow")
        workflow = document[0]
        wrapped = True
    elif isinstance(document, dict):
        workflow = document
        wrapped = False
    else:
        raise ValueError("Unsupported workflow export shape")
    patch(workflow)
    args.output.write_text(
        json.dumps([workflow] if wrapped else workflow, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print("Added the requested-average versus generic-row-count guard.")


if __name__ == "__main__":
    main()
