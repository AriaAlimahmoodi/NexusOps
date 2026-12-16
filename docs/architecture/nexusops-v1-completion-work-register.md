# NexusOps V1 Completion Work Register

Status: **ACTIVE — closure work started; no phase is closed by this register.**

Baseline: `nexusops-v1` at `1d66fc84bd0ec5bbb4185d85d4680590837f63e0` (the repository revision inspected for this register).

This register turns the owner-approved V1 completion plan into bounded work and explicit acceptance evidence. It does not replace phase protocols, change frozen requirements, authorize production activation, or turn a blocked runtime check into a pass. Existing indices, mappings, aliases, data, metric formulas, and accepted controller contracts are preserved.

## Operating rules

1. Reuse the current registries, `ModelGateway` and shared quota policy, typed Phase 3 access, Phase 5 formulas, Phase 6 retrieval/evidence contracts, Phase 7 analyst/critic contracts, and the MCP SDK already in use.
2. Use n8n for triggers, forms, routing, retries/error branches, approvals, notifications, and observable workflow execution. Keep authorization, semantic validation, dataset and field policy, calculations, provenance, read budgets, and owner isolation in the existing backend contracts.
3. Use a single authorized model path for analytical interpretation. A new n8n LLM node must not bypass the approved Groq `qwen/qwen3.8-27b` → Ollama `qwen3:8b` policy, quota/cooldown state, or canonical semantic contract.
4. Prefer n8n's built-in MCP Client node for a direct, typed workflow step if the installed n8n 2.45.6 node can authenticate to the deployed MCP Streamable HTTP endpoint and invoke the required tools. Do not confuse it with the MCP Client Tool sub-node, which is an AI Agent tool surface. Verify the pinned version and live protocol before removing the existing adapter.
5. Do not add a second planner, memory database, metric implementation, arbitrary Elasticsearch node, or parallel MCP schema. Do not broaden an incomplete request into a read.
6. Preserve historical evaluation reports and labels. Separate unit/fixture evidence, provider evidence, read-only live evidence, workflow execution evidence, and release acceptance.
7. Publish only bounded changes by normal fast-forward to `nexusops-v1`; do not include unrelated work. Obtain current remote HEAD before each publication.

## Connected V1 paths

### Chat and analytical request path

```mermaid
flowchart LR
  C[Chat Trigger] --> N[n8n understanding model]
  N --> A[Authenticated model adapter]
  A --> G[Shared ModelGateway and quota/failover]
  G --> N
  N --> H[POST /api/v1/chat/proposal]
  H --> V[Owner authentication, canonical schema validation, resolver and session]
  V --> M[Authorized typed MCP read/controller]
  M --> R[Retrieval, analysis and evidence validation]
  R --> O[Chat response]
```

The model adapter returns a proposal only. The proposal handoff accepts the original question, proposal JSON text, and optional session ID; it authenticates the owner from the existing Bearer credential. The backend validates the proposal with the same `ModelGateway` schema, then uses the existing `ConversationSession`, resolver, `SemanticExecution`, and evidence path without a second understanding inference. `session_id` is not authorization, and no owner identity is accepted from model output. Invalid proposals and omitted explicit constraints stop before analytical execution. `/api/v1/chat` remains backward compatible for callers that still use backend interpretation; n8n must not submit its proposal to that endpoint.

The current worktree implements `/api/v1/chat/proposal`, but the runtime has not loaded the adapter deployment, and the n8n encrypted OpenAI credential/model-node request has not been verified. This section documents the target contract, not live workflow acceptance.

### File intake and controlled publication path

```mermaid
flowchart LR
  U[Existing file-intake entry] --> I[Owned upload, parsing and integrity receipt]
  I --> Q[Validation, quality, provenance and source review]
  Q --> A[Owner approval bound to reviewed artifact]
  A --> P[Controlled publisher and publication receipt]
  P --> D[Approved dataset contract and Dataset Registry]
  D --> T[Typed AnalyticalAccess contract]
  T --> X[Authorized MCP read for later chat/analysis]
```

