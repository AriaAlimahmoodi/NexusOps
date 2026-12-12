# NexusOps V1 Phase 4 Semantic Recovery

Status: **PARTIAL — semantic smoke gate failed; do not run the full v6 benchmark or begin Phase 5.**

Branch `nexusops-v1`, starting commit `b6ed98e35d7dcaefeab19a4a195ff9a6a2d5bd99`.

## Root cause established from live output

The v5 report's stage counters were accurate but insufficient to diagnose the payload. The v5 prompt and output-contract rewrite changed more than the output mode. The local provider had been switched from Ollama's schema parameter to JSON-only mode, while the prompt still described a separate `goals` array and a top-level `intents` array. The live model resolved this conflict by placing goal objects inside `intents`, omitting `goals`, and often emitting object-valued `filters`, invented source spans, and irrelevant projections. This directly explains both `slot_intents` and `top_level_keys` failures; removing native schema enforcement was a contributing structural cause, not the only change.

The following bounded, synthetic probes used installed Ollama `qwen3:8b`, its real `/api/chat` runtime, the v5 contract and the same v5 gateway. Raw response bodies were inspected only for these synthetic requests; hashes, structure, and token counts are retained here. No user or production conversation was captured.

| Probe | Stage | Actual shape | Prompt/completion tokens | Response SHA-256 |
|---|---|---|---:|---|
| English synthetic posting count with SQL exclusion | `slot_intents` | Required top-level keys existed, but `intents` held one goal object; no `goals` key. The filter was an object rather than an array. Its evidence was only `SQL`, omitting the exclusion phrase. | 3199 / 192 | `aa32cda9ef11cc7cf04c9eea1f5b0ebca2d3cb98de7190d45a95a915787b5f7a` |
| Persian synthetic posting group | `slot_intents` | `intents` held a goal object; no `goals` key. It added a country filter and a broad list projection to a grouping request. | 3221 / 293 | `7b4cec2972f3c031854e3f6bfc27bdb41e9ccfd00b650354574b99a6fea4a088` |
| Mixed-language historical peak-year metric | `slot_intents` | `intents` held a goal object; no `goals` key. The goal span and date span were invented `peak_year` labels, with an unrelated data-classification filter. | 3212 / 206 | `e9a27a5f9500307ff8a7eadf12fc84f907d48d85b4852fd54d72c9234d47d488` |

The historical reports remain immutable. The v5 primary file records 21 cases: 12 `slot_intents`, 7 `top_level_keys`, 1 `slot_constraints`, and 1 `slot_metrics`; 20 reached Ollama and one Groq response was rejected, with a separate Groq cooldown attempt in the routing history. The separate v5 controls file records 9/9 rejected (4 `slot_intents`, 5 `top_level_keys`), all on Ollama. Combined, this is 30/30 failed, consistent with the user's reported totals. Historical v4 remains 6/30 exact primary cases; its controls file has 1 ready and 8 requiring clarification. The combined PowerShell exports decode as UTF-8-with-BOM JSON wrappers (`controls.value`, `live.value`) and contain only two records per section; they were not treated as complete benchmarks or used to interpret Persian text.

## Contract changes and observed effects

### v6 diagnostic contract

The first repair restored provider-specific JSON Schema output: Ollama received its supported JSON Schema through `/api/chat` `format`; Groq was configured for strict JSON Schema. This corrected structure in six actual Ollama diagnostic requests, but requiring every nullable goal slot caused the model to invent defaults, unsupported relationships, dates, filters, and projections. Structural validity was 6/6; none of those six requests met the semantic smoke gate. This failed experiment is not an acceptance result and is not mixed into any benchmark.

### Current v7 contract

The provider wire shape now has one analytical representation: ordered `goals`, separate `dialogue_acts`, and `reply`. The gateway derives legacy `Classification` intents, entities, constraints, periods, metrics, and relationships from the validated goals. Ollama uses native schema-constrained output with optional goal properties. Groq uses the same JSON Schema in documented best-effort mode because Groq strict mode requires every property to be required; forcing nullable copies under strict mode was the v6 failure. The selected Groq model advertises strict support, but live Groq compatibility cannot be established from this checkout because `NEXUSOPS_V1_UNDERSTANDING_PROVIDER` and model configuration are absent.

