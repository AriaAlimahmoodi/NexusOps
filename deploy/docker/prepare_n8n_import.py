"""Prepare the reviewed workflow for an isolated local n8n instance."""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = Path(__file__).with_name("generated")
WORKFLOW = ROOT / "workflows" / "nexusops-agentic-workflow.json"
CREDENTIAL_ID = "NexusOpsOllamaHost"


def main():
    workflow = json.loads(WORKFLOW.read_text(encoding="utf-8-sig"))
    workflow["active"] = False
    workflow.pop("pinData", None)
    for node in workflow["nodes"]:
        params = node["parameters"]
        if params.get("url") == "http://127.0.0.1:8001/mcp":
            params["url"] = "http://mcp:8001/mcp"
        credentials = node.get("credentials", {})
        if "ollamaApi" in credentials:
            credentials["ollamaApi"] = {"id": CREDENTIAL_ID, "name": "NexusOps host Ollama"}

    OUTPUT.mkdir(exist_ok=True)
    (OUTPUT / "workflow.json").write_text(json.dumps([workflow], ensure_ascii=False), encoding="utf-8")
    (OUTPUT / "credentials.json").write_text(json.dumps([{
        "id": CREDENTIAL_ID,
        "name": "NexusOps host Ollama",
        "type": "ollamaApi",
        "data": {"baseUrl": "http://host.docker.internal:11434"},
    }]), encoding="utf-8")


if __name__ == "__main__":
    main()
