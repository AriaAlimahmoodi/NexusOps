# NexusOps V1 Phase 4 engineering record

## Requirements and decision criteria

P4-1. Preserve original text and identifier spelling while deriving a bounded language matching view. Reject empty, oversized and control-character inputs before routing.

P4-2. Expose one versioned conversational service with one response per turn. Scope defaults to operational. Never authorize a database read from free-form model text. Unknown and unavailable routes must abstain.

P4-3. Keep dialogue state at the service boundary. A server-created conversation owns its state. The UI accepts a client-supplied session_id and forwards it to n8n. The existing UI SQLite file stores application state. Neither that identifier nor the ingestion administrator token establishes a stable chat user. Disable production personal persistence until a trusted owner adapter exists.

P4-4. Use the existing provider configuration. Limit input, response size, completion tokens and timeout. Record calls and outcomes. Only send text explicitly authorized for the configured provider.

P4-5. Evaluate against independent intent, slots and joint-goal labels. Score exact intent sets and semantic requests, per-label F1, out-of-scope recall and exact memory lifecycle outcomes on eligible cases. Count every incorrect clarification as a miss. Mandatory privacy, scope, numerical and identity checks require perfect results. Phase acceptance requires all 14 groups, live provider evaluation and regression evidence.

## Source boundaries

The legacy query planner emits execution-oriented plans. StructuredMemory is an in-process evidence store. The Persian UI forwards requests to the production workflow. The new interface must operate independently of that route. Phase 2 owns semantic identities and Phase 3 owns read validation.

## Observed verification and open requirements

Status is PARTIAL. The conversational entry point is Conversation.respond. It preserves original input, routes a limited set of bilingual dialogue acts, bounds clarification and supports exact operational document-count requests. Verified totals carry Phase 3 evidence in the turn. The injected gateway sends only the current message to the configured provider and validates the returned category. The caller must authorize that transmission. The current service has no production route.

The local Ollama model initially returned an empty completion when reasoning consumed the completion budget. The native structured endpoint supports disabling reasoning and returned a validated category in all four recorded calls. Three classifications matched, including a repeated English forecast. The Persian forecasting example returned unknown. Three independent Phase 3 baseline totals matched live reads. The JSON file contains individual observations. These samples do not establish population accuracy.

PreferenceMemory opens the existing application SQLite storage format through an injected path. A synthetic owner reopened storage and recalled an explicit style, corrected it, deleted it and disabled future writes. Another owner had no access through its bound handle. Production owner binding and memory integration remain blocked pending authenticated chat identity. The test only wrote isolated temporary state.

Regression run: 274 prior tests and 14 initial conversational tests passed. After adding preference lifecycle coverage the focused suite passed 15/15. The combined unique test count is 289. The reviewed student JSONL checksum matched.

None of groups A through N has met its complete evaluation protocol. No independent 300-scenario evaluation or rubric review was completed. Remaining implementation includes multi-goal dialogue, semantic slots and temporal interpretation, relationship and metric handoff, richer persona and response styles, verified result memory, bounded context retrieval and access-controlled UI integration. Infrastructure snapshots were not compared in this run. No deployment was performed.

## Completion review following e80fcd56

The expanded source accepts structured multi-intent proposals with verbatim entity, constraint and temporal spans. Metric and relationship names are constrained by their existing registries. The service emits a versioned semantic handoff, records pending goals and renders multiple recognized acts. The injected reference clock supports Gregorian years, individual dates, named months and the previous three complete months. Proposed entities remain unverified until resolved through data access.

Trusted server enrollment provisions a random bearer credential, stores its digest and binds subsequent database operations to the authenticated owner. Production enrollment, secure credential delivery and recovery need an operator decision before activation. Synthetic tests reopened SQLite, reauthenticated, recalled a study level or style, applied a correction and verified deletion and owner isolation. Namespaced memories support an allowlist of preferences, stated academic level and previously reviewed metric or relationship. Production storage integration was not activated.

