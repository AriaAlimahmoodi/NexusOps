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
