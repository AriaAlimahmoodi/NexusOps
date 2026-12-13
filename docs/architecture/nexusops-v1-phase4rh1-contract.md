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
