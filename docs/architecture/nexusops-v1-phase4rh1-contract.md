# NexusOps V1 Phase 4R-H.1 — Semantic Contract Stabilization

Status: **PARTIAL — no simplified proposal was safe to retain; Groq Strict Mode and the matched Groq evaluation remain blocked by the live runtime configuration.** This does not complete Phase 4R-H or Phase 4.

Baseline branch: `nexusops-v1`

Baseline commit: `0cee853c223eb631d9f302904000db4775840f3a`

Development fixture: [`tests/phase4rh1_development_cases.json`](../../tests/phase4rh1_development_cases.json)

Sanitized evidence: [`reports/phase4r-h1/`](../../reports/phase4r-h1/)

## Scope and responsibility decision

The production path remains `ModelGateway.classify()` → `resolve_goal()` → typed `SemanticRequest`/`SemanticExecution`. The accepted validators, authorization, scope checks, source-span grounding, field contracts, protected-field checks, and execution budgets remain authoritative.

| Responsibility | Phase 4R-H.1 decision |
|---|---|
| Dialogue act, operation, ordered goals, literal user entities/constraints, dates, comparison, grouping, ordering, limits, output choice, ambiguity | Remains model-proposed; controlled simplifications regressed exact semantic matching. |
| Dataset/metric/relationship selection | Remains model-proposed from registry-backed identifiers. The current application has no proven deterministic natural-language resolver that can replace these selections without losing scope or meaning. |
| Backend field mapping, scope authorization, classification, source evidence, canonical entity resolution, date normalization, validation, execution/query construction, budgets and evidence | Remains with existing registries, resolver, and typed readers. |

No second parser, planner, or domain model was added. No field enumeration was removed from the production contract: the first candidate caused invalid identifiers and repeated unrelated metric/relationship selections.

## Frozen matched development evaluation

Twelve independent scenarios were frozen before changing the contract: Persian, English, mixed-language, inclusion plus exclusion, explicit year, date grouping, registered metric, registered relationship, explicit reference source, multiple goals, incomplete ranking, and ordinary conversation. The fixture was not shown to the model. Its SHA-256 and each request/schema/prompt digest are in the run files. All runs used the existing Ollama gateway with `qwen3:8b`, native `/api/chat` schema mode, temperature 0, and a single request per case. Historical labels and results were untouched.

| Ollama contract | Provider responses | Frozen field-level checks matched | Resolver replay planner-ready | Mean input tokens | Mean completion tokens | Median latency | Calls |
|---|---:|---:|---:|---:|---:|---:|---:|
| Baseline production contract | 12/12 | 5/12 | 2/12 | 3,739.9 | 117.2 | 8.52 s | 12 |
| Candidate 1: generic field values + shorter contract | 12/12 | 0/12 | 0/12 | 2,546.9 | 170.8 | 10.22 s | 12 |
| Candidate 2: restored field enums/context + shorter instructions | 12/12 | 1/12 | 0/12 | 3,309.9 | 186.9 | 10.54 s | 12 |

All three runs used native Ollama Structured Outputs. “Provider responses” means the endpoint returned a response; it does not mean the proposal was semantically accepted. The frozen field-level checks are reported separately from full proposal readiness. The baseline gateway/parser accepted 8 proposals and rejected 4 for operation-incompatible fields. Candidate 1 produced 12 parser rejections, primarily invented `row_count`/`record_count` and relationship labels on count/group goals. Candidate 2 produced 11 parser rejections, mostly the same irrelevant metric/relationship fields. Neither candidate is retained.

Captured proposals were replayed without additional model calls through the current `resolve_goal()` with a fixed UTC reference time. Two baseline proposals reached planner-ready contracts: one operational count and one registered relationship (deferred runtime capability). Candidate 1 and candidate 2 reached zero planner-ready contracts. The replay used `access=None`; entity requests requiring analytical lookup were conservatively unresolved and are not counted as passes. The ordinary-conversation run returned no goal, but its dialogue-act label was not retained in the first-run artifact, so it is not counted as a full dialogue match. Per-case replay records preserve this distinction.

## Contract and token measurements

Measurements are from the actual serialized requests, not character-based token estimates. Candidate figures are diagnostic experiments only; the live production contract has been restored to the baseline.

