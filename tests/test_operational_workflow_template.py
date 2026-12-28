import json
from pathlib import Path


WORKFLOW = Path(__file__).resolve().parents[1] / "workflows" / "nexusops-agentic-workflow.json"


def test_operational_chat_template_graph():
    workflow = json.loads(WORKFLOW.read_text(encoding="utf-8"))
    nodes = {node["name"]: node for node in workflow["nodes"]}
    assert len(nodes) == len(workflow["nodes"])
    assert nodes["When chat message received"]["type"].endswith(".chatTrigger")
    for source, outputs in workflow["connections"].items():
        assert source in nodes
        for branches in outputs.values():
            for branch in branches:
                for connection in branch:
                    assert connection["node"] in nodes


def test_operational_chat_template_service_bindings():
    workflow = json.loads(WORKFLOW.read_text(encoding="utf-8"))
    nodes = {node["name"]: node for node in workflow["nodes"]}
    assert "webhookId" not in nodes["When chat message received"]
    for name in ("Groq Planner Model", "Groq Chat Model", "Groq Analysis Critic Model"):
        assert nodes[name]["type"].endswith(".lmChatGroq")
        assert not nodes[name].get("credentials")
    for prefix in ("", "Operational "):
        for action in ("MCP Initialize", "MCP Initialized Notify", "MCP Call Tool"):
            parameters = nodes[prefix + action]["parameters"]
            assert parameters["url"] == "http://mcp:8001/mcp"
            assert parameters["method"] == "POST"
