"""Build draft intake and publication nodes for isolated manual editor runs."""
import json
import sys
from uuid import uuid4


def build(credential):
    nodes, connections = [], {}

    def node(name, kind, version, x, y, parameters, **extra):
        nodes.append(dict(id=str(uuid4()), name=name, type=f"n8n-nodes-base.{kind}",
                          typeVersion=version, position=[x, y], parameters=parameters, **extra))
        return name

    def connect(left, right):
        connections[left] = {"main": [[{"node": right, "type": "main", "index": 0}]]}

    def http(name, route, x, y, options):
        return node(name, "httpRequest", 4.2, x, y, {
            "method": "POST", "url": f"http://ui:8018/api/gateway/{route}",
            "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
            "sendBody": True, **options,
        }, credentials={"httpHeaderAuth": credential})

    def json_body(expression):
        return {"specifyBody": "json", "jsonBody": expression}

    for offset, mode in enumerate(("File", "API", "Owner approval")):
        y = 700 + offset * 240
        start = node(f"{mode} — manual", "manualTrigger", 1, 0, y, {}) if mode == "File" else None
        values = (
            {"kind": "csv", "filename": "selection.csv", "content": "", "review": {}}
            if mode == "File" else
            {"url": "", "records_path": "", "review": {}} if mode == "API" else
            {"approved": False, "review_id": "", "artifact_digest": ""}
        )
        entry = node(f"{mode} — input", "set", 3.4, 240, y, {
            "mode": "raw", "jsonOutput": json.dumps(values), "options": {},
        })
        if start is not None:
            connect(start, entry)
        if mode == "Owner approval":
            # Missing approval deliberately sends an invalid body. The backend
            # is still authoritative for owner binding and digest validation.
            request = http("Publish approved review", "publish", 480, y, json_body(
                "={{ $json.approved === true ? "
                "{review_id: $json.review_id, artifact_digest: $json.artifact_digest} : {} }}"
            ))
            connect(entry, request)
            continue
        if mode == "File":
            request = http("Intake file content", "intake", 480, y, {
                "sendQuery": True, "queryParameters": {"parameters": [
                    {"name": "kind", "value": "={{ $json.kind }}"},
                    {"name": "filename", "value": "={{ $json.filename }}"},
                ]}, "contentType": "raw", "rawContentType": "application/octet-stream",
                "body": "={{ $json.content }}",
            })
        else:
            request = http("Intake allowed API source", "source", 480, y, json_body(
                "={{ {url: $json.url, records_path: $json.records_path} }}"
            ))
        connect(entry, request)
        review = http(f"{mode} — review only", "review", 720, y, json_body(
            "={{ {...$('"+entry+"').item.json.review, draft_id: $json.draft_id} }}"
        ))
        connect(request, review)
    return {"nodes": nodes, "connections": connections}


if __name__ == "__main__":
    print(json.dumps(build({"id": sys.argv[1], "name": sys.argv[2]}), ensure_ascii=False))
