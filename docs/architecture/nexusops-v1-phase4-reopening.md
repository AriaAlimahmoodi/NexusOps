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

## Phase 4R-B: semantic request assembly reduction

This increment keeps the existing `ModelGateway` structured-output contract, `resolve_goal()`, `ValidatedGoal`, `SemanticRequest`, and `SemanticExecution`. It does not add a parser, agent framework, or provider abstraction. The accepted provider feature remains the existing JSON Schema structured response over Ollama's native API; the Groq-compatible structured response path was not changed. Pydantic/JSON Schema and the framework decisions above remain unchanged.

### Change and measured complexity

Previously, `Conversation.respond()` built a provisional `SemanticRequest` before resolving the model's goals. `resolve_goal()` then interpreted the same date span, after which the provisional request was replaced with resolved goals and replaced again with goal-derived status, dataset, scope, classification, filters, metrics, and periods. A successful single-goal path therefore performed **three `SemanticRequest` construction/replacement steps** and interpreted a proposed date span in **two separate places**. The path now resolves goals first and creates the final `SemanticRequest` once from those validated goals. The semantic period is taken from `ValidatedGoal.periods`; unresolved date spans remain unresolved.

| Measure | Before | After |
|---|---:|---:|
| Coarse request stages (normalize/security, structured understanding, deterministic resolution, typed request assembly, typed handoff, deterministic/retrieval response) | 6 | 6 |
| SemanticRequest assembly/replacement steps on a successful single-goal path | 3 | 1 |
| Interpretations of the same resolved date span | 2 | 1 |
| Understanding-model calls per ordinary request | 1 | 1 |

The transformation reduction is 67% for the successful single-goal path; the coarse stage count and model-call count did not change. The reliability property is that semantic request periods and resolved-goal periods now have one validated source, instead of independently reinterpreting one model-proposed span. A deterministic regression test asserts one interpretation and parity with the validated period. This is a bounded internal consistency improvement, not evidence that model-level semantic accuracy improved.

### Frozen model comparison

`tests/phase4r_b_semantic_subset.json` references 13 existing cases by their original labels and verifies the source fixture hashes. `scripts/phase4r_b_semantic_compare.py` runs those cases through the real `Conversation`/`ConversationSession` and selected provider, while using only in-memory fixture evidence for read execution. The baseline and after reports are kept separately at `reports/phase4r-b-ollama-before.json` and `reports/phase4r-b-ollama-after.json`. The comparison checks the original expected status and complete goal projection, including scope, classification, filters, dates, metrics, relationship and ordering; the only normalization is the frozen null-goal/zero-goals boundary rule.

| Provider/model | Cases | Full semantic matches | User turns | Valid Classification objects | Outcome |
|---|---:|---:|---:|---:|---|
| Ollama `qwen3:8b`, before | 13 | 5 (38.5%) | 15 | 10 | 8 cases failed |
| Ollama `qwen3:8b`, after | 13 | 5 (38.5%) | 15 | 10 | 8 cases failed |

The 14 model-response attempts in each run comprise 10 valid `Classification` objects and four structured-output validation failures; one boundary turn is answered locally without a model call. The after evaluator preserves the proposal and gateway diagnostics for failed classification; the baseline evaluator did not capture those diagnostics, so no retrospective baseline diagnostic comparison is claimed. Four after-run parser failures report `operation_incompatible_fields`; the other failures include wrong date-as-filter extraction, wrong operational/reference source selection, an unsupported endpoint dataset for a registered relationship, and follow-up/clarification intent misses. These results show **no case-level accuracy change** from this request-assembly-only refactor. The subset is small and is not the 300-case acceptance suite.

Only the approved Ollama fallback was run. A host Groq configuration probe found `NEXUSOPS_V1_UNDERSTANDING_PROVIDER` and `NEXUSOPS_V1_UNDERSTANDING_MODEL` are not configured, so primary Groq comparison is **blocked/unexecuted** in this environment. No claim is made for Groq or hybrid model acceptance. Token totals for rejected outputs are unavailable from the pre-change baseline; the after report contains response proposals and diagnostics, and successful classifications include provider token usage where exposed. Model quality, language rubric, memory recall, and end-to-end live evidence remain unaccepted.

### Regression evidence and status