The owner confirms the existing file-intake path is complete. Repository inspection found the finalized-upload intake and authenticated review/publish paths; the DI.2 record documents scoped acquisition-engine closure and 167 Python plus 2 frontend test results, while DI.6 documents artifact-bound approval, idempotency/recovery, and its focused publication tests. Those records do not claim a live publication in this increment. A published alias alone does not grant analytical access: the dataset must have a fixed supported profile or a separately approved and active versioned contract, with verified storage alias, mapping, classification, field roles, and operations. `tools/dataset_registry.py` then exposes that contract to typed `AnalyticalAccess`; the existing MCP service exposes only authorized typed reads. Dynamic registration/discovery and live typed-access acceptance remain separately tracked under DI.7 and are not complete solely because upload works.

n8n orchestrates triggers, routing, retries, approvals, and visible status. Authorization, semantic validation, dataset and field policy, calculations, provenance, read budgets, publication decisions, and owner/session isolation remain in existing backend contracts. Raw uploaded content stays in the intake path and is not sent to the understanding model. File intake is not folded into synchronous chat.

## Closure matrix

| Workstream | Current evidence and status | Remaining bounded work | Primary owner | Dependencies | Exit evidence |
|---|---|---|---|---|---|
| Phase 4 — language, dialogue, memory and personality | **OPEN / NOT ACCEPTED.** The recovery baseline restores all A–N requirements (300 cases) to V1. Packages 2.1–2.3 document deterministic constraint protection, a shared operation contract, and rank handoff. Historical model scores are low and are not release acceptance. | Complete only unexecuted package obligations; capture failure stage for each miss; run the frozen A–N protocol with the approved hybrid route, frozen labels, and independent semantic review. Complete follow-up, persistent history, correction/deletion, multilingual, out-of-scope, response-quality, and personalization gates. | Backend and approved model path; n8n only for integration/evaluation orchestration | Current model settings and quota path; frozen protocol; Phase 6 evidence/session contracts | All frozen thresholds in `nexusops-v1-phase4-an-protocol.md`; all zero-tolerance security, identity, scope, deletion, and numeric-faithfulness cases pass; no blocked cases counted as passes; new evidence is linked to exact source revision |
| Phase 5 — computational engine | **COMPLETE** for the accepted 21 registered contracts and bounded limits, according to the engineering record and owner acceptance. | No redesign. Fix only a demonstrated regression against an accepted contract. | Existing typed controllers | Phase 3 read contracts | Preserve the accepted formulas, classification, source grain, bucket/read limits, and independent parity results |
| Phase 6 — retrieval and RAG | **PARTIAL.** Retrieval/context/evidence and retention code exist. The phase record identifies incomplete current-runtime, authenticated end-to-end grounded-answer, and independent quality evidence; later operational form checks do not prove the full RAG/analysis contract. | Reconcile the phase record with current owner evidence; run one revision-pinned authenticated request through current UI/backend → authorized retrieval → evidence packet → analysis/critic → final answer. Include source/classification/citation/numeric review and owner/session boundaries. | Backend retrieval and analysis; n8n for observable orchestration only | Phase 4 validated intent; Phase 7 claim contract; approved runtime revision | One reproducible source-to-answer trace with independently verified evidence, no unsupported claim, and successful owner/session isolation, plus the frozen Phase 6 acceptance matrix |
| Phase 7 — analysis | **PARTIAL.** Analyst/critic schemas and shared gateway routing exist. Historical runs show safe rejections and missed required insights; critic approval is not independent truth. | Finish approved-model analysis evaluation with independent labels; measure critic false acceptance/rejection and repair behavior; cover Persian and English, classification boundaries, complete insight coverage, and numeric grounding. Reuse the Phase 6 evidence packet. | Existing Phase 7 services and approved reasoning gateway | Phase 6 current evidence/context; approved Groq/Ollama policy | Frozen cases meet their specified gates under exact source revision; all high-risk claims independently reviewed; call, token, latency, fallback, and failure-stage records retained |
| Phase 8 — n8n automation and operational workflow | **OPEN / NOT ACCEPTED.** The canonical target is `NexusOps-V1-Workflow` (`NE75N5tmkwbWNOsk`), last observed as an unpublished draft with its existing Chat Trigger → `/api/v1/chat` → response path. Historical presentation-form results remain demo evidence only. | Keep the workflow inactive. After runtime adapter credentials and endpoint verification, back up the workflow and add the n8n model-node → `/api/v1/chat/proposal` path using the same owner-bound session. Preserve the existing chat path; do not send a model proposal to `/api/v1/chat`. Use standard nodes and keep workflow changes unpublished until acceptance. | n8n and backend | Adapter deployment and encrypted credential; Phase 4/6/7 stable contracts; Phase 9 MCP endpoint/auth | Revision-pinned workflow with encrypted credentials, single model interpretation, visible status/provenance, correct retry/error behavior, and live chat execution for accepted cases |
| Phase 9 — MCP architecture | **PARTIAL / NOT RECONSTRUCTED.** Current source already registers service-authenticated `nexusops_v1_read` and `nexusops_v1_controller` tools on the existing MCP server and uses the Python MCP SDK Streamable HTTP client for outbound calls. This is a working bounded interface, not proof that the planned V1 MCP deployment contract is complete. | Inventory every intended MCP caller/tool and the deployed source revision; choose one transport/auth contract; verify tool discovery, scoped authorization, TLS, request/response schema, error mapping, budget propagation, and runtime parity. Remove duplicated per-tool auth only if the SDK/server-level auth replacement passes equivalent security checks. | MCP/backend; n8n as standard MCP client when compatible | Phase 3/5/6/7 stable contracts; runtime service identity and certificate | Every enabled tool is discovered from the intended endpoint, rejects unauthenticated/invalid/oversized/protected requests before reads, preserves provenance and budgets, and matches current source in a live staging trace |
| File intake and controlled publication | **IMPLEMENTED / OWNER-CONFIRMED COMPLETE for the existing intake path.** DI.2 records scoped engine closure; DI.5/DI.6 record validation/provenance and controlled-publication work. No live upload or Elasticsearch publication was performed for this update. | Preserve the existing upload, source-integrity, review, approval, publication, idempotency, and recovery contracts. After publication, expose data to typed access only through an applicable fixed or explicitly approved active Dataset Registry contract. | Existing intake/UI and publication backend | Intake validation and approval; storage alias/mapping; Dataset Registry; typed `AnalyticalAccess` | Upload/review/publication records are preserved; only registered and authorized dataset contracts become analytically visible; runtime acceptance remains tied to DI.9 |
| DI.7 — new dataset registry integration | **OPEN as a separate ingestion integration gate.** Upload and controlled publication completion do not complete dynamic contract registration/discovery or live typed-access acceptance. | Complete pending dynamic contract registry integration using existing dataset and field registries. Verify version compatibility, classification, field roles, read access, and explicitly approved relationships without modifying existing indices or stored data. | Ingestion/backend; MCP exposes only after stable authorization; n8n orchestrates approved intake | Existing controlled publication; Phase 2 registry; Phase 3 typed reads; Phase 5 registered metrics only when explicitly supported | An unseen approved contract is discoverable and usable through authorized typed access; invalid target/field causes zero reads; schema evolution and mixed-source expected results are independently verified |

