import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { spawnSync } from "node:child_process";
import vm from "node:vm";

function frontend(fetch) {
  const elements = new Map();
  let generated = 0;
  function element(id) {
    if (!elements.has(id)) {
      const handlers = {};
      const button = {};
      const item = {
        handlers, dataset: {}, value: "", hidden: true, disabled: false, children: [],
        addEventListener: (event, fn) => { handlers[event] = fn; },
        querySelector: () => button,
        querySelectorAll: () => [],
        replaceChildren(...children) { this.children = children; },
        append(...children) { this.children.push(...children); },
        setAttribute() {},
        removeAttribute() {},
      };
      elements.set(id, item);
    }
    return elements.get(id);
  }

  vm.runInNewContext(readFileSync("tools/persian_ui/static/app.js", "utf8"), {
    crypto: { randomUUID: () => "fixture-session" },
    document: { getElementById: element, createElement: (tag) => {
      const item = element("generated-" + (++generated));
      item.tagName = tag;
      return item;
    } },
    URLSearchParams,
    fetch,
  });
  const submit = (form) => element(form).handlers.submit({ preventDefault() {} });
  return { element, submit };
}

test("gateway forms use the session owner and discard results after identity changes", async () => {
  const requests = [];
  let respond;
  const response = (data, ok = true) => ({ ok, json: async () => data });
  const { element, submit } = frontend(async (url, options) => {
    if (!url.startsWith("/api/gateway/") || url.endsWith("/api-hosts")) return response({});
    requests.push({ url, options });
    return respond();
  });
  element("intake-tab").onclick();
  assert.equal(element("owner-credential").hidden, false);
  element("kind").value = "api";
  await submit("intake-form");
  assert.equal(requests.length, 0);
  assert.match(element("intake-status").textContent, /توکن/);

  const token = element("v1-chat-token");
  function switchOwner(value) {
    token.value = value;
    token.handlers.input();
  }
  switchOwner("invalid-fixture");
  respond = () => response({ detail: "Unauthorized" }, false);
  await submit("intake-form");
  assert.equal(element("intake-status").textContent, "Unauthorized");

  switchOwner("owner-a");
  respond = () => response({ draft_id: "draft-a", sample: [{ field: "a" }], semantic_mapping_available: true });
  await submit("intake-form");
  assert.equal(element("mapping-form").hidden, false);
  assert.equal(element("semantic-map").hidden, false);
  respond = () => response({ dataset_id: "course_skill_evidence", fields: [{
    source_field: "skill_label", source_type: "string", candidates: [{
      dataset_id: "course_skill_evidence", target_field: "skill_id", relation: "synonym",
      origin: "v1_model_gateway", direct_projection_eligible: true,
      requires_human_review: true, automatically_accepted: false,
    }],
  }] });
  await element("semantic-map").onclick();
  const select = element("semantic-candidates").children[0].children[1];
  select.value = "skill_id";
  select.handlers.change();
  respond = () => response({ review_id: "review-a", artifact_digest: "a".repeat(64) });
  await submit("mapping-form");
  assert.equal(element("publish-form").hidden, false);
  assert.equal(JSON.parse(requests.at(-1).options.body).draft_id, "draft-a");
  assert.deepEqual(JSON.parse(requests.at(-1).options.body).field_mapping, { skill_label: "skill_id" });

  let complete;
  respond = () => new Promise((resolve) => { complete = resolve; });
  element("approved").checked = true;
  const publishing = submit("publish-form");
  assert.equal(JSON.parse(requests.at(-1).options.body).review_id, "review-a");
  assert.equal(JSON.parse(requests.at(-1).options.body).artifact_digest, "a".repeat(64));
  assert.deepEqual(requests.slice(1, 5).map(({ options }) => options.headers.Authorization),
    ["Bearer owner-a", "Bearer owner-a", "Bearer owner-a", "Bearer owner-a"]);
  switchOwner("owner-b");
  complete(response({ dataset_type: "old-owner" }));
  await publishing;
  assert.equal(element("publish-form").hidden, true);
  assert.equal(element("mapping-form").hidden, true);
  assert.equal(element("raw-json").textContent, "");
  assert.equal(element("dataset").value, "");

  element("kind").value = "csv";
  element("file").files = [{ name: "tiny.csv" }];
  respond = () => response({ draft_id: "draft-b" });
  await submit("intake-form");
  assert.match(requests.at(-1).url, /^\/api\/gateway\/intake\?/);
  assert.equal(requests.at(-1).options.headers.Authorization, "Bearer owner-b");
  assert.equal(requests.at(-1).options.headers["Content-Type"], "application/octet-stream");
});

test("the frontend upload request authenticates against the real ASGI route", async () => {
  const { element, submit } = frontend(async (url, options) => {
    if (!options?.body) return { ok: true, json: async () => ({}) };
    const result = spawnSync(process.env.PYTHON || "python", ["-c", `
import json
import os
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient
from tools.persian_ui.app import create_app

req = json.load(sys.stdin)
with tempfile.TemporaryDirectory(dir=Path.cwd()) as temp:
    os.environ["NEXUSOPS_UI_STATE_FILE"] = str(Path(temp) / "state.sqlite")
    app = create_app(lambda: None)
    with patch("secrets.token_urlsafe", return_value="frontend-fixture-owner-session-test-token-000"):
        app.state.intake_owners.provision()
    with TestClient(app) as client:
        response = client.post(req["url"], headers=req["headers"], content=req["body"].encode())
        print(json.dumps({"ok": response.is_success, "data": response.json()}))
`], { input: JSON.stringify({ url, headers: options.headers, body: options.body.content }),
      encoding: "utf8" });
    assert.equal(result.status, 0, result.stderr);
    const reply = JSON.parse(result.stdout);
    return { ok: reply.ok, json: async () => reply.data };
  });
  element("intake-tab").onclick();
  element("kind").value = "csv";
  element("file").files = [{ name: "test.csv", content: "subject,value\nalpha,1\n" }];
  element("v1-chat-token").value = "frontend-fixture-owner-session-test-token-000";
  await submit("intake-form");
  assert.equal(element("mapping-form").hidden, false, element("intake-status").textContent);
  assert.match(element("raw-json").textContent, /alpha/);
});
