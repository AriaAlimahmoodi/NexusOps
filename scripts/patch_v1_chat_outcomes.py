"""Prepare a local n8n editor candidate for the existing V1 workflow."""
import argparse
import json
from pathlib import Path
from uuid import uuid4


WORKFLOW_ID = "NE75N5tmkwbWNOsk"


def patch(workflow):
    if workflow.get("id") != WORKFLOW_ID:
        raise ValueError("Unexpected workflow ID.")
    nodes = {node["name"]: node for node in workflow["nodes"]}
    handoff = nodes["HTTP Request"]
    formatter = nodes["Edit Fields"]
    connections = workflow["connections"]
    if (handoff["parameters"].get("url") != "http://ui:8018/api/v1/chat/proposal"
            or connections["HTTP Request"]["main"] != [[edge("Edit Fields")]]):
        raise ValueError("Proposal handoff differs from the verified baseline.")
    x, y = formatter["position"]
    route = "Route V1 outcome"
    outputs = ["Verified answer", "Clarification", "Controlled error"]
    if set([route, *outputs]) & nodes.keys():
        raise ValueError("Outcome nodes already exist.")
    workflow["nodes"].append({
        "id": str(uuid4()), "name": route, "type": "n8n-nodes-base.switch",
        "typeVersion": 3.2, "position": [x, y],
        "parameters": {
            "rules": {"values": [
                {"conditions": {
                    "options": {"caseSensitive": True, "typeValidation": "strict", "version": 2},
                    "conditions": [{
                        "id": str(uuid4()), "leftValue": (
                            "={{ ['general', 'success', 'insufficient_data'].includes($json.status) ? 'needs_clarification' : ($json.status || '') }}"
                            if status == "needs_clarification" else "={{ $json.status || '' }}"
                        ),
                        "rightValue": status,
                        "operator": {"type": "string", "operation": "equals"},
                    }],
                    "combinator": "and",
                }}
                for status in ("verified", "needs_clarification")
            ]},
            "options": {"fallbackOutput": "extra"},
        },
    })
    for i, (name, value) in enumerate(zip(outputs, (
        "={{ $json.answer }}",
        "={{ $json.answer || 'Please clarify which dataset or quantity you mean.' }}",
        "NexusOps could not verify a result. Please try again or rephrase the request.",
    ))):
        workflow["nodes"].append({
            "id": str(uuid4()), "name": name, "type": "n8n-nodes-base.set",
            "typeVersion": 3.4, "position": [x + 240, y + 160 * (i - 1)],
            "parameters": {
                "assignments": {"assignments": [
                    {"id": str(uuid4()), "name": "output", "value": value, "type": "string"},
                ]},
                "includeOtherFields": i != 2,
            },
        })
    handoff["onError"] = "continueErrorOutput"
    connections["HTTP Request"]["main"] = [[edge(route)], [edge(outputs[2])]]
    connections[route] = [[edge(name)] for name in outputs]
    workflow["nodes"].remove(formatter)
    return workflow


def edge(name):
    return {"node": name, "type": "main", "index": 0}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    parser.add_argument("candidate", type=Path)
    args = parser.parse_args()
    value = json.loads(args.export.read_text(encoding="utf-8-sig"))
    workflow = value[0] if isinstance(value, list) and len(value) == 1 else value
    with args.candidate.open("x", encoding="utf-8") as output:
        json.dump(patch(workflow), output, ensure_ascii=False, indent=2)
