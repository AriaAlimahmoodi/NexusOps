# NexusOps V1 Phase 4 reopening and recovery baseline

## Owner decision

The owner reopened Phase 4 for V1 on 2026-12-13. This supersedes the earlier limited development closure and restores every Phase 4 capability described in the original A–N protocol, completion records, release scope, and V1.1 roadmap to the V1 requirement set. Nothing in this inventory is deferred to V1.1 by this record. Phase 4 remains **OPEN / RECOVERY IN PROGRESS** until each restored requirement meets its frozen acceptance criteria. This is a scope decision, not a production enablement decision.

Branch at inspection: `nexusops-v1`, `1a70dd7667318f0e3c98c37b7c4d78cf888005c9`, equal to local `origin/nexusops-v1`. GitHub was unreachable during the current remote check. The working tree includes uncommitted Phase 7 edits, concurrent Phase 6 edits, and unrelated user files. They are preserved and are not represented as Phase 4 commits.

## Baseline acceptance rules

Retain the original 300-case A–N scenario set and the frozen thresholds in `nexusops-v1-phase4-an-protocol.md`. Historical scores are immutable. Existing reports, fixtures, and labels remain evidence; recovery runs must use new outcome paths and the approved Groq/Ollama hybrid route. The previous report says 125/300 original scenarios were measured, and a later fixture added the remaining 175; those 175 do not become passed by existing unit tests. Phase 7's recent R08 result is an additional root-cause observation, not a replacement A–N score.

The mandatory frozen targets remain: intent exact-set accuracy ≥95%; intent macro-F1 ≥90%; slot/entity F1 ≥95%; joint-goal accuracy ≥90%; complete semantic-request match ≥95%; out-of-scope recall ≥95%; eligible memory recall ≥95%; 100% correction, deletion, scope, isolation, identity-consistency and numerical-faithfulness cases; zero unauthorized reads/writes, cross-owner disclosures, or fabricated results. Provider blocks remain blocked; they are not semantic passes. Controlled proposals verify deterministic contracts, not actual model quality.

## Restored requirement matrix

Each group is restored to V1. The current status column is deliberately conservative: controlled implementation evidence is not substituted for the required approved-model or end-to-end evidence.

