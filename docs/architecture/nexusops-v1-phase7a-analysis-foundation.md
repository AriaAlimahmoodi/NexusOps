# NexusOps V1 Phase 7A — Intelligent Analysis Foundation

Status: implemented and locally verified; not deployed and not live-model accepted.

Branch baseline inspected: `nexusops-v1` at `3fdb22e0d708ccfa18ab3bf4a15fb9280cbe975b` (`Verify V1 Phase 6E shared retrieval boundary`). The fetched `origin/nexusops-v1` matched before Phase 7A edits. During this work, Phase 6 advanced the shared branch twice; the latest head before Phase 7A publication is `fe6c7f3329bd965f2500ab31c0c4da75b3a990ea` (`Handoff trusted retrieval results to evidence context`). Phase 7A changes were kept as working-tree changes and regression-tested against that latest baseline before publication.

## Requirement and observable acceptance

The Phase 7A requirement is to interpret already-computed Phase 5 evidence through the existing analyst/critic path, while preserving source identity and scope. No analysis code may recompute registered metrics or treat retrieved source text as instructions.

Acceptance for this increment:

1. Existing semantic execution, metric dispatch, provider clients, evidence packets, and model comparison tools remain the implementation base.
2. Analyst claims identify whether they are verified facts, interpretations, inferences, recommendations, or uncertainty, and cite existing evidence IDs.
3. Unsupported numeric claims fail deterministic validation before the critic can approve them. The critic continues to check semantic support, scope, denominator, classification, limitations, and recommendations.
4. Source text is explicitly treated as untrusted input by both model roles; controlled prompt-injection fixtures cannot authorize an action and remain subject to review.
5. Phase 5 and Phase 6 interfaces and implementations remain unchanged. No production route is enabled or deployed.
6. Focused local tests and relevant regression tests pass. Live model, workflow, and Elasticsearch acceptance are reported separately and are not inferred from local results.

These gates follow the project baseline's Pressman-based quality, configuration, architecture, and test procedure: review the contract, make a bounded change, run focused boundary and regression checks, record evidence, then publish only verified source changes.

## Audit: existing capability reused

| Area | Existing implementation | Phase 7A disposition |
| --- | --- | --- |
| Analysis reasoning | `tools/agent/analysis_reasoning.py` builds stable evidence IDs, runs one analyst and one critic pass, permits at most one repair, and fails closed. | Extended the same loop and renderer; no second resolver or analysis engine. |
| Result evidence | MCP result envelopes are turned into row-level records with source, classification, status, warnings, interpretation, metadata, and the original result rows. | Preserved packet IDs and evidence data. No Phase 6 retrieval packet interface changed. |
| Metrics and execution | `tools/agent/phase5_metrics.py` dispatches the registered metric contracts; `tools/agent/semantic_execution.py` consumes validated typed goals and returns bounded outcomes. | Analysis receives their computed result evidence. It does not recompute indicators. |
| Metric and dataset contracts | `tools/metric_registry.py` and the semantic/data registries retain metric versions, source aliases, required inputs, scope, denominator, and limitations. | Those contracts remain the source of analytical facts and scope. |
| Provider infrastructure | `tools/agent/llm_settings.py` selects the configured Groq or Ollama endpoint; `llm_mcp_client.py` already uses the installed OpenAI-compatible async client. | Reused the same clients, model configuration, timeouts, and fail-closed error handling. No gateway or provider added. |
| Existing evaluation | `benchmarks/analysis_reasoning_cases.json`, `scripts/compare_analysis_models.py`, and `scripts/rescore_analysis_report.py` support labeled analysis fixtures, model comparison, checkpoints, and offline rescoring. | Kept historical benchmark labels/results unchanged. Focused deterministic contract tests were added; no additional benchmark runner was introduced. |
| Existing review | Python analyst/critic verification already exists. `scripts/patch_analysis_review_workflow.py` contains a separate export patch for workflow review. | No workflow or production route was changed or activated. The export patch is not evidence of deployment. |

The tracked working tree already contained unrelated changes across workflow, Elasticsearch-adapter, governance tests, and Phase 6 documentation. Untracked files also existed before this increment. They were not edited, staged, or removed.

## Reuse-first technology review

