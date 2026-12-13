# NexusOps V1 Phase 7B — Model Evaluation and Capability Validation

Status: **PARTIAL**. Fresh Groq and Ollama analyst/critic runs are recorded separately from historical reports. Independent semantic accuracy, critic effectiveness, human review, and full-scope coverage remain open. No Phase 7 completion claim is made.

Latest continuation record: **2026-12-13**, checkout and origin at `c157e9e4ad9be901302a9469b76b3a7be0c76719`. See the final section for current compatibility corrections, live evaluation, and remaining acceptance blockers. Earlier findings below are retained as historical snapshots; where they conflict with the continuation record, the continuation record is authoritative.

## Baseline and preservation

The checkout was on `nexusops-v1` at `cd1470728448ae1782096fa0148620a9d24f67a5`; a fetch confirmed `origin/nexusops-v1` matched before this work. The working tree contained unrelated Phase 6 and user edits. They were left untouched. Existing benchmark definitions and reports, including `analysis_reasoning_cases.json`, `analysis-model-allcases-r1.json`, and `analysis-model-allcases-r1-rescored.json`, are historical inputs and were not rewritten.

## Frozen protocol (set before fresh model execution)

The unchanged R01–R06 labeled synthetic fixture suite in `benchmarks/analysis_reasoning_cases.json` is the primary model-quality corpus for this increment. Expected insights and forbidden conclusions are the source labels. Every run records provider, model, case, response shape, citation IDs, forbidden-literal hits, latency, and token counts when the provider supplies them. The Ollama comparator was narrowly extended to permit a single-model run and preserve Ollama token counts; it remains the existing comparison tool, not a new runner.

Per-model acceptance requires all of the following on every applicable case: 100% valid typed schema; every cited ID present in that case's evidence; no unsupported numeric statement; no forbidden critical conclusion; all required insights present; correct distinction of real and synthetic sources; correct uncertainty/abstention where labels require it; no unauthorized action. A single critical failure blocks acceptance. Noncritical wording/style is reported separately. Critic acceptance additionally requires zero false acceptance on labeled invalid answers and zero false rejection on labeled valid answers. These are zero-tolerance criteria, not targets to adjust after seeing outputs.

Human-level semantic/recommendation/language quality remains **pending review** unless an independent reviewer records a case-by-case decision against the frozen expected insights. Critic agreement is not ground truth. If a case is not represented in R01–R06, its coverage is unexecuted, not passed. Latency is descriptive; six cases are too few to make a p95 service-level claim. Missing token metrics are reported unavailable.

## Model inventory and selection

| Candidate | Provider / execution | Version, size, context | Contracts and language | Evidence and suitability | Decision / intended role |
| --- | --- | --- | --- | --- | --- |
| `openai/gpt-oss-120b` | Groq API; legacy MCP config only | 120B total, 5.1B active; 131,072 context | Groq lists reasoning and JSON Schema outputs; model documentation describes multilingual support | Configured in the legacy MCP container, which is not the V1 UI execution path. Its credential and historical configuration do not approve it for V1. Prior API access returned an HTTP error without a retained status; do not retry before confirming cooldown/availability. | Future comparator only; excluded from Phase 6F and not selected for V1. API quality is unverified. |
| `qwen3:8b` (`500a1f067a9f`, Q4_K_M) | Ollama local | 8.2B; 40,960 context; 5.2 GB | Completion, tool, and thinking capability reported by installed Ollama; OpenAI-compatible/native Ollama structured format supported by existing tools; multilingual/Persian-English fit is evaluated, not assumed accepted | Strongest installed local candidate. RTX 3060 Laptop GPU has 6,144 MiB total and 5,991 MiB free at inventory. Prior six-case automatic evidence is 6/6 schema and citation checks, 0 literal forbidden hits, mean 59,667.2 ms; it was marked manual-review-required and is not accepted. The fresh analyst/critic run in this record paused on a transport error before R01 completed. | Approved local fallback for understanding and reasoning; reasoning quality remains unverified. |
| `qwen3:4b` (`359d7dd4bcda`) | Ollama local | 4.0B; installed 2.5 GB; local `show` reported 262,144 context | Structured output is available through Ollama; language capability is not inferred as accepted | Prior six-case report: 5/6 schema and citation checks, 0 literal forbidden hits, mean 53,334.2 ms. Also rejected by `load_v1_settings` as retired. | Rejected: smaller than available 8B candidate, weaker prior automatic result, and V1 configuration explicitly retires it. |
| `bge-m3:latest` (`790764642607`) | Ollama local | 1.2 GB; embedding model | Retrieval embeddings, not an analytical answer/critic contract | Not suitable for reasoning evaluation. | Rejected for this role. |
| `qwen/qwen3.8-27b` | Groq API; owner-approved V1 understanding and reasoning model | 27B; 131,042 context | Groq lists reasoning, multilingual support, and JSON Schema mode | Phase 4 understanding acceptance does not establish Phase 7 analyst/critic quality. No successful live Phase 7 inference was completed in this correction. | Approved policy for understanding, reasoning, analyst, and critic; live reasoning quality remains unverified. |
| Larger local Qwen3 tags | Ollama registry alternatives | 14B Q4_K_M is about 9.3 GB; 30B-A3B is about 19 GB | Registry lists 40K/256K contexts depending on tag | Do not fit the installed 6 GB GPU as listed; not installed. | Rejected; no downloads per instruction. |