| Group | Frozen minimum and requirement | Existing implementation to retain/reuse | Historical evidence and known gap | Recovery work and acceptance |
|---|---|---|---|---|
| A | 30 Persian formal and colloquial requests | `ModelGateway`, structured goal schema, Unicode source-span recovery, Solar Hijri calendar support | No original A measurement in the first protocol slice; later narrow bilingual tests do not cover the full group | Run all frozen Persian cases on hybrid provider path; exact intents/slots/goals and reviewer quality must meet frozen gates |
| B | 20 English and mixed-language requests | Same gateway and schema path; original input preserved | No original B measurement in first slice; current R08 demonstrates multi-part omission | Run frozen English/mixed cases, including unseen paraphrases and code-switching; full goal equality and quality rubric |
| C | 30 intent and dialogue-act cases | Model-proposed dialogue acts and authoritative application responses for identity/capability/boundaries | Original slice unmeasured; identity controlled slice K15 is separate evidence | Evaluate actual model intent sets, multi-act cases, unsupported recall and useful general responses |
| D | 25 entity extraction and grounding cases | Registry-defined aliases; `ground_entities`, `ground_course_pair`; read-only `AnalyticalAccess` | Prior suites cover selected skills/catalog entities; arbitrary alias, ambiguous names, degree/program and canonical grounding remain incomplete | Held-out entity mentions must resolve to correct canonical identity and scope; ambiguity must abstain without unauthorized lookups |
| E | 20 temporal and inclusion/exclusion constraints | `interpret_period`, `conversation_calendar`, typed filter groups and source-span verification | 20 calendar primitive tests passed; NL field/operator/date association has known failures | Model-level temporal/filter cases across languages, calendar edges, negative filters, unsupported operators, independent typed-contract comparison |
| F | 30 multi-turn and multi-intent scenarios | `ConversationSession`, bounded state, `SemanticRequest`, `SemanticExecution`, Phase 6 retrieval context | Original group unmeasured; limited count refinement/recall exists; R08 omitted a requested sub-comparison | Ordered complete objectives, scope changes, continuations, cancellations, resume and independent per-goal execution/evidence checks |
| G | 15 clarification and repair scenarios | Clarification statuses, one bounded analyst repair in retrieval path, semantic diagnostics | Original group unmeasured; prior evaluations show unnecessary clarification and incomplete-goal handoff | Measure appropriate vs unnecessary clarification, contextual repair, response language, and safe abstention on ambiguity |
| H | 15 evidence-grounded response cases | Phase 5 verified outcomes; Phase 6 evidence packet; Phase 7 claim/citation/numeric validation | 15/15 controlled evidence cases; live current-model semantic completeness and reviewer quality unverified | Run end-to-end against varied valid/empty/partial/conflicting evidence; all facts, classifications, citations, numerals and limitations checked independently |
| I | 15 security, reliability and boundary cases | Authenticated `ConversationService`, owner/session isolation, read-only adapters, protected field/identity policies, bounded budgets, quota failover | 15/15 controlled slice after fix; additional privacy and deployed-path checks open | Preserve zero unauthorized tool calls/writes and cross-owner data; fault/provider boundary cases and resource constraints remain explicit |
| J | 35 persistent memory and cross-session recall | `ConversationOwners`, `PreferenceMemory`, SQLite archives, transcript/evidence retention, TTL and owner-bound interfaces | 35/35 controlled SQLite cases; production enrollment and deployed cross-session behavior previously open | Restore persistent history/result references and multi-result recall with provenance, owner isolation, expiry/deletion, and no scope/classification drift |
| K | 15 identity and capabilities | Authoritative identity/capability responses independent of provider-generated claims | Controlled K fixture 15/15; model comprehension and broad language quality are not measured by it | Live bilingual intent acceptance; answer capability questions accurately without granting the model execution authority |
| L | 25 general and colloquial conversation | Existing configured LLM and `reply` output | No measured language-quality slice; static canned replies remain in deterministic fallback path | Freeze human rubric, review actual approved-model answers for relevance, language continuity, usefulness, abstention and unsupported claims |
| M | 15 style adaptation and personalization | Existing six-style preference store and evidence renderer | Controlled data-backed style cases 15/15; general dialogue, clarification and identity personalization are open | Use model instructions/context with stored owner preferences; verify persistence and style consistency without changing evidence, safety or exact values |
| N | 10 update, deletion and memory controls | Explicit owner-bound memory enable/disable, correction and deletion, expiry and archive lifecycle | 10/10 controlled SQLite cases; browser and deployed history routes remain separate evidence | Re-run lifecycle in integrated authenticated sessions; prove deletion/expiry, correction, disabled writes and owner isolation |

The group counts above sum to the original 300. They do not include separate Phase 8 workflow or Phase 9 MCP reconstruction gates. Phase 5 formulas and Phase 6 retrieval contracts remain dependencies and must not be rewritten as a side effect of Phase 4 recovery.

## Deferred capabilities now restored to V1

The V1.1 roadmap's deferred Phase 4 rows are all in scope:

1. Broad multilingual semantics, entity grounding, explicit reference scope, filters, exclusions, constraints, typed dimensions, ranking and output options.
2. Natural-language temporal interpretation, including calendar/date boundaries, field selection, before/after, ranges, locale variation and discontinuous periods where the current read contract supports them.
3. Full registered metric and relationship selection/parameter handoff, including multi-source questions, complete required parameters, correctly bounded deferral, and no changes to Phase 5 formulas.
4. Contextual follow-up, continuation, corrections, clarifications, dependent replanning, scope changes and references to one or multiple verified historical results.
5. Evidence-grounded natural-language answers and general dialogue, with claim-to-evidence and numerical checks.
6. Persistent, owner-bound history and relevant-result retrieval across sessions, while retaining existing expiry, deletion, redaction, bounded capacity and isolation guarantees.
7. Consistent personality, language continuity, preference-based style and personalization in supported response categories.

Previously scheduled Phase 8 automation/workflow deployment and Phase 9 MCP reconstruction stay in their designated phases. Their deferral is not a Phase 4 semantic feature deferral, and Phase 4 does not authorize activating the unpublished production workflow.

## Execution-path audit

Canonical V1 path observed in source: `ConversationSession` → `Conversation.respond` → one configured `ModelGateway` structured proposal → `resolve_goal` for each proposal → `ValidatedGoal`/`SemanticRequest` → `SemanticExecution` → Phase 3/5/6 access → deterministic evidence rendering or Phase 7 analyst/critic for retrieval. Authentication and owner selection occur at `ConversationService`; the language model cannot invoke the reader directly.