## Sequenced execution

### Gate 0 — establish a trustworthy baseline

- Record exact source commit, service/container revisions, n8n version, active workflow IDs, credential references (never values), and model/quota status.
- Reconcile the latest user-reported form executions with older Phase 6/7 runtime snapshots. Mark stale records as historical rather than current.
- Keep the presentation workflow's live deletion separate from deleting its Git export. Do not delete it from a mismatched or unverified runtime.

### Gate 1 — close accepted-core integration gaps

- Preserve Phase 5 contracts and formulas.
- Complete Phase 4 frozen model acceptance and Phase 6/7 evidence handoff with one current source revision and one existing hybrid gateway.
- Where a response fails, capture the proposal, parser disposition, resolver result, authorized plan, backend trace, and rendered answer in a sanitized case record. Rerun only cases whose input or relevant source changed.

#### Owner-bound count follow-up — 2026-12-16

The operational baseline at `205d3b64df770aca55816e5809ccafc50e5cb520` aligns UI and MCP. Workflow `NE75N5tmkwbWNOsk` execution 952 verified the 2024 count through the authenticated backend and HTTPS MCP route. That run covers a single analytical turn.

The authenticated `/api/v1/chat/proposal` regression now covers a verified count followed by a date refinement in the same n8n session. It checks that the original skill filter survives, the added period uses inclusive start and exclusive end, and a different owner receives HTTP 404 before any additional read. The fixture fails if the handoff invokes a provider. The focused proposal handoff, Phase 4 completion, and structured memory suite passed 28 tests with zero failures or skips.

