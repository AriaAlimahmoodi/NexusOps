"""Add one response-contract adapter to a private n8n workflow export."""

from __future__ import annotations

import argparse
import json
import uuid
from pathlib import Path
from typing import Any


WORKFLOW_ID = "tful5Cg4acuqsUTJ"
RESPONSE_NODE = "Deliver Chat Response"
TERMINALS = (
    "Operational Reply",
    "Compose Final",
    "Format Conversational Reply",
    "Out of Scope Reply",
    "Error Reply",
)
CODE = '''const input = $input.first()?.json ?? {};
const output = typeof input.output === "string"
  ? input.output
  : typeof input.text === "string"
    ? input.text
    : "";
if (!output.trim()) throw new Error("Chat response is empty.");
return [{json: {...input, output, text: output}}];
'''


def edge_count(connections: dict[str, Any]) -> int:
    return sum(
        len(slot or [])
        for outputs in connections.values()
        for slots in outputs.values()
        for slot in slots
    )


def has_outgoing(connections: dict[str, Any], node_name: str) -> bool:
    return edge_count({node_name: connections.get(node_name, {})}) > 0


def patch(workflow: dict[str, Any]) -> dict[str, Any]:
    if workflow.get("id") != WORKFLOW_ID:
        raise ValueError(f"Unexpected workflow ID: {workflow.get('id')!r}")
    nodes = workflow.get("nodes")
    connections = workflow.get("connections")
    if not isinstance(nodes, list) or not isinstance(connections, dict):
        raise ValueError("Workflow nodes or connections are missing")
    names = {node.get("name") for node in nodes}
    if RESPONSE_NODE in names:
        raise ValueError("Response adapter already exists; refusing to patch twice")
    missing = set(TERMINALS) - names
    if missing:
        raise ValueError(f"Required terminal nodes missing: {sorted(missing)}")

    for name in TERMINALS:
        if has_outgoing(connections, name):
            raise ValueError(f"Terminal {name!r} unexpectedly has outgoing edges")

    before_nodes = len(nodes)
    before_edges = edge_count(connections)
    node_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f"nexusops:{WORKFLOW_ID}:{RESPONSE_NODE}:v1"))
    if any(node.get("id") == node_id for node in nodes):
        raise ValueError("Response adapter node ID already exists")
    ref = next(node for node in nodes if node.get("name") == "Operational Reply")
    position = ref.get("position", [0, 0])
    nodes.append({
        "parameters": {"mode": "runOnceForAllItems", "jsCode": CODE},
        "id": node_id,
        "name": RESPONSE_NODE,
        "type": "n8n-nodes-base.code",
        "typeVersion": 2,
        "position": [position[0] + 240, position[1]],
    })
    for name in TERMINALS:
        connections[name] = {"main": [[{"node": RESPONSE_NODE, "type": "main", "index": 0}]]}

    if len(nodes) != before_nodes + 1 or edge_count(connections) != before_edges + len(TERMINALS):
        raise ValueError("Unexpected graph change while adding response adapter")
    sinks = {
        node["name"] for node in nodes
        if not has_outgoing(connections, node["name"])
    }
    if sinks != {RESPONSE_NODE}:
        raise ValueError(f"Expected one terminal response node, found {sorted(sinks)}")
    workflow["nodes"] = nodes
    workflow["connections"] = connections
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
    output = [workflow] if wrapped else workflow
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Patched {workflow['id']}: {len(workflow['nodes'])} nodes; one terminal response node.")


if __name__ == "__main__":
    main()