| Measurement | Baseline | Candidate 1 | Candidate 2 |
|---|---:|---:|---:|
| System prompt characters (mean) | 17,357 | 12,118 | 15,880 |
| JSON Schema bytes (mean) | 11,066 | 2,964 | 11,066 |
| Complete serialized payload bytes (mean) | 30,060 | 16,333 | 28,489 |
| Model-visible property count | 29 | 29 | 29 |
| Enum properties / enum values | 16 / 535 | 12 / 75 | 16 / 535 |
| Actual input tokens (mean) | 3,739.9 | 2,546.9 | 3,309.9 |
| Actual completion tokens (mean) | 117.2 | 170.8 | 186.9 |

Candidate 1 reduced input by 31.9% but fell from 5/12 to 0/12 exact cases. Candidate 2 reduced input by 11.5% but fell to 1/12. Both changes were reverted. The production best-effort/Ollama schema and prompt are byte-for-byte back at baseline. The optimization target does not justify a semantic regression.

## Groq Strict Mode implementation and compatibility

`groq_strict_schema()` now creates a provider-specific copy only when `NEXUSOPS_GROQ_STRICT_STRUCTURED_OUTPUTS=1` is set for a Groq gateway. It makes every property required, closes every object, and represents originally optional values as nullable; `normalize_strict_goal_nulls()` converts null optional goal slots back to omission. Deterministic parser checks remain in place. The normal default remains `strict: false`.

The conversion removes `dependentRequired` from the strict wire schema because it is not in Groq’s documented strict schema subset; the existing application enforces the limit/limit-span relationship after decoding. The strict production schema was serialized locally and measured at 11,435 bytes, 29 model-visible properties, 543 enum values, and a largest enum of 165 values / 2,437 characters. Groq documentation does not give a maximum schema or enum size on the inspected page, so size acceptance remains unverified. No live Groq request was made; these measurements are local serialization evidence only, not provider acceptance.

### Groq blocker