The focused Phase 4/semantic-execution/authenticated-RAG selection passed **170 tests, 0 failures, 0 skips**. The broader selected Phase 2–7 regression run passed **483 tests, 0 failures, 0 skips**. The frozen Ollama comparison completed **13 cases: 5 matches, 8 failures**, with no skipped cases; this is evaluation evidence, not a passing regression suite. Live Elasticsearch was not used. No data, mapping, alias, index, template, service, workflow, route, or provider configuration was modified.

Phase 4 remains **OPEN / NOT ACCEPTED**. The next recovery work must address the measured model/schema failure families with a separate frozen comparison, obtain the approved Groq and hybrid-path evidence when the existing primary runtime is available, and complete the restored A–N, memory, evidence, and language-quality acceptance requirements. Do not interpret the unchanged 5/13 result as semantic improvement.

## Phase 4R-C experiment and provider recovery

The existing MCP container has a Groq credential and lacked the two host-style V1 understanding selector values. The evaluation now uses the existing RuntimeGateway, which keeps that credential inside MCP, with the approved Groq selector supplied through the existing LLMSettings contract. A probe returned a count classification from qwen/qwen3.8-27b (3,246 input and 56 output tokens). The comparison runner reuses HybridModelGateway, the shared quota schedule and exclusive run lock, and the approved local qwen3:8b fallback. No service configuration or credential was copied or changed.

The frozen Ollama baseline was 5/13. A candidate replaced repetitive output instructions with a compact operation-to-fields list generated from the existing branches. The schema, verifier and resolver were held fixed. The live candidate scored 3/13 (10 failures, zero skips), so the production prompt was restored. The rejected experiment is preserved in reports/phase4r-c-ollama.json. This tests a prompt change against the complete pipeline. It does not isolate a minimal native Path A or establish the independent raw-proposal accuracy of Path B.

The archived proposals show several distinct boundaries. Unsupported extra fields trigger the operation-specific parser check, but the rejected grouping and dated count also contain ungrounded constraints. Removing the check would therefore be insufficient. Some accepted model proposals classify date spans as month equalities, choose operational instead of explicit reference scope, select a relationship endpoint different from the frozen expectation, or omit a filter entirely. For example, the Groq SQL count proposal omitted the skill filter before parsing and the executable plan consequently counted all postings. The F16 continuation is dependent on its preceding verified result, so its failure after a first-turn rejection cannot isolate context handling. G01 classified an incomplete analytical question as general dialogue. None of these observations justifies dropping source-span, scope, or authorization validation.

Provider documentation confirms that Ollama's native API accepts JSON Schema and that Groq supports best-effort JSON Schema for the approved model. Groq strict mode requires all properties to be required, which would change the existing sparse contract. Tool/function calls would require another response contract and cannot be combined with Groq Structured Outputs. Pydantic schema generation and JSON Schema validators address shape rather than omitted objectives and have no demonstrated replacement for registry grounding. An OpenAI-compatible client migration and agent or evaluation frameworks would not address the demonstrated failures. Retain the native gateways and frozen labels. See [Ollama Structured Outputs](https://docs.ollama.com/capabilities/structured-outputs), [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs) and [Pydantic JSON Schema](https://docs.pydantic.dev/latest/concepts/json_schema/).

The evaluator now rejects multiple resolved goals when a frozen boundary expects no goal and can resume the same case checkpoint after interruption. Hybrid attempts retain actual routing and parser diagnostics. Historical labels and reports were preserved.

The hybrid comparison completed 13 cases and 15 turns. Four cases matched and nine failed, with zero skipped or blocked cases. Of the turns, Groq matched 1/4, Ollama matched 3/10, and the local authorization boundary matched 1/1. This was primary-first routing with selective fallback during cooldown, so the provider-specific turn counts are not a head-to-head provider comparison. Three final-path proposals were rejected by Ollama's application-side parser. One earlier attempt at the second case was interrupted by a diagnostic attribute error and replayed from the last completed case. The completed checkpoint is in reports/phase4r-c-hybrid.json.

The selected Phase 2–7 regression suite passed 483 tests with zero failures or skips after restoring the original production prompt. Serving code and validated handoff stages are unchanged. Path A, standalone Path B scoring, independently labeled unseen paraphrases, and the full 300-case acceptance were unexecuted. Phase 4 remains open. Phases 6 and 7 still depend on Phase 4 extracting all material objectives before handoff.

