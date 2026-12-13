# NexusOps V1 — DI.4 semantic mapping and normalization increment

Status: scoped DI.4 implementation and live primary-provider gate PASSED; wider release acceptance remains open.

DI.3 scoped verification on the project owner's environment at HEAD 15f617388a48ad86d67ea04ff2ff9365977eb7b8 reported 107 Python checks passed (15.57 s) and two Node frontend checks passed including authenticated ASGI upload. This is operator-reported scoped evidence, not a clean-tree full release result.

## Implementation

- The historical OllamaSemanticAssistant name is retained for compatibility. Its normal execution now uses the existing ModelGateway and HybridModelGateway with the configured V1 understanding task and QuotaSchedule; there is no default direct HTTP opener. Groq qwen/qwen3.8-27b is required as primary and Ollama qwen3:8b as fallback. Missing or incompatible provider configuration returns unavailable, not an unapproved model. Explicit opener injection is retained solely for historical controlled fixtures.
- The proposal uses the shared structured-generation API, requires an explicit JSON object schema, treats source header strings as untrusted input, sends physical types and field names only, and preserves the existing deterministic mapping and review validation. No raw values or authority to approve/write are sent. A candidate for an explicitly different registry dataset is rejected. The historical CLI entry point uses V1 configuration and rejects its retired direct provider overrides.
- analyze_discovered_schema bridges complete DI.3 top-level physical evidence to the existing selected-contract semantic workflow; nested paths are explicitly deferred for reviewed extraction rather than silently flattened. Existing mapping review artifacts and SourceMappingSpec remain authoritative. The increment does not automatically select or publish a dataset and has not yet added a general authenticated semantic review UI, unseen semantic contract approval, or publication behavior.
- Canonical integer normalization uses exact Decimal conversion rather than intermediate float rounding, with explicit mapped byte/short/integer/long/unsigned_long bounds, finite integral checks, and no boolean coercion. Existing deterministic normalization remains in place.

## Verification

Scratch-source controlled tests: three new unittest gateway cases passed, plus 14 pre-existing semantic assistant fixture functions executed directly (no network). Isolated normalization function checks passed for exact 64-bit values, unsigned long bounds and rejected overflow, fractional/boolean values; registry and governance imports were controlled stubs for that isolated function only. Python compilation passed for modified modules and tests. New project tests cover the DI.3 bridge, different-dataset rejection, and exact integer normalization. Full project pytest/semantic mapping regression and live Groq/Ollama evaluation were not executed in this environment. No credentials or operational data were accessed or changed.

Next: verify the complete existing project tests, connect the reviewed mapping workflow to intake, and establish approved live provider behavior when available through the existing project gateway. No dynamic dataset is registered or published. DI.5–DI.9 remain open.


## Authenticated intake mapping integration

This follow-up connects the existing review-only semantic workflow to the Persian intake UI. A bearer-owner-authenticated endpoint uses the owner-bound temporary draft and only the complete, value-free DI.3 physical schema. It runs only when a unique supported registered contract was detected. It does not infer a new schema or authorize intake.

The UI renders directly projectable suggestions as manual selections. Each candidate remains review-required; the UI presents the target, relation, origin, rationale, and confidence. The review endpoint accepts only candidates present in that draft's report, matching the detected contract, and compatible with direct projection. Selected destinations must remain one-to-one. The normal deterministic contract validation, reference checks, explicit publication approval, and existing publisher remain downstream.

No sample or raw source values are sent to the model. The report stays in the owner-bound in-memory draft and is discarded with the draft. Unknown or ambiguous contracts, incomplete schema discovery, nested extraction, type conversion, and automatic schema registration remain unsupported.

### Verification status

In the current development executor, Python syntax compilation passed for the changed Python modules and tests, JavaScript syntax checking passed, the mocked frontend ownership/mapping selection test passed (**1 passed**), and a direct accepted/rejected mapping validation check passed. The full ASGI/Pytest selections were not run because this executor has neither Pytest nor the Elasticsearch Python client installed. No live Groq/Ollama request, Elasticsearch operation, or publication was performed. The tests added for the authenticated ASGI route and invalid mapping proposals therefore still require execution in the project environment.

**DI.4 remains PARTIAL.** This is an integration increment, not full acceptance; live approved-provider behavior and the full committed-tree test selection remain open.


## DI.4-T1 correction after ASGI execution

The owner-reported ASGI run exposed that file and API draft records returned structural discovery to the client but did not retain it in the owner-bound draft. The semantic endpoint therefore correctly failed closed with HTTP 409. Both draft construction paths now retain the same bounded DI.3 structural summary; the endpoint still requires that summary to be complete. The ASGI test now asserts completeness in the intake response before exercising the semantic route.