The local v7 smoke was six independent Persian, English, and mixed-language requests across count, negation/period, grouping, retrieval, multi-goal, and historical metric types. The sanitized proposals and resolver diagnostics are in [v7 smoke evidence](../../reports/phase4-hybrid/nexusops-v1-phase4a-v7-smoke.json). All six parsed structurally. **Zero of six complete requests passed semantic validation.** One subgoal in the two-goal request was ready; the remaining six subgoals were rejected. Observed defects included:

- Count intent paired with `select`, rejected as `incompatible_intent_operation`.
- Grouping without group keys and with an incompatible projection, rejected by the read contract.
- A retrieval request classified as `forecast`, rejected as an incompatible operation.
- A registered `peak_year` metric with a goal span not found in the user's text, rejected as `invalid_source_scope`.
- A multi-goal request where the grouping goal was incorrectly labelled `count`.

No expectation changes or benchmark-specific runtime rules were introduced. The new intent/operation compatibility check prevents a count or forecast mismatch from becoming an executable read. The Phase 3 read validator continues to reject invalid keys, projections, filters, periods, and limits.

## Provider capability evidence

Official provider documentation was checked on 2026-12-13. Ollama documents JSON Schema in `/api/chat`'s `format` field, distinct from JSON-only mode. Groq documents strict constrained output for `qwen/qwen3.8-27b`, and requires every schema property to be required in strict mode; best-effort JSON Schema permits optional properties. See [Ollama API structured outputs](https://github.com/ollama/ollama/blob/main/docs/api.md#structured-outputs) and [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs).

The live Ollama inventory reports `qwen3:8b`, digest `500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41`. The installed API is reachable. The runtime confirms schema-constrained structural compatibility; it does not establish semantic accuracy.

## Verification

- Phase 4 selection, contract, failover, semantic execution, identity, memory, conversation, opt-in integration, transcript, and acceptance-fixture regression: **163 passed, 0 failed, 0 skipped**. One pytest cache warning arose from an existing cache path; test collection and execution completed using workspace-local basetemp.
- Provider request-shape checks verify the Ollama JSON Schema payload, Groq JSON Schema payload, and derivation of compatibility metadata from goals. These are controlled contract tests, not live Groq evidence.
- Live v7 smoke: **6/6 structurally parsed; 0/6 full semantic requests passed; 1/7 subgoals was ready**. Details are in the linked sanitized proposal file.
- The 30-case hybrid v6/v7 benchmark was **not run** because the mandatory smoke gate failed. The 300-scenario A–N suite remains at the previously recorded 125/300 controlled/deterministic cases; 175 cases remain unmeasured. Historical 229-test regression does not imply live inference compatibility.
- The first broad regression attempt found a Windows CRLF checkout mismatch against the frozen A–N fixture's LF SHA-256. The fixture content and expected digest were preserved; the loader now canonicalizes line endings before hashing and loading. The regression rerun passed, including the fixture-freeze assertion.
- Read-only Docker/MCP/Elasticsearch and staged UI/n8n network verification could not run: this process is denied access to the Docker engine pipe. No Groq credential is configured. No service, workflow, alias, mapping, data, or infrastructure was changed.

## Remaining work and blockers

Do not continue to the full 30-case semantic benchmark until a newly labelled smoke passes all six independent requests through the actual selected hybrid chatbot, including canonicalization and live grounding. The present local model still misclassifies ordinary requests despite valid schema output. The model-to-validator contract needs further general, evidence-led work; do not restore the incompatible v6 forced-null schema or count schema compliance as semantic acceptance.

After the smoke gate: verify Groq strict-schema compatibility and automatic fallback/restoration with the approved credentials and existing quota checkpoint; run the unchanged frozen 21 primary and 9 controls under a separately named compatible v6+ checkpoint; complete the remaining A–N cases; then verify read-only Phase 2/3 contracts and actual staged UI–n8n–MCP/Elasticsearch routing with a synthetic owner. No deployment, production route activation, data modification, or Phase 5 work is authorized or performed here.