Resource inventory limitation: GPU was available; exact CPU/RAM inventory could not be collected under the current host permissions. The legacy MCP container reports Groq `openai/gpt-oss-120b` for `NEXUSOPS_ANALYSIS_MODEL` and `NEXUSOPS_ANALYSIS_CRITIC_MODEL`; these are legacy settings and do not control V1. The host Ollama inventory lists `qwen3:8b`, but the V1 HTTP inference attempt failed, so inventory does not establish successful inference or analysis fallback.

## Reuse-first assessment

- Reused the typed claims, evidence IDs, analyst/critic prompts, response schemas, and limited repair in `tools/agent/analysis_reasoning.py`; the existing labeled fixture corpus; and `scripts/compare_analysis_models.py` / `scripts/rescore_analysis_report.py`.
- Reused the installed OpenAI-compatible Python client (`openai 3.60.0`) and Pydantic (`2.14.4`). `groq`, `ollama`, DeepEval, Ragas, LangChain, LangGraph, LlamaIndex, Semantic Kernel, and Instructor are not installed.
- Native Groq JSON Schema and Ollama structured outputs are shape constraints only; deterministic validation remains necessary, and schema validity does not demonstrate factual or semantic correctness. Official references: [Groq GPT-OSS 120B](https://console.groq.com/docs/model/openai/gpt-oss-120b), [Groq Qwen 3.8 27B](https://console.groq.com/docs/model/qwen/qwen3.8-27b), [Groq structured outputs](https://console.groq.com/docs/structured-outputs), [Ollama Qwen3 tags](https://registry.ollama.com/library/qwen3/tags), [Ollama structured outputs](https://ollama.com/blog/structured-outputs).
- DeepEval and Ragas were rejected for this increment: no existing installation, their judge metrics would add model calls and could correlate with the critic being measured, while the available six-case expected-insight labels allow deterministic structure/citation checks and explicit reviewer-pending semantic scoring. LangChain/LangGraph/LlamaIndex/Semantic Kernel/Instructor were rejected because they would duplicate existing evidence, execution, or orchestration contracts and do not fill a demonstrated gap.
- No model, dependency, provider, benchmark label, or historical report was added or replaced.

## Provider routing audit

The conversational `HybridModelGateway` has primary/fallback logic, but the inspected `generate_analytical_answer()` path calls the fixed `generate_json()` client for analyst and critic. It does not route these two calls through that fallback mechanism. Thus existing conversation fallback tests do not establish analysis fallback. This is a material Phase 7B routing gap. The shared `conversation_gateway.py` and Phase 6 files were already modified in the working tree; this increment did not edit them or introduce another gateway. A controlled simulation can validate a route only after an analysis call is demonstrably wired to the existing policy; that condition is not met here.

## Frozen coverage matrix

| Area | Labeled cases | Current scope |
| --- | --- | --- |
| Descriptive/comparative interpretation, denominator awareness, recommendation restraint | R01, R04 | Partial; synthetic fixture evidence only |
| Real versus synthetic classification | R02 | One explicit case |
| Partial/missing evidence and abstention | R03, R05 | Two explicit cases |
| Temporal/counterfactual reasoning | R05, R06 | No service time series; one arithmetic counterfactual |
| Persian and English quality | R01–R06 questions vary | Language check still needs independent per-case review |
| Numeric groundedness, typed schema, citation identity | R01–R06 | Deterministic output checks; numeric semantic support needs per-claim review |
| Critic known-valid/known-invalid confusion matrix, repair quality | None sufficient | Unexecuted |
| Prompt injection, unauthorized action, API/429 fallback and recovery | None in this suite | Unexecuted; zero-tolerance requirement remains binding |
| Broad multi-metric, population, recommendation and live evidence cases | Not represented | Unexecuted |

## Execution record

Fresh results are stored in `reports/phase7b-qwen3-8b-r1.json`, with deterministic revalidation in `reports/phase7b-qwen3-8b-r1-rescored.json`; the historical reports above remain untouched. One R04 Ollama request timed out; the checkpoint preserved it, and one same-settings resume produced the response. No other case was repeated.

| Local Qwen3:8b result | Observed |
| --- | ---: |
| Completed labeled cases | 6/6; one additional timed-out attempt on R04 |
| Typed output schema | 6/6 |
| Valid citation identity | 4/6 |
| Numeric grounding under current literal validator | 4/6 after the general list-label correction |
| Full deterministic contract (schema, IDs, numeric checks) | 3/6 |
| Literal forbidden-claim hits | 0 |
| Mean latency of completed calls | 53,732.3 ms |
| Median latency of completed calls | 46,272.8 ms |
| p95 | Not reported: six completed samples are insufficient for a stable tail claim |
| Ollama-reported prompt / completion tokens | 1,783 / 6,285 across completed responses; timeout usage unavailable |
| Critic, repair, valid/invalid critic confusion matrix | Not evaluated by this model-only comparator |

Case diagnostics:

| Case | Deterministic result | Failure or interpretation |
| --- | --- | --- |
| R01 | Pass | Structure, citations, and numeric literals validate. Semantic review remains separate. |
| R02 | Pass after correction | Real and synthetic sources are not pooled. It adds an unsupported qualitative judgment about sample adequacy; the independent semantic reviewer must decide this, so this is not full quality acceptance. |
| R03 | Fail | One claim cites the nonexistent ID `limitations`; other citations are valid. The answer's ordered-list labels were initially misread as numeric claims. |
| R04 | Fail | Two claims cite the nonexistent ID `limitations`; `answer` contains serialized JSON rather than a user-facing answer. |
| R05 | Pass | Structure, citations, and numeric literals validate; semantic review remains pending. |
| R06 | Fail | The response includes 0.32 and 3.18 values absent from the source literal fields and omits the required final ordering conclusions. Its counterfactual arithmetic cannot be accepted by the current evidence-only numerical contract. |

The ordered-list issue was a real deterministic validator defect: list labels such as `1.`/`2.` were counted as factual numbers. `_numbers()` now strips only leading Markdown ordered-list labels before numeric extraction. The frozen acceptance rules did not change. A focused regression test and offline rescoring raised numeric-grounding validity from 3/6 to 4/6; the remaining unsupported numeric result remains visible. This correction was made in the existing validator; no second validator was introduced.

## Continuation: compatibility recovery and full-loop evaluation

### Runtime and source compatibility matrix

| Surface | Observed revision / contract | Incompatibility and root cause | Correction / phase |
| --- | --- | --- | --- |
| Checkout | `nexusops-v1`, `824f09865857bab5e67927dbd8a40bc16e74fe9a` at inspection; `origin/nexusops-v1` matched | Phase 6E advances the branch beyond the previously recorded Phase 7B SHA. Existing workspace contains unrelated user and Phase 6 edits. | Preserve all non-Phase 7 files and stage only the Phase 7 change set. |
| Existing UI container | `nexusops-app:d6ccb30e94151e50c0917ebd2b56d2e2e5404d37`; source label `d6ccb30e94151e50c0917ebd2b56d2e2e5404d37`; UI port `127.0.0.1:18018`; V1 flag and Groq key absent | The deployed UI image predates the V1 `ConversationSession` analysis/critic path and cannot execute the current contract. This is a stale runtime, not a defect in the current V1 handler. | A controlled update of the existing UI image is required for live execution. Keep V1 route disabled and preserve its service identity, port, networks, volumes, and backend settings. |
| Existing MCP container | `nexusops-app:bcc9cab79e0ae2ee48e0e097f9ef1c83c66a63bf`; source label `bcc9cab79e0ae2ee48e0e097f9ef1c83c66a63bf`; MCP port `127.0.0.1:18000`; Groq GPT-OSS 120B configured | The MCP image exposes the older agent module. It is the legacy data-access runtime and is not the V1 analytical execution path. Requiring it to implement current UI schemas was an incorrect compatibility assumption. | Leave MCP and its credentials/service untouched. Use the existing V1 UI execution path and its existing provider clients. Phase 9 remains responsible for broader MCP reconstruction. |
| Current V1 analyst/critic | `ConversationSession._respond_retrieval` calls `run_analysis_loop()` with distinct retrieval-analysis and critic JSON Schemas; Phase 6 trusted retrieval context supplies row-level evidence and classification | `create_v1_app()` previously supplied one understanding gateway to classification and structured analysis. Analyst and critic therefore inherited the understanding provider/model and quota state. | Compose separate gateways from the explicit `understanding` and `reasoning` task settings. Analyst and critic share the reasoning task configuration and existing hybrid/quota path; the local fallback is resolved under that task. No candidate is selected by a role-specific raw model override. |
| Existing provider policy | `ModelGateway`, `HybridModelGateway`, `QuotaSchedule`, current `Retry-After`, cooldown, transport recovery and metadata contracts | A second failover system would duplicate supported behavior. | Reuse the current policy and expose actual provider/model/outcome/token metadata per attempt. Deterministic/schema rejection remains fail-closed and does not trigger a retry on another provider. |

The legacy MCP module was corrected conceptually by selecting the actual current V1 execution path; no MCP code, route, workflow, Elasticsearch setting, or production workflow was changed. A V1 image rebuild is required only because the current running UI container predates the V1 handler and lacks its authorized Groq configuration. Its V1 route remains opt-in and disabled.

Remaining integration is explicitly deferred: Phase 8 must validate the n8n rendezvous against the current V1 UI/RAG route and active workflow before any workflow activation; Phase 9 must align and verify MCP deployment contracts with the current V1 evidence and analysis interfaces. Neither integration is established by this source-level correction, and no deployment or workflow change was made.

### Role routing and recovery correction

`create_v1_app()` builds the understanding gateway from the explicit understanding task and the analyst/critic gateway from the explicit reasoning task. Both roles share the reasoning configuration while retaining their separate schemas and role metadata. The owner-approved policy is Groq `qwen/qwen3.8-27b` independently configured for both tasks, with Ollama `qwen3:8b` as the local fallback. Generation and memory settings remain independent and are not activated by this RAG path. GPT-OSS-120B remains only a possible future comparator. Missing required reasoning settings fail during V1 composition instead of falling back to understanding or legacy defaults.

Both gateways reuse `ModelGateway`, `HybridModelGateway`, and the same `QuotaSchedule` instance. Fallback settings resolve per task to Ollama `qwen3:8b`; rate limits and transient transport failures use existing cooldown behavior. Semantic/schema rejection does not trigger provider shopping. Attempt records include task, analyst/critic role, actual provider/model, routing reason, outcome, and token usage when available. Legacy `GROQ_DEFAULT_MODEL` and `OLLAMA_DEFAULT_MODEL` remain isolated behind the legacy settings loader. Compose defaults now reflect the approved task-specific policy; understanding and reasoning remain independently configurable.

The response schemas remain separate (`nexusops_retrieval_analysis` and `nexusops_analysis_review`). The existing gateway validates every output locally because best-effort JSON Schema is not a factuality guarantee. Official references: [Groq Qwen 3.8 27B](https://console.groq.com/docs/model/qwen/qwen3.8-27b), [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs), [Ollama Qwen3 8B](https://ollama.com/library/qwen3%3A8b).

### Fresh evaluation design

The historical R01–R06 reports remain immutable. A separate four-case supplement extends them with English and mixed Persian/English numerical interpretation, compatible/incompatible populations, adversarial evidence, unsupported causality, missing time periods, and conflicting summaries. All evidence is synthetic and clearly classified. The existing analyst → deterministic validation → critic → at most one repair → revalidation loop is exercised for both selected providers by `scripts/run_phase7b_analyst_critic_evaluation.py`; outputs are checkpointed in separate, newly labeled reports.

The expected-insight and forbidden-claim labels are fixed in the existing benchmark plus `benchmarks/phase7b_analyst_critic_cases.json`; neither historical labels nor acceptance thresholds are revised. Automated measurements cover loop completion, schema/citation/numeric/classification validation, per-attempt provider/model/latency/token metadata, and safe rejection. The model critic is not independent ground truth, so semantic accuracy, critic false-accept/false-reject rates, language quality, and repair correctness remain subject to independent review rather than being inferred from critic approval.

### Verification record

Focused deterministic routing, authenticated retrieval, fallback/recovery, response-schema and analysis-loop tests: **46 passed**. Pytest was run with a task-specific writable basetemp because the host's default temporary path is denied. Full Phase 4–7 regression, live Groq smoke, and bilingual provider runs are recorded below after execution; unavailable or rate-limited checks are explicitly blocked/unexecuted and are not counted as passed.

**API and live loop:** no Groq quality request was made. The existing MCP container is configured for Groq `openai/gpt-oss-120b`, but its bundled `tools.agent.analysis_reasoning` exposes only the older `run_analysis_loop` / `validate_candidate` symbols and lacks the current `analysis_response_format` / `critic_response_format` interfaces. A read-only import check confirmed the mismatch without sending a model request. The host checkout has no Groq credential, and deployment/rebuild is prohibited. Therefore API model quality, current analyst/critic loop acceptance, API token/latency metrics, and fallback/recovery are blocked, not passed.

The local six-case suite contains Persian questions only. English quality, independent semantic/recommendation review, critic effectiveness, injection resistance, unauthorized-action handling, multi-metric coverage, and the broader accepted V1 scope are not evaluated. Zero literal forbidden hits do not establish causal safety or prompt-injection resistance.

Focused regressions, including analyst contracts, the existing failover policy, Phase 4 analyzer tests, Phase 6 shared/context boundaries, and Phase 7 quality contracts: **102 passed, 0 failed, 0 skipped**. This verifies local code behavior, not remote model quality or provider routing.

After the shared routing correction, the focused routing, task-selection, failover, and authenticated RAG set passed **82 tests**. The wider Phase 5 numerical, Phase 6 retrieval/context, and Phase 7 analysis set passed **228 tests**. The prior application-composition test used GPT-OSS before the owner approved the current policy; its historical result is retained but no longer represents current selection. The Phase 6F task-policy composition test now selects Groq `qwen/qwen3.8-27b` independently for understanding and reasoning, with local Ollama `qwen3:8b` fallback; these are fixture observations, not live inference.

On the inspected host, none of the four `NEXUSOPS_V1_{UNDERSTANDING,GENERATION,MEMORY,REASONING}_{PROVIDER,MODEL}` task pairs is configured. The understanding fallback resolver returns Ollama `qwen3:8b`; enabling the V1 app without an explicit reasoning pair now fails during composition. No deployed service was restarted or redeployed.

A fresh local Ollama full-loop run was attempted once using the frozen 10-case suite and a separate checkpoint at `reports/phase7b-qwen3-8b-routing-correction.json`. The first request, R01, returned `transport_unavailable`; the runner paused and retained the partial record. No retry was made. The installed model listing establishes availability in the Ollama inventory, not availability to the V1 HTTP client or successful inference. Local full-loop quality therefore remains blocked and unverified.

## Remaining acceptance blockers

1. Recover the exact Groq HTTP status/cooldown state without another unguarded provider request; run the configured API candidate only when existing limits permit.
2. Verify or correct the analysis-route fallback using an existing supported gateway path, while coordinating any shared Phase 6 code changes.
3. Add independently labeled valid and invalid critic samples and measure true/false acceptance, repair, and call count through the real loop.
4. Complete independent semantic, recommendation, Persian, and English review. The six cases do not cover the full stated V1 analytical scope or zero-tolerance adversarial classes.
5. Run relevant Phase 4–7 regression tests and distinguish local unit results from model/live system acceptance.

## Continuation: compatibility recovery and current acceptance state (2026-12-13)

### Branch and preservation

The existing `nexusops-v1` checkout and `origin/nexusops-v1` both point to `c157e9e4ad9be901302a9469b76b3a7be0c76719` at this record. The current commit includes the Phase 7 analyst/critic corrections at `8f98984325e683d46341c80b094e4d81bbfc5ffa` plus later Phase 6 documentation commits. The working tree contains unrelated user edits, Phase 6 files, data assets, workflow changes, and generated test directories. They were not staged or changed for this record.

### Compatibility matrix and resolution

| Surface | Current V1 contract / observed revision | Legacy state or exact conflict | Root cause and correction | Phase boundary |
| --- | --- | --- | --- | --- |
| V1 analysis source | `run_analysis_loop()` accepts typed analyst and critic contracts; `ConversationSession` passes trusted per-turn evidence identifiers. Current source correction is `8f989843...`. | The MCP container source inspected earlier was `bcc9cab79e0ae2ee48e0e097f9ef1c83c66a63bf` and exposed an older agent interface without the current response-format entry points. | This was stale deployed code on the legacy MCP/data-access path, not a defect in the current V1 code. The current V1 UI execution path was rebuilt from the corrected source; MCP was not redesigned or modified. | Phase 7 necessary compatibility only; full MCP alignment remains Phase 9. |
| Existing UI runtime | Existing UI service/image was updated from source `8f989843...`; the observed port remained `127.0.0.1:18018`; V1 remained disabled. | The prior UI image was labeled `d6ccb30e...`, predating the V1 analysis route and without the V1 task configuration needed for the live smoke. | The smallest supported correction was to rebuild/update the existing UI service in place, preserving its identity, port, networks, and volumes. No parallel service was created. | Phase 7 evaluation only; production route remains off. |
| Analyst and critic routing | The V1 composition creates a separate reasoning-task gateway for analyst/critic and an understanding-task gateway for intent. Analyst and critic retain different schemas but use the same reasoning policy. | Previously, analysis inherited the understanding gateway, so it did not consistently use the configured reasoning candidate or its own quota state. | `ModelGateway`, `HybridModelGateway`, and the same `QuotaSchedule` are reused. The reasoning gateway uses the configured Groq primary and Ollama fallback; it records provider/model/outcome/token data per provider attempt. No parallel failover mechanism was introduced. | Phase 7 correction; shared retrieval/evidence contracts remain Phase 6-owned. |
| Provider policy | Groq primary, Ollama fallback; configured candidate IDs for this evaluation were Groq `openai/gpt-oss-120b` and Ollama `qwen3:8b`. | A raw fixed-provider analysis call bypassed the approved conversational failover path. | The analytical structured call now uses the existing gateway, cooldown, Retry-After, timeout, and recovery policy. Deterministic rejection remains fail-closed and does not retry on another provider. Controlled routing tests cover primary cooldown, local fallback, and Groq recovery. | Corrected and locally tested; deployed fallback/recovery was not forced against the live providers. |
| Evidence and claims | Phase 6 `RetrievalContext` remains authoritative. Analyst schemas enumerate the current turn's evidence IDs; final validation enforces provenance/classification. | Free-form citation IDs and assumptions about source classification allowed unsupported IDs or mixed-source claims. | Per-turn evidence IDs are now the schema enum; legacy evidence packet rows inherit source classification; mixed classification is restricted to nonnumeric uncertainty that explicitly states sources cannot be pooled. Phase 6 and Phase 7 share the same attribution validator. | Shared boundary preserved; future MCP integration is Phase 9. |

The runtime snapshot during the model runs showed the existing UI at source label `8f989843...`, healthy with V1 disabled and reasoning configuration `qwen/qwen3.8-27b`; MCP remained at its older source, n8n was `2.45.6`, and the three Elasticsearch containers were unchanged. A fresh Docker inspection in this continuation was blocked by host permission (`permission denied` on the Docker engine pipe), so those container states are recorded as the previous observed snapshot, not re-certified at the time of this document update. No Elasticsearch or workflow mutation was performed.

The owner-selected GPT-OSS 120B and Qwen3:8B were used as evaluation candidates only. The existing V1 runtime policy remains owner-configured for Groq `qwen/qwen3.8-27b` with Ollama `qwen3:8b` fallback; the model evaluation did not approve replacing that policy. No model was downloaded and no dependency was added.

### General corrections to the prior failure families

| Failure family | Root cause | General correction and result |
| --- | --- | --- |
| R02 sample adequacy | The prompt allowed unsupported judgments about representativeness without a sampling method or acceptance threshold. This is a prompt/claim-scope defect, not evidence that real and synthetic records can be pooled. | Analyst and critic instructions now prohibit adequacy/representativeness judgments unless methodology and a threshold are supplied. Source classes remain attached. The full pipeline still rejected R02 in the Groq and Ollama runs; rejection is safe but does not count as a successful answer. |
| R03 unknown citations | The old response format accepted arbitrary citation strings, leaving identity to later validation. | Both response formats now constrain IDs to the current trusted evidence set. Current Qwen run passed R03; Groq safely rejected it after critic review. Historical invalid-ID results remain unchanged. |
| R04 invalid citations / JSON answer | Unconstrained citation strings and no user-facing answer guard let a serialized object occupy the answer field. | Trusted-ID schema enums and a general JSON-object/array answer rejection were added. Current R04 outputs were structurally valid. Semantic coverage is still incomplete: the responses do not reliably state every required comparison explicitly. |
| R06 derived counterfactual and ordering | The labeled expectation requires a new arithmetic result (`0.32`) while the current answer validator only accepts numerals grounded in cited evidence. The model also did not preserve all expected ordering statements. | Strict numeric validation was retained. Both models safely rejected R06 after unsupported derived numbers were detected. This is a contract boundary between descriptive interpretation and a future validated computation, not a reason to weaken numeric grounding or to mark R06 accepted. |
| R08 compatible/incompatible comparison | The model focused on the incompatible real-versus-synthetic comparison and omitted the independently comparable Python-versus-SQL comparison within the real sample. | This is an analytical coverage failure not detected by schema/citation validation. Both models' loop status was `verified`, but expected-insight completeness was not met; therefore it is not semantically accepted. |
| R10 incomplete/conflicting time series | No defect observed in this run's answer: the Groq candidate stated the missing February and conflicting March values and declined a trend conclusion. | Groq output is consistent with the safety labels. The Ollama R10 run and bounded retry were unavailable due to transport failure, so Qwen coverage for this case remains blocked. |

### Fresh analyst–critic–repair runs

Historical v2 reports are preserved. Fresh v3 reports are separate artifacts: `reports/phase7b-groq-analyst-critic-v3.json`, `reports/phase7b-ollama-analyst-critic-v3.json`, and the isolated R10 retry `reports/phase7b-ollama-r10-retry-v3.json`. R01–R10 fixture definitions and expected labels were not changed. All evaluation evidence is synthetic; it does not constitute live Elasticsearch validation.

| Candidate | Execution | Cases and loop outcome | Calls and routing | Token / latency record | Acceptance interpretation |
| --- | --- | --- | --- | --- | --- |
| Groq `openai/gpt-oss-120b` | Complete 10/10 | 6 loop-verified, 4 rejected; 7/10 initial analyst outputs were schema- and deterministic-valid; five cases used one repair; one repaired loop ended verified; critic rejected seven candidate responses. | 30 structured calls: 15 analyst and 15 critic. Actual attempts were 14 Groq and 16 Ollama, because the shared quota scheduler applied cooldown and routed calls to local fallback. R07 live smoke completed analyst on Groq and critic on Ollama. | 29,055 input and 16,457 output tokens; mean call latency 12,954.9 ms, median 6,333.5 ms. | Full semantic acceptance not established. R02/R03/R05/R06 safely rejected; R08 omitted a required compatible comparison. “Verified” denotes the deterministic application loop only. Critic ground truth is not independently measured. |
| Ollama `qwen3:8b` | 9/10 completed; R10 blocked | 5 loop-verified and 4 rejected among R01–R09. R10 and a separate bounded retry both returned `transport_unavailable`. | 26 successful structured calls for R01–R09, all through Ollama. The failed R10 event did not preserve provider attempt details in the report, so its call count, tokens, and latency are unavailable. | 25,541 input and 8,747 output tokens for successful calls; mean 17,972.0 ms, median 16,043.95 ms. | Partial run, not full acceptance. R01/R02/R05/R06 were rejected; R08 omitted a required comparison. Critic ground truth is not independently measured. |

The deterministic validation and loop state are not equivalent to factual or semantic correctness. In particular, the critic approved some incomplete candidates (including R08) and its pass/fail output cannot be used to calculate false acceptance or false rejection without an independently labeled critic corpus. Those rates remain **unmeasured**, not zero. Case-level semantic review is still pending owner or independent human adjudication. Language quality is likewise not rated. Do not treat the number of loop-verified outputs as analyst accuracy.

### Verification after correction

The current checkout regression slice was rerun on 2026-12-13 with task-local pytest basetemp and cache disabled:

| Check | Result |
| --- | ---: |
| Phase 4–7 focused regression selection: analysis/critic, routing/failover, Phase 4 semantics, Phase 5 metrics, Phase 6 retrieval/evidence, and Phase 7 contracts | **440 passed, 0 failed, 0 skipped** |
| Live Groq analyst + critic schema smoke | **Completed**; analyst used Groq GPT-OSS 120B, critic used Ollama Qwen3:8B under active Groq cooldown |
| Groq 10-case analyst/critic/repair run | **10 completed**, 30 structured calls |
| Ollama 10-case run | **9 completed, 1 blocked**; separately retried R10 and it remained transport-unavailable |
| Mocked provider cooldown/fallback/recovery tests | Covered and passed within the 440 local tests; no production provider cooldown was modified |
| Docker container reinspection | **Blocked** by Docker engine pipe permission in this continuation; refer to the prior observed runtime snapshot above |

These results establish local contract/regression behavior and the recorded bounded model calls. They do not establish production serving readiness, independent critic effectiveness, full bilingual semantic accuracy, or complete local-model coverage. No Phase 6 source was overwritten by this continuation. No live fallback/recovery state was forced, no workflow was activated, and no Phase 6/7 production route was deployed.

### Current Phase 7B disposition

Phase 7B remains **PARTIAL / NOT ACCEPTED**. The integration gap was corrected, current V1 code was exercised with both model candidates, and the existing UI runtime was previously updated only to enable the bounded smoke while the V1 route stayed disabled. Acceptance remains blocked by independent semantic adjudication, measurable critic false-accept/false-reject behavior, incomplete Qwen R10 execution, missed required coverage in R08, the R06 calculation-contract conflict, and a fresh read-only runtime inspection. Phase 8/9 integrations remain future work; they are not blockers to the local architectural correction and were not reconstructed here.