Gate 1 remains open. This test supplies the structured continuation proposal directly. Live n8n generation of that proposal, the frozen A–N thresholds, and the authenticated Phase 6/7 evidence-to-answer check still require acceptance evidence.

### Gate 2 — stabilize the MCP boundary

- Reuse the registered V1 tools and SDK; compare the deployed MCP source to Git.
- Prove dedicated service identity, TLS, `tools/list`, tool-call authorization, typed schema, budget, provenance, error, and oversized-request behavior.
- Test n8n's built-in standalone MCP Client node against the actual 2.45.6 runtime and current Streamable HTTP endpoint before changing the workflow. Its official documentation describes calling selected MCP tools as normal workflow steps and supports Bearer credentials; this documentation alone is not runtime compatibility evidence.

### Gate 3 — build the release workflow and finish DI.7

- Build one intended V1 workflow on standard n8n nodes, with explicit branches for natural language, structured reads, metrics/relationships, retrieval/analysis, and typed error/clarification results.
- Keep protected authorization and semantic execution in the backend/MCP contracts. Do not let an n8n prompt directly select arbitrary indices or bypass registered contracts.
- Integrate new datasets only through DI.7's existing registry and typed-access acceptance.

### Gate 4 — release rehearsal

- Run frozen Phase 4, Phase 6, Phase 7, DI.7, and operational workflow acceptance on a single immutable source/runtime revision.
- Independently verify expected values against Elasticsearch without mutating data, aliases, mappings, or templates.
- Verify fallback and rate-limit behavior without overriding shared cooldown. Publish a release report with passed, failed, blocked, and unrun denominators.
- Close V1 only when all required gates pass. Otherwise list each remaining item as a concrete blocker; do not silently defer it to V1.1.

## First execution result

The repository-side audit is complete at the baseline revision above. The existing MCP SDK server and outbound Streamable HTTP client are present, so there is no evidence-based need to replace them with a second implementation. The n8n official documentation describes a built-in MCP Client node for ordinary workflow steps and a separate MCP Client Tool sub-node for AI Agent tools; live 2.45.6 compatibility is still unverified. The live presentation-workflow deletion is blocked because this execution environment cannot connect to the user's `127.0.0.1:15678` instance. No runtime, workflow, model, or Elasticsearch mutation was performed in this increment.

## Fresh runtime revalidation — 2026-12-14

The checkout was fast-forwarded from `1d66fc84bd0ec5bbb4185d85d4680590837f63e0` to `54daea055e9e8e6d122c896f356befcee142e2d6`; `origin/nexusops-v1` matched that HEAD at inspection. Existing modified and untracked workspace changes were preserved.

The signed-in n8n inventory contained exactly two workflows. ID `4LrG7V023b4xNeHH` is named `NexusOps-V1-Workflow`, is marked `Published`, and contains the existing Chat, typed MCP, controller, and Form branches. There was no separate empty workflow with that name. After review, the owner chose to keep this exact workflow. It was not deleted, unpublished, edited, or executed; no other workflow changed. The prior presentation-flow deletion instruction therefore does not apply to a separate live workflow in this runtime.

The existing runtime inventory reported n8n `2.45.6`, healthy; the UI image is tagged and revision-labeled `cfd6c02b7bb249c5f24611cb4489636d0875b4b6`; the MCP image tag is `v1-demo-controllers-4a07f701`, while its image revision label is also `cfd6c02b7bb249c5f24611cb4489636d0875b4b6`. Elasticsearch is `9.5.5`; all three existing nodes reported `unhealthy`. No Elasticsearch query was issued in this revalidation.

Runtime source fingerprints confirm a mixed deployment. The UI image contains `tools/agent/conversation_session.py` matching the checkout fingerprint but its `tools/persian_ui/app.py` and `tools/agent/v1_mcp_access.py` differ; `tools/agent/v1_controller_mcp.py` is absent from the UI image. The MCP container's `server.py`, `v1_controller_mcp.py`, `analytical_access.py`, and `metric_registry.py` match the checkout fingerprints, while its `v1_mcp_access.py` differs. These results do not establish a single revision-pinned UI-to-MCP path. No rebuild or deployment was performed.