This correction is committed separately after the first integration commit. Its ASGI/Pytest rerun is still pending in the project environment; do not treat the initial failing run as a pass.


## Owner-run integration evidence and live-provider gate

After the draft-retention correction at `abd082ec9`, the project owner ran the scoped DI.4 regression selection on that exact checkout: **93 Python tests passed** and **2 Node frontend tests passed**, including the authenticated ASGI upload. This supersedes the earlier failing 92-pass/1-fail run; the first failure correctly exposed the missing schema retention. This is scoped evidence, not a full repository suite.

A one-request, synthetic-only integration smoke script is provided at `scripts/run_di4_semantic_smoke.py`. It uploads one temporary fixture to the authenticated UI route, invokes the new semantic-mapping endpoint, and uses the existing V1 primary/fallback gateway and quota schedule. It prints only provider status, approved model, transport, candidate count, safe error code, and policy booleans. It does not print the source sample, alter settings, bypass quotas, call publication, or create an Elasticsearch client.

Run it from the project root:

```powershell
python scripts/run_di4_semantic_smoke.py
```

Exit code 0 requires a valid response through `v1_model_gateway` from the approved Groq model or the approved Ollama fallback. Exit code 2 means configuration, quota, provider, or structured-output evidence is still unavailable; do not bypass the existing gateway or quota controls.

DI.4 remains **PARTIAL** until this exact endpoint has live approved-provider evidence and the remaining agreed acceptance review is recorded. DI.5 has not started.


## Live semantic smoke attempt

The project owner ran `scripts/run_di4_semantic_smoke.py` from the exact branch tip `22bc4255a65e13e081f4b5eda1f450de8716e1c0`. The authenticated file-intake route and semantic-mapping route both returned HTTP 200. The report contained four deterministic candidate mappings, but provider status was `unavailable`, model label `qwen3:8b`, transport `v1_model_gateway`, error code `v1_gateway_unavailable_or_invalid_output`. The safety flags confirmed no raw source values sent, no automatic mapping/schema/ingestion, and no Elasticsearch or publication attempt.

This does **not** prove an approved live model response. The generic error code does not distinguish configuration, quota, network, or structured-output failure. The reported fallback model label suggests gateway setup may have failed before the approved primary model was assigned, but that is an inference and remains unverified. DI.4 stays **PARTIAL** pending a secret-free configuration/quota diagnosis and a successful approved-provider response.


## Configuration diagnosis

The owner ran the smoke script's secret-free environment check. The V1 understanding provider and model variables were absent, and `NEXUSOPS_V1_QUOTA_CHECKPOINT` was not configured. Loading primary settings raised `ValueError`; the approved Ollama fallback model setting was present.

This confirms the previous semantic endpoint response did not reach a live model call: intake and semantic routes returned HTTP 200, but semantic generation stopped while constructing the configured gateway. No provider credential or quota checkpoint path was disclosed. DI.4's live-provider gate is **BLOCKED on owner-managed runtime configuration**, and no quota bypass or unapproved model fallback will be used.


The live smoke script now performs a secret-free preflight before creating an intake draft. It checks approved primary/fallback settings, primary credential presence, and the configured quota checkpoint's parent, file readability, and current hold. If any gate is not ready, it prints only the statuses, makes no model request, and exits 2.


## Successful live primary-provider acceptance

On 2026-12-13 at 21:45 UTC (2026-12-14 local Iran time), the owner executed the committed smoke source inside the existing UI container, using its existing approved settings and durable quota checkpoint. The host-only and incomplete Compose environment attempts did not reach a provider. The successful run used a temporary Git archive and synthetic fixture; the temporary directory was removed afterward.

Owner-reported evidence: preflight ready=true, primary approved and credential present, fallback approved, quota ready with zero delay. Authenticated intake HTTP 200 (42.455 ms); semantic-mapping HTTP 200 (9313.503 ms). Provider status completed, model qwen/qwen3.8-27b, transport v1_model_gateway, four candidate mappings, error_code null, script exit 0. The raw-value, automatic mapping acceptance, automatic schema mutation, automatic ingestion, and Elasticsearch/publication attempt flags were all false. This establishes the live primary-provider gate for the existing registered-contract workflow; the fallback was configured but not exercised live. The output did not include the archive commit SHA, so no independently verified exact-commit claim is made for this smoke.

The prior scoped 93 Python / 2 Node pass and this live primary success satisfy the implemented DI.4 scope. DI.5 can proceed within existing registered contracts; unseen contract support remains deferred to DI.7 and operational publication/consumption and full release verification to their respective gates. Earlier PARTIAL and BLOCKED entries above are historical evidence, not the current live-provider status.
