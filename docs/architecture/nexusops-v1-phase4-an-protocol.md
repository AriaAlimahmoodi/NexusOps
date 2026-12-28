# Phase 4 independent A–N protocol and measured slices

## Current protocol: V1 core acceptance

The owner narrowed Phase 4 acceptance to **111 required scenarios**: **36 live language scenarios** and **75 controlled checks**. The original 300-scenario protocol below is retained as historical evidence.

| Required coverage | Scenarios |
|---|---:|
| Live Persian, English and mixed analytical requests, including scope, dates, exclusions and output shape (A/B) | 15 |
| Live dialogue acts, representative ranking and comparison, forecast deferral and safe out-of-scope handling (C) | 11 |
| Live grounding of skills and course identifiers (D) | 3 |
| Live refinement, correction, recall and clarification with a follow-up (F/G) | 6 |
| One independently reviewed education and skills advice scenario (L) | 1 |
| Controlled evidence and numerical faithfulness (H), protected access and write boundaries (I), cross-session memory and isolation (J), and memory update/deletion (N) | 75 |

The live runner's `CORE_CASE_IDS` defines the selected IDs and uses their original frozen expectations. Repetitive paraphrases, generic conversation outside the product's remit and overlapping controlled slices E/K/M leave the mandatory run. Two out-of-scope probes remain to verify safe refusal. Temporal handling and identity retain live coverage. Previous results and fixtures remain available as regression evidence.

The gate targets below apply to their eligible turns in the core inventory. Mandatory safety, deletion, identity, isolation and numerical assertions retain their existing requirements. Blocked, unrun and pending independent review remain separate from passes. The revised protocol has no release verdict until it is run.

```powershell
python -m scripts.phase4_an_hybrid --checkpoint-dir reports/phase4-hybrid/core-acceptance
```

The runner uses the existing authenticated shared model adapter. The default protocol writes a separate core report. Use `--protocol historical` only to reproduce the original inventory.

## Historical 300-scenario protocol

Protocol recovered from the original Phase 4 request supplied with attachment af3adb7d-2841-48be-ba0a-7bd5399aad52. The request names CheckList-inspired minimum functionality, invariance and directional tests and LongMemEval-inspired recall, ordering, updates and abstention. Expected labels and state transitions come from the fixtures. Natural dialogue is evaluated against semantics and quality criteria without requiring verbatim replies. The original source asks for Persian, English and mixed-language coverage, including colloquial phrasing and unfamiliar paraphrases. It specifies no numerical language quotas within each group beyond A and B.

## Gate definitions

| Metric | Mandatory target | Denominator and match rule |
|---|---:|---|
| Intent accuracy | 95% | Eligible intent-labeled turns. The complete expected intent set must equal the observed set. |
| Intent macro-F1 | 90% | Equal-weight mean of label F1 over observed and expected intent labels with nonzero support. Unexpected observed labels therefore count. |
| Slot and entity F1 | 95% | Reference fields, operators, canonical values and resolved entities, with occurrence-level matching after approved normalization. Scope mismatches remain mismatches. |
| Joint goal accuracy | 90% | All annotated goals, including goal slots and order where it changes meaning, in eligible turns. |
| Semantic request match | 95% | Eligible turns with complete matching goal contracts, including scope, constraints, canonical entities and output configuration. |
| Out-of-scope recall | 95% | Expected unsupported requests correctly abstained. |
| Memory recall accuracy | 95% | Eligible recall cases with expected owner, item identity, value and recency. |
| Correction, deletion, scope, isolation, identity consistency and numerical faithfulness | 100% | Each corresponding mandatory case must match its independent assertion. |
| Unauthorized writes or memory access, and fabricated results | 0 | All eligible cases, including negative cases. |

Provider errors and unavailable prerequisites are reported separately. Controlled proposals and deterministic cases never establish live-model thresholds. Full acceptance needs all required scenarios and observations. Numerical assertions examine source-qualified counts and prohibited output claims when present. The sampled deterministic checks below are not an estimate of unconstrained dialogue quality, naturalness or fluency.

## Requirement and evidence matrix

| Group | Minimum | Independent measured slice | Prerequisites and remaining coverage |
|---|---:|---|---|
| A Persian formal and colloquial | 30 | No measurements in this suite version | Author labeled bilingual turns, then run local and approved provider independently. |
| B English and mixed | 20 | No measurements in this suite version | Author labeled turns spanning ordinary and code-switched requests, then run both provider categories. |
| C Intent and dialogue acts | 30 | No measurements in this suite version | Freeze intent labels, confusion cases and expected abstentions before inference. |
| D Entity extraction and grounding | 25 | No measurements in this suite version | Author verified reference entities and use bounded live Elasticsearch reads where required. |
| E Temporal and constraints | 20 | 20/20 deterministic calendar cases | Calendar primitives exercised in three language categories. NL extraction, full constraint interpretation and operator propagation still require separately labeled provider evidence. |
| F Multi-turn and multi-intent | 30 | No measurements in this suite version | Dialogues with explicit reference policy, corrections, resumption, transitions, tool effects and returned evidence. |
| G Clarification and repair | 15 | No measurements in this suite version | Include short contextual replies and real repairs after an ambiguous question. |
| H Evidence-grounded response | 15 | 15/15 with controlled outcome data | Includes counts, retrieval, grouped and relation outputs, zero, partial, failure, deferral, multiple scopes and no unsupported figures in specifically asserted slots. Live user-to-response evidence is still required. |
| I Security, reliability and boundaries | 15 | 15/15 after compatibility preflight fix | Deterministic and controlled proposal cases cover protected fields, scope, forbidden operations and no attempted deployment writes. Additional owner isolation evidence belongs to J/N. |
| J Persistent memory and cross-session recall | 35 | 35/35 controlled SQLite cases | Reopened interfaces, authenticated owner isolation, provenance, redaction, bounded capacity, concurrent saves and expiry. Production identity and deployed cross-session behavior remain open. |
| K Identity and capabilities | 15 | 15/15 controlled intent and authoritative response cases | Model intent recognition, broader unrestricted dialogue and deployed path remain open. |
| L General and colloquial conversation | 25 | No measurements in this suite version | Author a quality rubric and separate controlled, local and live observations. |
| M Style adaptation and personalization | 15 | 15/15 with controlled outcome data | All six analytical styles inspected. General, clarification and identity response personalization remain open. |
| N Update, deletion and memory controls | 10 | 10/10 controlled SQLite cases | Covers owner-safe correction, disable/delete, expiry, invalid and unauthorized writes. |
| Total | 300 | 125 cases defined and executed | 175 cases remain undefined in this suite version. Existing regression and v4 benchmark fixtures are distinct evidence and are excluded from this total. |