## Phase 4R-D native function diagnostics

The diagnostic runner captures the native response and the registry-derived argument schema. Path A uses a concise instruction with the same four catalogs and typed shape. Path B captures the current model response. Path C feeds the same B response through the actual gateway parser, Conversation and resolver with in-memory analytical access. Path D uses native function proposals with the same goal shape, plus a dialogue function. The functions have no execution handlers. No Elasticsearch reads or writes are needed for these diagnostics.

The independent raw scorer compares objective cardinality, operation, dataset, scope, field projections, grouping keys, filter field/operator/value, metric IDs, relationship and date presence. The score is a partial contract score. It excludes exact date boundaries, reply quality, authorization outcomes and execution eligibility. Path C uses the original complete goal projection for applicable single-turn cases. Neither experiment scores session-context follow-up behavior.

The Groq MCP probe returned HTTP 200 and a native propose_count function call with the registered job postings ID using tool_choice=required, through the existing credential and quota lock. The provider reported 3,982 input and 35 output tokens. The existing Structured Outputs parser then rejected the tool envelope, as expected for this transport-only probe. The separate Ollama native probe returned a propose_count tool call with thinking enabled. The first analytical Ollama D run disabled thinking and produced zero calls from 13 responses. These observations distinguish endpoint support from reliable argument generation with NexusOps catalogs. Multiple calls and tool-result round trips were not established by the probes.