The bilingual evaluation file was frozen before editing the gateway (original SHA-256 63ba1e4813b22a203babdeeb91422a23cfbae1729c816bb16c2825e1209db792). Twenty unique synthetic prompts had independent intent-set labels. Exact intent-set accuracy on qwen3:4b was 10/20 (English 7/10, Persian 3/10). Macro-F1 over the union of predicted and expected labels was 0.5002. The JSON includes every prediction and per-label support. One English comparison carried the more specific compare label against the frozen analysis expectation. The original Persian forecasting prompt produced the correct forecast category but the model translated the literal entity and time slots into English. Validation rejected both ungrounded slots and the turn returned a controlled failure. The held-out labels were preserved.

All 300 final pytest cases passed (274 existing and 26 focused, zero skipped). These are regression and unit checks. The independent 300-scenario A–N acceptance remains incomplete. The three direct conversational counts matched. Phase 3 read-only checks before and after returned identical five alias targets, field counts and document counts, and each passed 29 independent requests. Workflow revision and full infrastructure snapshot comparison remains unverified.

Overall PARTIAL. The benchmark misses both mandatory intent thresholds. Full entity resolution, Persian calendar support, natural general response generation, full conversation ownership and history persistence, verified result memory and complete behavioral acceptance are outstanding.

## Phase 4A model and semantic review

The previous verifier ran on the host without explicit provider settings. The legacy loader chose Ollama and its qwen3:4b default. V1 now requires NEXUSOPS_V1_UNDERSTANDING_PROVIDER and NEXUSOPS_V1_UNDERSTANDING_MODEL. Equivalent GENERATION, MEMORY and REASONING task settings are independently resolved. Direct V1 gateway construction rejects the retired model. There is no automatic fallback. Legacy configuration still serves its existing callers. The original cases and results remain historical, and reruns now write separate files.

The existing MCP runtime provided the authorized Groq configuration. Its live /models endpoint listed allam-2-7b, canopylabs/orpheus-arabic-saudi, canopylabs/orpheus-v1-english, meta-llama/llama-prompt-guard-2-22m, meta-llama/llama-prompt-guard-2-86m, openai/gpt-oss-120b, openai/gpt-oss-20b, openai/gpt-oss-safeguard-20b, qwen/qwen3.8-27b, whisper-large-v3 and whisper-large-v3-turbo. Local Ollama listed qwen3:8b (digest 500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41), retired qwen3:4b and embedding model bge-m3:latest. The earlier GPT-OSS-120B production-route review used a different evaluation contract.

The development and held-out labels were frozen together before candidate execution. All questions were synthetic. On nine identical development cases the local 8B, Groq 120B and Groq Qwen respectively achieved 4, 8 and 8 exact matches across intents, entities and periods. Exact intent sets were 7, 8 and 9. Median elapsed times were 2247, 1487 and 1312 ms respectively, including runtime transport. Select groq / qwen/qwen3.8-27b for understanding. Activation requires explicit configuration. Generation quality, memory interpretation and reasoning model selection have not been established by this benchmark.

The planner-facing contract distinguishes general interactions, dialogue acts, analytical subtypes and unsupported goals. Original source spans are recovered under unambiguous Unicode/digit folding. Model semantic failures trigger clarification. Transport failures have a separate status. The calendar validates civil Solar Hijri dates for 1300–1500 against precomputed .NET PersianCalendar Nowruz anchors. Periods use inclusive starts and exclusive ends. Explicit reference scope requires a registry-validated logical source and classification. Only named operational metric contracts and named relationships are promoted. Scope resolution and registry membership alone cannot establish metric applicability. Live Phase 3 reads grounded Python to python and CSE-112 to its catalog field. The deliberately missing skill had no ground truth match.

Held-out performance (three cases per language) was 9/9 exact intents, macro-F1 1.00, structured validity 9/9, entity F1 0.9091, entity-plus-period F1 0.9474, temporal dates 4/4 and out-of-scope recall 2/2. Exact intent/entity/period projection was 3/3 Persian, 3/3 English and 2/3 mixed. Median elapsed 1089 ms, 5251 input and 614 output tokens. The model labeled NexusOps in a capability question as an entity. This missed the 95% slot and projected request targets. Full semantic match, unconstrained dialogue quality, arbitrary entity types, typed negation/filter execution, relational joins and unrestricted temporal phrasing were not validated. Candidate accuracy is specific to these small samples. No production activation was performed.
Final Phase 2–4A regression run: 310 passed, zero failed or skipped, 33.94 seconds.