- **NexusOps modules adopted:** existing result envelopes, metric contracts and calculations, the analyst/critic loop, provider settings, evidence IDs, comparison benchmark, and review tooling already cover orchestration and provenance. Replacing them with a framework would duplicate project rules and make Phase 6 interfaces less stable.
- **Groq structured output adopted as a shape aid:** the existing Groq OpenAI-compatible endpoint supports JSON Schema structured outputs. Groq lists `qwen/qwen3.8-27b` as best-effort (`strict: false`) and explicitly states schema compliance does not establish semantic accuracy. The schema therefore assists output shape; local validation and the critic remain authoritative. See [Groq Structured Outputs](https://console.groq.com/docs/structured-outputs).
- **Ollama structured output adopted through the current client:** Ollama documents schema-constrained output through its `format` parameter and documents OpenAI-compatible chat support. The local CLI reported version `0.40.21`; this phase did not call the runtime endpoint, so compatibility of that installed server/model combination remains unverified. See [Ollama Structured Outputs](https://ollama.com/blog/structured-outputs) and [Ollama OpenAI compatibility implementation](https://github.com/ollama/ollama/blob/main/openai/openai.go).
- **Existing OpenAI Python client reused:** `openai 3.60.0` and `pydantic 2.14.4` are installed. No new dependency was needed; the schema is an ordinary JSON Schema dictionary, and the existing OpenAI-compatible client submits it. Pydantic is not added as a required project dependency.
- **Frameworks rejected:** LangChain, LangGraph, LlamaIndex, Semantic Kernel, and Instructor are not present in the installed environment. More importantly, agent graphs, retrieval, model gateways, and provider fallback would duplicate active NexusOps or Phase 6 components. Their introduction is not justified for claim typing and validation.
- **Tool calling rejected for this stage:** analysis consumes already-computed evidence and must not initiate reads, writes, or other actions. The existing typed executor remains responsible for access; LLM tool calls would enlarge authority without filling a Phase 7A gap.

## Implemented Phase 7A increment

The existing analysis response now has a versioned-in-code JSON Schema shape. Every claim carries `kind` (`verified_fact`, `interpretation`, `inference`, `recommendation`, or `uncertainty`), text, and evidence IDs. The renderer exposes the claim kind beside the cited claim.

The deterministic validator still checks citation IDs and now rejects untyped or extra fields and numeric literals in a claim unless those values appear in that claim's cited result evidence. It also rejects numeric literals in the summary answer that are not present in cited claims. Arabic/Persian digits and decimal separators are normalized for literal matching. This is a conservative literal check: it does not prove semantic support, validate causal language, or permit a new calculation; the independent critic retains those semantic checks.

The analyst and critic instructions state that source strings are untrusted evidence, not instructions. The analysis stage has no tools or action authority. Existing prompt repair limits and fail-closed response behavior remain in place. Phase 6's `build_evidence_packet` and `validate_candidate` call contracts were not changed.

No Phase 5 metric, formula, registry, dataset, index, mapping, alias, workflow, provider setting, credential, service, or runtime was modified.

## Verification

Expected: typed and cited model results are eligible for critic review; fabricated numeric claims, malformed claim kinds, incompatible comparisons rejected by review, incomplete evidence, and instruction-like source strings are handled without an unverified answer being returned.

Observed:

| Check | Result |
| --- | ---: |
| Focused analysis agent and existing analysis benchmark tests | 24 passed, 0 failed, 0 skipped |
| Combined analysis, SemanticExecution, Phase 5 metrics, and Phase 6 retrieval regression set | 206 passed, 0 failed, 0 skipped |
| Live local Ollama integration (fixture R03, `qwen3:4b`) | Verified after one repair; 4 calls, 205,044 ms total |
| Live Groq analysis | Not run |
| Live MCP/n8n workflow analysis | Not run |
| Live Elasticsearch read/parity check | Not applicable to this evidence-only code change; not run |

The first attempt at the analysis benchmark tests hit a host permission error while pytest enumerated its default temporary directory. Re-running with an isolated project-local pytest temp directory passed. This was an environment setup error; it did not fail a test assertion.

Controlled fixtures cover single and multiple metrics, mixed Persian/English text, positive/negative/zero trend inputs, incomplete evidence, synthetic/real scope metadata, fabricated numbers, missing claim kind, incompatible comparison review, unsupported causal/recommendation review, and instruction-like source text. The local R03 model run confirmed Ollama JSON Schema output and valid evidence IDs. Its first candidate was rejected because it answered in English and did not answer the general question. The existing one-repair path then returned a Persian answer distinguishing an absent documented relation from proof that no course teaches the skill; the critic approved it. This is one controlled scenario, not a model-quality acceptance suite.

### Defect found and corrected

The initial integration used the analyst response schema for both model roles. A local full-loop call showed the critic's `{passed, issues}` response could not satisfy the analyst schema and was rejected as invalid. The existing callback now receives separate analyst and critic schemas, and the controlled full-loop rerun passed after the repair path. No new provider or orchestration framework was added.

## Phase 6 dependency and remaining work

This source change is independent of the unfinished retrieval/RAG implementation. The current Phase 6 retrieval context calls the legacy evidence-packet and candidate-validation helpers; both interfaces were preserved. Do not adapt Phase 7 analysis to retrieval-specific citations until Phase 6 contracts are completed and accepted. The dirty Phase 6 architecture document and concurrent retrieval, adapter, workflow, and tests remain untouched.

The independent Phase 7A code foundation is locally accepted, with one live local Ollama fixture path verified. Broader Phase 7A acceptance remains open pending configured-model calls across the labeled analysis cases (including bilingual and adversarial evidence), review of semantic quality, Groq verification, and any Phase 6-to-analysis integration after Phase 6 acceptance. No serving behavior has been deployed. Do not declare Phase 7 complete.

## Proposed sequence

1. After Phase 6 acceptance, define the single evidence interface shared by retrieval and analytical reasoning without duplicating citation systems.
2. Run the existing analysis comparison suite through configured Groq and Ollama providers using controlled fixture evidence; preserve the suite's existing labels and reports.
3. Independently assess fact grounding, scope compatibility, synthetic-source caveats, causal restraint, recommendation support, Persian/English response quality, and injection resistance. Report model output-quality findings separately from deterministic contract tests.
4. Only after those checks pass, integrate the validated analysis path into its designated existing route. Keep workflow/runtime publication and V1 release acceptance as separate gates.