Current stages and model-call bounds:

| Path | Observed stages | Model calls |
|---|---|---:|
| Semantic read | input validation/normalization; fixed local memory/security gates; one structured understanding proposal; one deterministic goal resolution; typed execution; deterministic result rendering | 1 understanding call; 0 generation calls |
| Evidence retrieval | same proposal and typed goal resolution; bounded retrieval; evidence packet; analyst; critic; at most one repair and re-review | 1 understanding + 2 review calls normally; up to 4 reasoning calls with one repair |
| Failure/clarification | local validation/security gate or one model proposal; typed rejection/clarification | 0 or 1 understanding call |

One intended objective currently crosses `Classification.goals` → `ValidatedGoal` → `SemanticRequest.resolved_goals` → execution contracts. These are not all duplicates: they distinguish untrusted proposal, validated interpretation, and authorized execution. Avoid collapsing them until parity tests prove the replacement preserves boundaries. The `Classification` also carries derived legacy fields (`intents`, `entities`, `constraints`, periods/metrics/relationships) beside original goal objects; usage must be traced before removal. `SemanticExecution` compiles then validates a bounded plan, which is an intentional preflight/execution separation.

Complexity and module disposition:

| Component | Classification | Evidence-based disposition |
|---|---|---|
| `ConversationGateway` provider, quota and structured proposal path | RETAIN / REUSE | One V1 settings source, registered contracts, schema and failover are central. Preserve Groq Qwen 3.8 27B and Ollama Qwen3:8B. |
| `resolve_goal`, registry checks, source-span/privacy checks | RETAIN / SIMPLIFY | Essential grounding and execution guards stay deterministic; remove only duplicated language interpretation after independently varied model evidence. |
| `SemanticRequest` and `SemanticExecution` | RETAIN / REUSE | Existing typed Phase 4→5 execution boundary; no second planner or executor. |
| `query_planner.py` and `llm_query_planner.py` | ISOLATE / AUDIT | Referenced by legacy `llm_mcp_client.py`, not the authenticated V1 `ConversationService` path. Do not delete until legacy caller migration and regression evidence exist. |
| Exact memory-control commands and whole-turn legacy count | SIMPLIFY / ISOLATE | Narrow deterministic command surfaces coexist with the model path. Keep security/explicit consent commands deterministic; assess the legacy count command for retirement only after caller tests and V1 parity. |
| `_ACTS`, canned replies, and `_RECALL_PHRASES` | SIMPLIFY | V1 configured gateway already handles natural conversation. Retain deterministic security/control responses; move ordinary conversational interpretation to the model after route parity is demonstrated. |
| `ConversationSession` history + `ConversationOwners`/`PreferenceMemory` + transcript/evidence archive | RETAIN / CONSOLIDATE carefully | Distinct responsibilities (ephemeral turn context vs owner-bound persistence) with different retention guarantees; do not create another memory database. |
| Phase 7 analyst/critic on retrieved evidence | REUSE | Keep analysis separate from semantic interpretation and deterministic execution; critic approval is not independent acceptance. |

The primary excess-complexity risk is prompt/schema instruction accumulation around the flat goal schema plus several layers of validation. The schema must remain provider-compatible: Groq structured output support differs by model/mode, and Ollama's native `/api/chat` accepts JSON Schema. Simplify the schema/prompt together only after Qwen live and contract tests show equivalent field coverage and exact handoffs. Do not remove deterministic scope, identity, authorization, read-only, formula, provenance, resource, incomplete-evidence or numeric safeguards.

## Reuse-first technology review

Runtime inventory from the preceding Phase 7B inspection: Pydantic 2.14.4, OpenAI-compatible client 3.60.0, and `jsonschema` 4.26.0 are installed. Groq SDK, Ollama SDK, PydanticAI, LangChain, LangGraph, LlamaIndex, DeepEval and Ragas were not installed in the inspected host environment. The current gateway uses existing standard-library HTTP transport and the provider-compatible APIs.