The host process has no `NEXUSOPS_V1_UNDERSTANDING_PROVIDER` or `NEXUSOPS_V1_UNDERSTANDING_MODEL`. The existing MCP container has a Groq credential, but its active model is `openai/gpt-oss-120b` (not authorized for this assignment) and its image does not contain this checkout’s `ModelGateway` or `model_quota.py`. The approved Qwen model therefore cannot be exercised through the required existing gateway and quota scheduler without changing runtime configuration or bypassing accounting. No Groq request was sent. The repository quota checkpoint reported a TPD hold through `2026-12-13T15:53:13Z`; it had elapsed at inspection, but this does not repair the active runtime/model/scheduler mismatch. The current [Groq rate-limit guidance](https://console.groq.com/docs/rate-limits) confirms organization-level RPM/TPM/RPD/TPD controls; no attempt was made to bypass or reinitialize this state.

Current [Groq Structured Outputs documentation](https://console.groq.com/docs/structured-outputs) lists `qwen/qwen3.8-27b` for Strict Mode and requires all properties required, closed objects, and nullable representations for optional values. It lists object, array, enum, primitive types, and `anyOf`; the local serializer uses these shapes and removes `dependentRequired`, then relies on deterministic application validation. The installed model/provider was not available through the approved gateway path, so Groq-specific evidence is limited to documentation plus local serialization and mocked parser tests; neither a minimal real request nor a production-schema real request has been verified. Strict Mode remains disabled by default. The official [Ollama Structured Outputs documentation](https://docs.ollama.com/capabilities/structured-outputs) describes passing JSON Schema through `/api/chat`'s `format`; [Pydantic JSON Schema documentation](https://docs.pydantic.dev/latest/concepts/json_schema/) was reviewed. The existing model-facing contract is constructed directly as JSON Schema and its trusted resolution path already has typed validation, so no parallel Pydantic proposal model was introduced.

## Ollama compatibility and failure families

Installed model: `qwen3:8b`, digest `500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41`; Ollama reports 8.2B parameters, 40,960-token context, and Q4_K_M quantization. The existing gateway uses `think: false`, `num_predict: 2048`, temperature 0, and a 60-second default timeout. `http://127.0.0.1:11434/api/tags` was read successfully. Baseline and both candidate runs each made 12 calls through the existing native structured-output gateway. All 36 calls returned; outputs were valid enough to reach the existing proposal/parser boundary. This verifies local structured transport compatibility; it does not establish semantic accuracy.

| Failure family | Baseline | Candidate 1 | Candidate 2 | Decision |
|---|---|---|---|---|
| Supporting metric/relationship labels attached to ordinary reads | Present; 2 parser rejections | Repeated in every scenario | Repeated in 11 scenarios | Do not weaken parser or allow irrelevant slots to execute. |
| Wrong operational/reference source | One wrong source/scope; incomplete request guessed rather than clarified | Repeated incorrect reference scope/source | Remained in failed proposals | Keep registry authorization and explicit reference evidence. |
| Grouping and temporal requirements | Group key/date failures remained | No full semantic passes | No full semantic passes | Keep Phase 3 date/field validation. |
| Multi-goal association | Proposal rejected for an extra projection | No complete goal accepted | Proposal rejected for irrelevant registry IDs | Keep ordered goals and deterministic compatibility validation. |
| Ordinary conversation | Exact on baseline | Invalid analytical proposal | Invalid analytical proposal | Candidate prompt is not retained. |

Detailed sanitized proposals, diagnostics, token counts, timing, prompt/schema fingerprints, and exact per-case checks are preserved in `baseline.json`, `candidate.json`, and `candidate-v2.json`.

## Verification and integrity

- Focused semantic-contract and strict-schema checks: **32 passed, 0 failed, 0 skipped**.
- Combined Phase 4 semantic protocol, selection, conversation, SemanticExecution, conversation-session, model-failover, and H.1 tests: **163 passed, 0 failed, 0 skipped**.
- Python compilation for the gateway, evaluation runner, and H.1 tests passed.
- Strict schema serializer/parser tests use a mocked response only; they do not count as Groq compatibility evidence.
- Ollama live development evaluations: **36 model calls total; 36 responses; 0 provider transport failures; exact results as above**.
- No Groq calls, Elasticsearch operations, data changes, workflow changes, production route changes, or deployment were performed.

## Git and next gate

At initial inspection, local `nexusops-v1` and its tracking ref both pointed to baseline `0cee853c223eb631d9f302904000db4775840f3a`. During this work, concurrent DI commits `15f617388a48ad86d67ea04ff2ff9365977eb7b8` (“Close approved intake scope and add bounded physical schema discovery”) and `8dcf0b18e2c16c7a7ec0c1b41b6724b2cd3b2178` (“Route semantic mapping through approved V1 gateway and preserve exact integer types”) appeared on the local branch. An initial remote query failed, so publication was paused. A later independent `git ls-remote` returned `8dcf0b18e2c16c7a7ec0c1b41b6724b2cd3b2178`; the current remote already contains both DI commits. After `git fetch`, the H.1 commit is a direct fast-forward descendant of that remote tip. Only the H.1 commit needs publication. Unrelated Phase 6/7 and local user changes remain unstaged and uncommitted.

Phase 4R-H.1 is **PARTIAL**, not accepted. The Groq call path must be configured with the approved `qwen/qwen3.8-27b` model and the repository quota scheduler before Strict Mode and matched Groq measurements can be completed. The simplified proposal candidate is not ready for Phase 4R-H.2.

## Reproduction

```powershell
python scripts/run_phase4rh1_semantic_eval.py baseline --ollama
python scripts/run_phase4rh1_semantic_eval.py candidate --ollama
python scripts/run_phase4rh1_semantic_eval.py candidate-v2 --ollama
pytest -q --basetemp=.pytest-tmp-phase4rh1 tests/test_phase4rh1_semantic_contract.py tests/test_phase4_semantic_protocol.py tests/test_phase4a_selection.py tests/test_phase4_conversation.py tests/test_semantic_execution.py tests/test_conversation_session.py tests/test_phase4_model_failover.py
```

## Package 1.2 — production model input inspection

Inspected checkout bb023708c and the installed nexusops-local-ui-1 classifier. Intercepted ModelGateway._send before network transport for both providers, using the public example "Count postings." and either no prior shape or {"dataset":"job_postings","operation":"count","filter_fields":[]}. The second input exercises serialization of a controlled shape. Neither sample is a scored conversation. No inference, quota write, deployment or feature switch was needed.

### Input specification and measurements

scripts/run_persian_ui.py:main selects create_v1_app only when enabled. tools/persian_ui/app.py:create_v1_app and build_v1_model_gateway compose ConversationService with authorized understanding settings, a shared QuotaSchedule and HybridModelGateway. tools/conversation.py:respond prepares only the previous read's dataset, operation and distinct sorted filter field names. _respond handles local acts and checks protected identity text before dispatching message.original. tools/agent/model_failover.py:HybridModelGateway.classify forwards context and selects fallback on temporary primary unavailability. tools/conversation_gateway.py:ModelGateway.classify builds two messages, a registry-informed system instruction and the original user text. The 4,096-byte user bound applies before serialization. No transcript or prior filter values appear in that context object.

| Input | System chars / UTF-8 bytes | Schema chars / UTF-8 bytes | Actual serializer body bytes | Property / required occurrences | Enums / values |
|---|---:|---:|---:|---:|---:|
| Fresh Groq best effort | 17357 / 17364 | 11789 / 11789 | 30865 | 29 / 11 | 16 / 535 |
| Fresh Ollama native | same | same | 30786 | same | same |
| Prior shape, Groq | 17761 / 17768 | 11845 / 11845 | 31337 | 30 / 11 | 17 / 536 |
| Prior shape, Ollama | same | same | 31258 | same | same |
| Fresh Groq strict representation, checkout only | 17357 / 17364 | 12201 / 12201 | 31276 | 29 / 29 | 16 / 543 |
| Prior shape, strict representation, checkout only | 17761 / 17768 | 12289 / 12289 | 31780 | 30 / 30 | 17 / 545 |

All sizes are measurements. Body uses the gateway's json.dumps(payload).encode() convention, including ASCII escapes and whitespace. Schema uses default JSON separators. H.1 used compact canonical JSON for its reported sizes. The catalog JSON segments in the prompt occupy 1,686 reference, 4,677 operational field, 4,587 metric and 1,170 relationship bytes. Context JSON occupies 0 or 70 bytes in these samples. Nine operations share one object. Full operation names and per-path enum counts are in reports/phase4r-h1/package12-runtime.json and package12-checkout.json. The five largest fresh enums are selectable fields (165), filter fields (156), group keys (104), sort fields (35) and metrics (21).

### Evaluation comparability and provider requirements

Provider-specific compatibility requirement. ModelGateway.classify sends Groq qwen/qwen3.8-27b a named response_format.json_schema, strict false by default, temperature 0, max_tokens 2048 and no thinking override. Native Ollama qwen3:8b receives the same schema under format with stream false, think false, temperature 0 and num_predict 2048. Both captured system prompts and all tabulated best-effort measurements match across the installed and checkout versions. The installed module lacks groq_strict_schema. Strict figures use the checkout conversion on a captured schema without enabling strict mode.

Demonstrated defect in evaluation fidelity. scripts/run_phase4rh1_semantic_eval.py:run calls the same settings loaders and classifier but constructs ModelGateway(settings) with no shared quota, no hybrid routing, and no prior-turn context. Package 1.1 verified the UI has the authorized primary configuration while the host runner lacks it. The historical explicit Ollama baseline is comparable for isolated fresh fallback calls: its prompt hash matches, and its observed mean input was 3739.9 tokens across 12 different texts. It had 8 gateway accepts, 5 frozen subset matches and 2 planner-ready replays. The modified candidates measure only their respective experimental inputs. No historical figure here measures hybrid routing, contextual turns, live strict compatibility or end-to-end accuracy. The Package 1.1 connectivity prompt has different content. No current token estimate is substituted for usage.

### Semantic responsibilities and findings

| Information | Current source | Necessary for LLM | Deterministically derivable | Existing component | Supporting evidence and classification |
|---|---|---|---|---|---|
| Operation, goal association, requested grouping/projection | User language | Yes | Intent label after operation selection | ModelGateway.classify | operation_intents maps nine operations. Required semantic complexity |
| Source, polarity, time phrases, limits | User wording | Yes, including literal evidence | Validate spans, resolve periods and bounds | conversation_semantics.resolve_goal | Pairs date_span with date_field and validates explicit limits. Required semantic complexity |
| Dataset scope and allowed fields | Operational contracts, registered reference profiles, user wording | Select applicable meaning | Check per-dataset permissions and field roles | dataset_registry.resolve_scope and resolve_goal | Global role enums alone cannot validate a dataset-specific read. Required semantic complexity |
| Metric meaning and denominator | metric_registry.METRIC_REGISTRY and user wording | Yes for disambiguation | Version, required inputs and formula after selection | ModelGateway.classify metric_catalog and resolve_goal | Recorded-skill and all-posting denominators differ. Required semantic complexity |
| Relationship identity and physical keys | semantic_relationships.get_relationship | Interpret requested connection | Both key lists and endpoints after ID selection | ModelGateway.classify relationship_catalog | Keys are in the registry. Benefit of removing them from the prompt is an unverified hypothesis |
| Prior shape and continuation | Conversation.respond plus current utterance | Interpret refinement | Prior dataset, operation, field names | ModelGateway.classify_with_context | Only contextual requests add continuation. Required semantic complexity |
| Intent, metric version, normalized periods, grounded entities, readiness | Proposal plus local validation | User meaning only | Yes, subject to grounding and authorization | conversation_semantics.resolve_goal and SemanticRequest | Trusted contract records resolved_goals, filters, versions and unresolved periods. Required semantic complexity |
| Property spellings and enum identifiers | Prompt tail, catalog and schema | Schema carries spellings | Yes | ModelGateway.classify messages and schema | Goal names, dialogue labels and required keys repeated in prose. Demonstrated redundancy |
| Limit and span instructions | Multiple sentences in system prompt | Explicit number and evidence needed | Pair validation | ModelGateway.classify and resolve_goal | The same pairing and omission rule appears twice. Demonstrated redundancy |

Demonstrated defects, tools/conversation_gateway.py:ModelGateway.classify unless indicated:

- Prompt offers output_fields while the closed schema, operation allowlist and select branch only admit fields. tools/conversation_semantics.py:resolve_goal still recognizes the downstream spelling.
- Flattening branch properties admits a projection on count or a relationship ID on metric. The parser then rejects it as operation_incompatible_fields. The first historical baseline case records precisely this count/fields failure. Flattening also overwrites retrieve's maximum limit of 100 with 500 and the earlier date-field enum with a plain string.
- Top-level schema requires goals and reply. Parser defaults absent goals to [] and absent reply to None. It limits reply length to 4000, which the wire schema does not express. A successful provider schema check alone cannot certify semantic readiness.
- Context exposes continuation globally, while the parser permits it only on count. Date span/field pairing is checked in resolve_goal and only the limit pair is encoded by dependentRequired.
- Strict conversion (groq_strict_schema) requires every property and represents unused slots as null, while the common prompt tells the model to omit unused keys. normalize_strict_goal_nulls removes nulls before operation validation and dependentRequired is removed from the strict representation. Provider-specific compatibility requirement for required/nullable shape; demonstrated inconsistency in the omission instruction. Acceptance on the live strict endpoint remains unverified.

Unverified hypothesis: total size or any single catalog causes semantic failure. Both shortened H.1 candidates regressed and changed multiple factors. Repeated syntax is demonstrated; the effect of deleting it is unmeasured.

### Package 2 engineering recommendations

1. Correct the evaluation entry point first. In the authorized runtime use the existing build_v1_model_gateway with both task loaders and QuotaSchedule on the existing shared checkpoint. Exercise the same conversation context preparation for multi-turn comparisons. Capture each leg's payload and actual model/usage and record fallback reason. Keep explicit fallback-only experiments labeled. Preserve frozen labels and historical results.
2. Align projection vocabulary, required envelope handling, date and limit constraints, and strict-mode instructions with their validators. Verify count-with-projection, metric-with-relationship, missing envelope keys, null optionals and contextual continuation using offline proposal replay before measuring provider behavior.
3. Trial removal of duplicated property lists and repeated limit prose separately. Preserve scope, protected identity checks, bilingual source spans, denominator distinctions, authorized context and operation-specific field checks. Compare fresh and contextual cases on matched providers before attributing changes to prompt size.

## Package 1.3 — independent raw semantic evaluation

Package 1.3 scored all 36 historical Ollama goal snapshots with the frozen labels unchanged and filled the missing baseline Groq observations through the installed authorized hybrid gateway and shared quota checkpoint. All 12 fresh responses came from Groq primary. No fallback or infrastructure failure occurred. The fresh arm matched the H.1 baseline prompt and canonical schema fingerprints. The historical runner retained goals and diagnostics but did not retain dialogue acts or replies, so the baseline ordinary case is excluded from complete-match scoring.

| Arm | Complete raw semantic match | Passed gateway parser |
|---|---:|---:|
| Ollama historical baseline | 5/11, one unscorable | 8/12 |
| Ollama historical candidate 1 | 1/12 | 0/12 |
| Ollama historical candidate 2 | 4/12 | 1/12 |
| Groq fresh baseline via hybrid, primary only | 4/12 | 12/12 |

The Groq arm omitted all three publication time restrictions and both skill constraints in the include/exclude count. The historical Ollama baseline preserved the skill constraints and had a separate count with correct semantics that the parser rejected for a projection. See reports/phase4r-h1/package13-assessment.md for individual results, eligibility, missing historical evidence and Package 1.4 investigation candidates, and package13-fresh.jsonl for provider contents and routing. No parser or resolver changes were made. This sample provides no general model acceptance finding.

## Package 1.4 — production parser diagnosis

Replayed 36 partial historical goal captures and 12 complete fresh model contents without provider calls. All 48 reproduced the archived parser disposition. Historic dialogue and reply remain unobservable. Offline controls (26) distinguish schema acceptance, gateway field checks and typed resolver eligibility. The current schema permits surplus fields on count, and the gateway rejects them. Gateway acceptance also permits some schema-invalid envelopes and enum values in controls. Captures demonstrate no material constraint discarded during parsing. Fresh omissions are already present before parsing. Rank passes paired date slots through the gateway but fails the downstream intent/operation check before date resolution. See reports/phase4r-h1/package14-assessment.md and package14-replay.json for matrices, eligibility, field diffs, and Package 2 recommendations. No production behavior changed.

## Package 1.5 — resolver, grounding and planner readiness

Accounted for all 48 prior observations. Sixteen analytical cases were eligible and contained 20 resolver goals. Eight obtained typed anchors. Five cases compiled a complete plan. Three of those five preserved the original meaning and two were broader counts whose constraints were omitted before resolution. Thirty offline controls and the fixture execution boundary checks reproduced the expected behavior with zero LLM calls and zero Elasticsearch requests. The accepted paired-date rank proposal fails before temporal processing due to the independent gateway and resolver intent/operation definitions. The conversation exclusion guard misses the standalone exclude form, as shown by the fresh capture and matched without/exclude controls. Existing scope and protected-field safeguards were exercised. No material constraint loss was observed in resolved captured anchors. See reports/phase4r-h1/package15-assessment.md and package15-replay.json for per-case evidence, the operation matrix, control outcomes and Package 2 recommendations. No production behavior changed.

## Package 1.6 — consolidated diagnosis and Package 2 backlog

Package 1 diagnosis is complete. The [48-observation matrix](../../reports/phase4r-h1/package16-matrix.md) preserves the unscorable historical dialogue and assigns an exclusive earliest cause per observation. The [root-cause inventory and four implementation increments](../../reports/phase4r-h1/package16-backlog.md) distinguish raw model failures from parser defects and downstream limits. The first implementation increment protects against the two demonstrated broader read plans. Contract and structural validation, rank handoff, and aligned evaluation/provider verification follow. The unchanged original thresholds and full 300-case A–N acceptance remain binding. No experiment was rerun and no production code or configuration changed. Phase 4 acceptance remains open.

## Package 2.1 — material constraint preservation

Q2-01 passed the limited deterministic execution gate. The [implementation record](../../reports/phase4r-h1/package21-assessment.md) and [versioned evidence](../../reports/phase4r-h1/package21-execution.json) compare the pinned published Package 1 boundary and the current conversation path. The two archived broader counts went from two analytical reads to zero. Across 50 additional controls, all 26 supported controls executed and all 24 unsafe or incomplete controls were blocked. The final affected regression suite passed 359 tests with zero failures and skips. The existing parser, model contract, resolver, and authorized execution path remain in place. No live inference, Elasticsearch request or deployment occurred. Phase 4 remains open, and the next increment is contract consistency.

## Package 2.2 — semantic contract consistency

The [assessment](../../reports/phase4r-h1/package22-assessment.md) records the shared operation definition, nine-operation matrix and standard JSON Schema validation. The 48 historical dispositions were reproduced. The current schema rejects all 27 incompatible archived proposals that the old schema advertised as valid. All nine valid operation controls pass and all seventeen invalid controls are rejected. Package 2.1 still blocks both broader captures and every unsafe deterministic control. The affected regression suite passed 418 tests. One authorized count smoke on each approved model returned HTTP 200 and passed the parser. Strict Mode remains an unactivated opt-in with offline coverage; live adoption is scheduled for Package 2.4. Package 2.3 ranking work and Phase 4 acceptance remain open.

## Package 2.3 — operation and resolver consistency

The [assessment](../../reports/phase4r-h1/package23-assessment.md) records the shared operation definition and all nine handoff controls. A complete temporal rank now compiles as semantic rank, retaining count direction, result limit and the normalized publication bounds. Execution uses the existing bounded composite grouping path and withholds ranking if evidence is incomplete. Six wire snapshots were byte-identical to Package 2.2. All 48 archived parser dispositions and Package 2.1 guards reproduced. All 21 Phase 5 contracts and their implementations were preserved. Live read-only checks matched independent results for unrestricted rank, 2024 rank, 2024 grouping and demand_count over synthetic postings. The regression selection passed 543 tests. Package 2.4 provider evaluation remains next, and Phase 4 acceptance remains open.