The UI runtime has `NEXUSOPS_V1_UI_ENABLED=1`, Groq `qwen/qwen3.8-27b`, Ollama fallback `qwen3:8b`, and a configured Groq credential (availability only). Its `NEXUSOPS_V1_MCP_URL` is empty and its `NEXUSOPS_V1_MCP_SERVICE_TOKEN` is absent, so the UI composition uses its existing direct `AnalyticalAccess` path. The MCP container's dedicated service token is configured. The shared Groq checkpoint showed no current cooldown; the last headers recorded an 8,000-token rate limit, 4,464 remaining tokens, and a 26.52-second token reset. These are provider headers, not a daily quota guarantee.

The installed `@n8n/n8n-nodes-langchain` package is version `2.45.5`. Its MCP Client node is installed and its node code includes the `httpStream` transport and bearer-auth support. Current n8n documentation distinguishes this regular workflow-step client from the MCP Client Tool AI-agent sub-node; the latter documents SSE. This establishes package-level compatibility signals only: no MCP Client tool discovery or execution was performed against the live endpoint. The current workflow still exposes the existing HTTP/JSON-RPC MCP nodes.

The only attempted provider continuation was `python -B scripts/run_phase4_package24_live.py --arm groq_standard --resume`. It produced no case result or HTTP status and was stopped after the runtime worker remained in an uninterruptible network wait. The shared quota checkpoint and existing `groq_standard.json` remained unchanged; the worker was confirmed stopped. This attempt is blocked/unverified, not a semantic result. The preserved arm artifact still records 4/12 completed and one 429 case, with seven cases lacking rows. Of those seven, `metric` was attempted but returned no status (blocked/unverified); the other six were not attempted. No tests were run in this revalidation. Phase 4, 6, 7, 8, 9, and DI.7 remain open/partial as defined by their acceptance protocols; Phase 5 remains accepted and unchanged.

## Proposal handoff implementation — 2026-12-15

The authenticated `POST /api/v1/chat/proposal` request accepts `{question, proposal, session_id}`; the proposal is bounded JSON text from the n8n model node. The owner is derived only from the existing Bearer credential. `ModelGateway.classify_proposal()` feeds the input through the same schema/parser as normal classification, then existing source-span and material-constraint checks, resolver, session, and `SemanticExecution` run. Proposal validation bypasses provider inference, failover, cooldown checks, and quota observations; provider errors and cooldown behavior remain covered by the existing `/api/v1/chat` path. Invalid, unsupported, unregistered, protected, or constraint-dropping proposals do not reach the analytical reader. No new planner or execution engine was added.

The final focused regression selection comprised `test_v1_proposal_handoff.py`, `test_v1_n8n_model_gateway.py`, `test_phase4_completion.py`, `test_phase4_model_failover.py`, `test_phase4_opt_in_integration.py`, `test_phase4_conversation.py`, `test_phase4_structured_memory.py`, `test_phase4_transcript.py`, `test_conversation_session.py`, and `test_semantic_execution.py`: **125 passed, 0 failed, 0 skipped**. These fixture tests used an in-memory analytical reader and an inline static-registry override; they do not establish live model, MCP, n8n, or Elasticsearch acceptance. One earlier test attempt lacked that registry override and invoked the existing read-only dynamic-contract listing; its connection outcome was not captured and it is excluded from acceptance evidence. No Elasticsearch write or analytical query was performed.

Live n8n integration remains pending: the running UI has not loaded this adapter, its dedicated adapter token is absent, and no encrypted OpenAI credential/model-node request has been verified. Workflow `NE75N5tmkwbWNOsk` was not edited, activated, or published. The scope of this increment does not change Phase 5, ingestion implementation, or DI.7 status.

## References

- [Phase 4 recovery baseline](nexusops-v1-phase4-reopening.md) and [frozen A–N protocol](nexusops-v1-phase4-an-protocol.md)
- [Phase 5 computational engine](nexusops-v1-phase5-computational-engine.md)
- [Phase 6 retrieval/RAG](nexusops-v1-phase6-retrieval-rag.md)
- [Phase 7A foundation](nexusops-v1-phase7a-analysis-foundation.md) and [Phase 7B evaluation](nexusops-v1-phase7b-model-evaluation.md)
- [Operational demo verification](../../reports/operational-demo/chat-verification.md)
- [n8n MCP Client node](https://docs.n8n.io/integrations/builtin/core-nodes/n8n-nodes-langchain.mcpClient/)
- [n8n MCP Client Tool node](https://docs.n8n.io/integrations/builtin/cluster-nodes/sub-nodes/n8n-nodes-langchain.toolmcp/)