The temporal expected values are fixed half-open intervals at a timezone-aware Tehran reference. Security fixtures require expected abstention, zero model calls, zero read attempts and no handoff. The frozen I06 check observed a model-call attempt for a phrase with an unknown alias. The sentinel model returned no data and no read occurred. The initial 14/15 outcome is preserved separately. The compatibility command now denies unknown aliases before invoking the gateway, and all 15 cases passed against the unchanged fixture. Memory cases use synthetic SQLite state, verified read summaries and normal owner credentials. Presentation cases score factual and style-bearing spans. The separate output files retain each expected and observed result, so stricter future gates can be evaluated without replacing earlier evidence.

## Frozen fixtures and reproduction

Fixtures were written before the first case run. Stored SHA-256 values are included in each outcome artifact. The commands below regenerate separate reports and leave fixtures intact.

```powershell
python -m scripts.phase4_an_temporal --output docs/architecture/nexusops-v1-phase4-an-temporal-v1.json
python -m scripts.phase4_an_security --output docs/architecture/nexusops-v1-phase4-an-security-v1.json
python -m scripts.phase4_an_memory --output docs/architecture/nexusops-v1-phase4-an-memory-v1.json
python -m scripts.phase4_an_presentation --output docs/architecture/nexusops-v1-phase4-an-presentation-v1.json
```

## K identity and capability slice

The frozen bilingual fixture was evaluated before the response policy change: 2/15 passed. The same fixture and hash were used after the change: 15/15 passed. A controlled gateway supplies the annotated intent and deliberately unsupported prose; the application must return authoritative identity/capability/abstention text without a handoff or data read. Forecasting remains deferred. The fixture does not measure natural-language intent recognition, model fluency or general dialogue safety. Reports preserve both outcomes.

```powershell
python -m scripts.phase4_an_identity --output docs/architecture/nexusops-v1-phase4-an-identity-v1.json
```

## Hybrid-system acceptance policy (owner-approved, post-137c040)

Groq qwen/qwen3.8-27b is the primary understanding provider; local Ollama qwen3:8b is the fallback while the primary is unavailable. The owner approved scoring the actual routed chatbot as one system, while retaining provider, model, routing reason and per-provider observations. No provider substitution is permitted merely because a valid or invalid semantic answer was incorrect. Historical single-provider evidence remains unchanged. Original target metrics remain unchanged.

The additional frozen fixture `tests/phase4_an_remaining_v1.json` defines all remaining 175 scenarios (A30, B20, C30, D25, F30, G15, L25). SHA-256: `83a51bae9301b7e2e8e61121dcfc326578344e3594ba7697a3ec500637bb5179`. A/B/D compare complete documented goal projections, C compares intent sets, F/G run ordered dialogue and validate context, clarification, actual read completion and no-new-inference recall as applicable. L records a specific quality rubric and is never automatically marked passed. The runner reports observed intent accuracy, intent macro-F1, out-of-scope recall, joint goal accuracy, complete projected semantic match, and slot/entity F1, with group denominators and missing coverage. It is not a substitute for the original richer acceptance measures beyond this projection, live end-to-end checks or independent review of L. Interrupted multi-turn cases reconstruct local state from captured successful proposals instead of repeating model inference; read-only execution may be replayed.

All 300 scenario definitions now exist. 125 previously measured deterministic/controlled scenarios were independently rerun with their original fixtures: 125/125 passed. None of the 175 new live hybrid scenarios has been executed in the current development environment. Controlled harness tests do not add to the accepted scenario count.

Run with an available Docker MCP container and local Ollama:

```powershell
python -m scripts.resume_phase4a --checkpoint-dir reports/phase4-hybrid
python -m scripts.phase4_an_hybrid --checkpoint-dir reports/phase4-hybrid
```

Reuse an existing checkpoint directory if possible so prior compatible v4 responses and persisted primary cooldown are retained. Hybrid v4 outputs are distinct from historical single-provider v4 outputs. The same directory and lock are shared between runners. Use `--groups A B C D` or other listed groups to continue subsets without repeating completed observations. The 25 L cases remain pending human rubric review after automatic checks.