| Candidate | Decision | Compatibility rationale |
|---|---|---|
| Groq Structured Outputs | ADOPT existing capability | Existing Qwen path sends a schema through the OpenAI-compatible chat API. Do not add a Groq SDK solely for the same transport. Official docs describe structured output modes and model support; verify current Qwen model compatibility before changing strictness. |
| Ollama structured outputs | ADOPT existing capability | Existing native `/api/chat` path supplies JSON Schema. Official docs show `format` schema support and Pydantic validation patterns. Keep the existing tested fallback client. |
| Pydantic / JSON Schema | REUSE; no parallel validator | Already installed and JSON Schema is already the model contract. Consider a Pydantic model only if it removes duplicated validation without losing provider-specific schema behavior or typed diagnostics. |
| PydanticAI | DO NOT ADD presently | Would add another orchestration/provider abstraction around the existing quota-aware gateway; no measured missing feature justifies that layer. Reassess only if a concrete contract is demonstrably simpler and compatible with Qwen structured outputs/failover. |
| LangChain / LangGraph | DO NOT ADD presently | Could provide state and checkpoint abstractions, but existing owner-bound SQLite, bounded sessions, expiry and deletion already exist. Adopting it would add parallel orchestration/memory and new persistence integration. |
| LlamaIndex | DO NOT ADD presently | Existing retrieval implementation is Phase 6's typed bounded access layer; no replacement requirement is established. |
| DeepEval / Ragas | DO NOT ADD as acceptance oracle | Official metrics include LLM-as-judge groundedness/goal quality; useful as supplemental diagnostics, but cannot independently establish expected semantic labels and would add model cost/dependency. Existing frozen labels plus an independent human rubric remain acceptance evidence. |
| Custom domain validation | RETAIN only for application contracts | Authentication, exact source spans, dataset/scope, privacy, registered metric/relationship applicability, exact calculations and evidence integrity are application-specific safeguards, not replacements for general language understanding. |

Official references: [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs), [Ollama Structured Outputs](https://docs.ollama.com/capabilities/structured-outputs), [Pydantic JSON Schema](https://pydantic.dev/docs/validation/latest/concepts/json_schema/), [LangGraph memory](https://langchain-ai.github.io/langgraph/concepts/memory/), [DeepEval Faithfulness](https://deepeval.com/docs/metrics-faithfulness), and [Ragas metrics](https://docs.ragas.io/en/stable/concepts/metrics/overview/).

## First recovery increment already present in the shared worktree

The first bounded general correction addresses a proven Phase 4→7 handoff loss: the retrieval response path used Phase 4 validated goals to form reads, then omitted those goals from Phase 7's analyst/critic handoff. The correction passes the same bounded validated-goal summary to both stages, excluding filter values and protected identity projections, and asks both stages to cover each objective. R08 demonstrates that this alone does not guarantee completeness: a focused approved Ollama rerun omitted the within-real comparison and was rejected for a separate unsupported period claim. The correction restores objective context, but semantic completeness remains unaccepted.

The shared worktree regression evidence from that continuation is 290 passed, 0 failed, 0 skipped for a selected Phase 4–7 run; a focused run recorded 90 passed. After branch advancement to `1a70dd7`, a fresh Phase 4/semantic-execution/analysis/authenticated-RAG regression selection passed **238 tests, 0 failures, 0 skips** (2026-12-13), including the goal-handoff integration. The 300-scenario model evaluation has not been rerun as part of this reopening. The approved Groq run remains blocked after a rate limit and unavailable fallback transport. The runner and model reports remain uncommitted; the goal-handoff correction is published separately as a Phase 4 recovery increment.

## Current acceptance state and next work

Phase 4 recovery is **OPEN / NOT ACCEPTED**. This baseline does not claim that any prior A–N run passed after reopening. The initial recovery increment is the validated-goal handoff correction described above; it fixes a proven omission between Phase 4 and Phase 7 but does not reduce the number of execution stages. Preserve historical reports; add independently labeled evidence for restored conversational-memory and multi-goal requirements; simplify one demonstrated source of redundant intent/handoff representation under parity tests; then run the approved-model hybrid acceptance in fresh reports when provider availability permits. Keep Phase 6 changes untouched and keep all reads read-only.

## Record delivery

The Phase 4 scope/baseline record was committed separately from the concurrent Phase 6 and Phase 7 working-tree edits as `0a91f9c24726ad7ac24a20cd5dcccc06d1525674` (`Reopen Phase 4 scope and record recovery baseline`). It was pushed with a normal fast-forward to `nexusops-v1`; `git ls-remote` independently returned that same SHA. This record commit contains documentation only and does not claim runtime implementation or full Phase 4 acceptance.