Retain the existing provider transport, JSON Schema and registry contracts. Ollama documents tool-result turns and multiple calls and Groq documents local functions and tool choice. Groq Structured Outputs and native tools use separate request modes. Pydantic and JSON Schema can validate argument shape but cannot supply omitted objectives, authorize a dataset, ground entities, or calculate indicators. An OpenAI client migration, PydanticAI, LangChain or LangGraph would add a dependency without a demonstrated replacement for the existing runtime, quota state and typed validation. The diagnostic tool schema is reused from the current proposal shape and is not an executable capability inventory. See [Groq local tool calling](https://console.groq.com/docs/tool-use/local-tool-calling), [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs) and [Ollama Tool Calling](https://docs.ollama.com/capabilities/tool-calling).

Independent scoring of archived B proposals used the same field rules. The previous Ollama run matched all scored raw slots on 4/12 analytical turns, including filter matches on 7/12. The previous hybrid run matched all scored raw slots on 3/12, including filter matches on 5/12. This is separate from the historical end-to-end case scores. Raw boolean field results cannot establish that a date span was normalized correctly or a draft was authorized. Scope and dataset mismatches were already present in native proposals, and phase 4 validation should continue rejecting unsupported parameters.

The four unseen paraphrases used frozen semantics from their source scenarios. Given the same B response, C matched two of four complete contracts. B matched all scored raw slots for one of four. The extra C success came from grounding the Persian spelling of Python to its canonical skill ID, which is an example of application validation improving the handoff. The two other B proposals had incorrect or invented date, filter, sort or limit parameters. The raw comparison scored A at 0/2 with two transport blocks and D at 0/3 with one transport block. The independent F16 follow-up started from a controlled verified count. A and B were blocked by transport and D returned no function call. The original follow-up and clarification continuation remain unscored as session-level behavior.

The optional full-suite thinking-mode retest was stopped after four attempts during intermittent transport unavailability. Two attempts returned no calls, two were blocked, and the rest were unexecuted. The smaller compatibility probe establishes only that the endpoint can emit a tool call. Neither tool representation nor the shorter structured-output instruction established superiority, so there is no production migration or reduction in production transformation count in this increment. The final Phase 2–7 regression selection passed 486 tests, zero failures and zero skips.

Reproduction uses `python -m scripts.phase4r_d_native --output reports/<new-run>.json --paths D A B`. The same runner accepts `--unseen` and `--followup` for separate evidence, and `--tool-thinking` for the Ollama tool variant. Use `python -m scripts.phase4r_d_score <capture.json> <scored.json>` to compare raw fields and replay B without another model call.

The frozen run covered 13 initial turns per model route. After retrying the five A transport blocks, A matched all scored raw slots on 1/10 analytical turns. B matched 4/10 and C matched 5/11 complete single-turn contracts using those same B responses. D matched 0/10 scored analytical turns with zero native tool calls across its 13 responses. The raw comparison excludes boundary/clarification outcomes, whereas C includes the protected and unsupported single-turn boundaries. All three native proposal routes omit the two dependent second turns from the primary comparison. The separate controlled F16 run recorded the transport and tool results above.

The single-turn Ollama A prompt took 12,566 characters and D took 12,571. Both carried approximately 11 KB of argument schemas, so tool calling did not simplify the argument schema. The diagnostic runner uses one inference per attempted turn, and B-to-C replay uses zero additional inferences. Detailed per-turn latency, token telemetry, definitions, and parser diagnostics are in the evidence reports. No broad Groq or hybrid four-path evaluation was run.

The original Persian exclusion proposal matched scored raw slots but quoted only the skill as evidence. Its exclusion cue was outside the quoted span, so the existing consistency check withheld execution. A narrowly worded instruction asking the model to quote the exclusion cue together with its value matched two of three targeted exclusion requests, but the original failure still failed. The held-out Persian success also passed before the change. The instruction was reverted and the targeted results were preserved. Weakening exclusion verification would allow an inverted or omitted user constraint.

## Phase 4R-E outstanding obligations and closeout

Evaluation commit: 1047c5642a5540102b565dea84ed7c3cf5e6a8d0. New evidence is separately labeled from 4R-D. The Groq-only run used the approved model through the existing credentialed transport and quota file. One analytical request received a Groq response. Twelve requests became infrastructure failures after shared token quota exhaustion, and one boundary case was handled locally. The quota file recorded 8,000 token/minute capacity, 4,069 tokens remaining, a 29.482-second token reset, and a future not_before timestamp. Per-request HTTP status was not retained, so the exact failure status for those twelve cases is unverified. This does not establish Groq acceptance.

| ID | Status | New evidence and result |
|---|---|---|
| E01 | BLOCKED | reports/phase4r-e-groq-only.json. One Groq analytical response, twelve infrastructure failures, one local boundary. Shared quota state prevented full completion. |
| E02 | COMPLETED | Groq and Ollama progressive tests. T1–T8 produced 8/8 and 7/8 tool calls. Ollama T8 chose text for the relationship question. |
| E03 | COMPLETED | reports/phase4r-e-tool-choice.json. Auto, required, and named choices each returned one count call on both providers. Forced modes test protocol only. |
| E04 | COMPLETED | Progressive tool sets had one, two, then three functions, with schema bytes recorded. The full catalog prompted five Groq calls and no Ollama call, showing over-selection or abstention. |
| E05 | COMPLETED | reports/phase4r-e-tool-roundtrips.json. Groq and Ollama consumed call-ID-correlated synthetic count results and returned grounded counts. |
| E06 | COMPLETED | T2 and T7 emitted multiple independent calls. Groq round-tripped two distinct call IDs. |
| E07 | COMPLETED | Controlled Groq sequence returned BSc as largest study-level group, then automatically selected a metric call using BSc. The first call was forced to isolate sequential behavior. |
| E08 | COMPLETED | Installed OpenAI-compatible Python client completed a Groq call and tool-result round trip. It adds no dependency, but the proof bypassed shared quota accounting and does not replace NexusOps authorization. PydanticAI, LangChain, and LangGraph are absent. |
| E09 | PARTIAL | Controlled verified seed evidence is in reports/phase4r-d-followup.json. Continuation calls were blocked or did not select a tool. Fine-grained change-only follow-up and history comparison remain unexecuted. |
| E10 | COMPLETED | Evidence separates model no-call decisions, valid multi-call protocol, argument errors, application validation, missing constraints, and quota failures. |
| E11 | COMPLETED | Retain one typed proposal, registry validation, and SemanticExecution path. Tool calling is protocol-compatible, but no accuracy advantage was established for production replacement. |
| E12 | FAILED | The exclusion-evidence prompt change passed 2/3 targeted requests but failed the original and was reverted. No generally verified production correction is supported. |
| E13 | PARTIAL | Held-out paraphrases in reports/phase4r-d-unseen.json yielded 2/4 complete pipeline matches. Coverage is narrow. |
| E14 | UNEXECUTED | Original 300-case A–N, restored memory, dialogue quality, security, and downstream acceptance remain open. |

Groq called functions at each progressive level, including five over-selected calls for the full relationship request. Ollama called functions at T1–T7 and returned text at T8. Groq arguments included the SQL exclusion, registered demand share, 2021–2023 period, and two independent skill counts. Ollama omitted required dataset or exclusion arguments in some calls. These experiments measured selection and arguments, not execution through Phase 5.

The installed OpenAI-compatible client reduced transport and result-message plumbing in an isolated proof. NexusOps still requires provider quota and failover, call authorization, registry grounding, typed budgets, and execution evidence. Pydantic validates shapes but cannot restore omitted constraints. No agent framework was installed.

The architecture decision remains one authoritative NexusOps path with provider Structured Outputs, resolve_goal, registry grounding, and typed execution. Native tool calls are protocol compatible but do not yet justify a competing production interpretation path. No net production code change was retained. The exclusion prompt experiment was reverted.

The selected Phase 2–7 regression run passed 486 tests with zero failures or skips. Targeted diagnostic tests passed 3/3. No Elasticsearch reads were used for fixture tool results and no production tool executed. Phase 4 remains PARTIAL / NOT ACCEPTED. Full Groq evaluation, broader independent context tests, and original A–N acceptance remain unmet.

## Phase 4R-F compact interface decision

The production model contract remains Structured Outputs. The prompt builds a large registry-derived catalog and a flat, operation-union goal schema. The gateway exposes no production function tools. The previous R-E progressive tests used 1, 2, and 3 model-visible read/metric functions, not a full registry of 21 distinct functions. The captured report contains each serialized tool schema and argument result.

New compact comparison evidence is in reports/phase4r-f-compact-interface.json and reuses the R-E model responses under the compact 1/2/3 tool configurations, so it adds no model calls. Groq emitted functions at all eight levels in R-E. Its two and three tool outputs selected plausible operations, although the full relationship prompt emitted five calls. Ollama emitted functions at seven of eight levels. At T8 it returned text. Tool emission is not full semantic success. Some Ollama tool arguments omitted required dataset/exclusion values. The R-E reports are the evidence source, and are not represented as new model runs.

One generic proposal function plus one dialogue function can reuse the existing operation-union goal schema. This was already tested as Path D in R-D and emitted zero calls across the frozen analytical cases. The R-E compact functions elicited calls, but their small task prompts did not cover all Phase 4 semantics or prove a complete authorized handoff. A generic read_data function would still need to cover operation, dataset, scope, classification, filters, ranges, group keys, sorting, limits, and multi-objective requests. The registered metrics remain behind existing computational dispatch. The metrics should not become separate model tools. No tested schema has yet both fewer schema bytes and better full-contract accuracy on equivalent cases.

The least complex safe selection remains the existing single structured proposal to resolve_goal, followed by typed SemanticExecution. Native functions are usable, but not selected for production because current evidence does not establish semantic superiority or safe full capability parity. No production code change is justified by these comparison results. OpenAI-compatible client support is already available in the MCP environment, while PydanticAI, LangChain, and LangGraph are absent. The SDK round trip in R-E bypassed quota controls and remains diagnostic only.

| Requirement | Status before R-F | R-F result |
|---|---|---|
| E01 Groq evaluation | Blocked after one response and quota failures | Still blocked. No pending cases were rerun because shared quota state retained a future not_before. |
| E09 independent follow-up | Partial controlled seed | Still partial. R-E follow-up report has one tool response, while A/B were transport blocked. Change-only date, skill, filter, multi-history, correction, and clarification coverage is incomplete. |
| E12 general correction | No verified correction retained | No new correction. The exclusion evidence prompt was reverted because the original remained failing. No compact interface achieved complete semantic acceptance. |
| E13 unseen verification | 2/4 on four paraphrases | Historical result preserved. No new independently sampled suite with an implemented correction was run. |
| E14 A–N acceptance | Unexecuted | Still unexecuted. The frozen 300-case suite cannot be claimed from these diagnostics. |

The previous selected regression run passed 486 tests with zero failures or skips. This milestone added no production code and therefore has no new product regression count. Phase 4 remains PARTIAL / NOT ACCEPTED. Specific remaining acceptance gaps are a completed Groq model evaluation after its quota window, controlled follow-up coverage, a verified general semantic correction, independent broad held-out evaluation, and the original A–N suite.

## Phase 4R-F executable continuation

The experimental runner in scripts/phase4r_f_executable.py exposes read_data, compute_metric and retrieve_evidence to the two approved models. Production exposes zero native tools in the understanding call and supplies the structured proposal schema. The diagnostic derives its tool arguments from that schema. It omits redundant operation arguments for dedicated metric and retrieval functions, uses operational dataset descriptions from the registry, and leaves detailed field authorization to the existing resolver. The experimental schemas went from 32,761 characters in the initial duplicated variant to 5,987 for the compact version before the final tool-description adjustment. The existing Ollama Structured Outputs schema was 11,789 characters. The metric definitions and dispatch stay in the application.

A native tool batch is normalized to the existing structured envelope and evaluated by ConversationSession and SemanticExecution against fixed synthetic evidence. The result retains typed read data, classification, filters, and provenance. The native tool response links to the call using Groq's tool_call_id or Ollama's tool_name. A maximum of four proposed objectives, repeat detection, and the fixture request cap bound the loop. The environment is fixture-only. The runner has no live Elasticsearch, evidence-search backend, or production workflow entry point. Controlled tests cover multiple independent results and a later dependent call. Live traces establish single-result handoff and show model failures in additional objectives and follow-up.

New live comparisons used tests/phase4r_f_executable.json. The initial corrected Ollama catalog run matched 2/10 executable expectations with no blocked cases. Both verified counts used the intended operational dataset and grounded their final response in the returned synthetic count of one. The Structured Outputs baseline matched 1/10 with no blocked cases under the recorded criterion. Both arms classified the social case as general and emitted no tool. The frozen expected status for that case said dialogue, so the exact scorer rejected both equally. The explicit supported refusal was the baseline pass. The compact arm often omitted literal evidence, supplied incompatible fields, or mislabeled ambiguity or rejection. Neither score supports migration. The separate unseen metric failed. The verified prior-result refinement executed as a separate model request and returned general dialogue on both arms without applying the requested skill change.

The Groq baseline completed one of three observed executable expectations. The initial compact attempt produced HTTP 200 on the tool selection request and then encountered the local scheduler cooldown before handing back the result. The corrected transport waits for that scheduler between actual provider requests. It uses a separate local Replay instance for a captured response, so semantic validation neither repeats model inference nor encounters network cooldown. The later Groq capture shows that the model selected a reference-only metric for an operational count. Typed validation rejected it. One retry received HTTP 400 on the continuation request after the cooldown. The runtime exposes status and quota headers but does not expose a safe structured error body in this evidence. That response cannot be attributed to quota exhaustion. The Ollama result after removing redundant operation fields verified one of three targeted cases, including no success on the distinct unseen metric.

All results are fixture-specific. The score checks requested goal fields and completed typed execution, and the handoff stage records final text. Numeric grounding for the two successful counts was verified against the trace. The runner does not implement a general numerical claim evaluator. The existing production path remains the selected architecture. No production prompt or tool route was changed, and the installed SDKs were not needed for this fixture experiment.

| Requirement | Status after executable continuation |
|---|---|
| E01 | Partial. New Groq structured and native responses recorded with actual HTTP status, cooldown and quota headers. A full equivalent Groq run remains incomplete. |
| E09 | Failed on the controlled skill refinement. Broader conversation and history cases remain open. |
| E12 | Experimental corrections verified for dataset presentation and local replay during provider cooldown. No production correction qualified for adoption. |
| E13 | Partial. Fresh requests and an unseen metric were run. The unseen metric did not verify. |
| E14 | Unexecuted. The diagnostic results fell short of the gate for broader live acceptance. |

Verification passed 492 selected Phase 2–7 tests, including six focused protocol and fixture tests. No data or workflow changes were made.

The final targeted Groq run in reports/phase4r-f-count-route-groq.json verified live sequential recovery. The model chose the inapplicable metric first, received the invalid_request tool message, then proposed an authorized typed count. The final model reply reported the fixture total of one. All three requests returned HTTP 200 and retained call IDs and quota metadata. The case still fails overall because it proposed an unnecessary metric before the correct objective. This verifies the cooldown and local replay correction without claiming an improvement in Groq's first-choice semantic accuracy.
