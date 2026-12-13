# Package 2.3 semantic operation and resolver consistency

Passed the Package 2.3 handoff gate. The existing gateway operation table now supplies the proposed operation, model-facing slots, derived intent and resolver-compatible intent aliases. The duplicated resolver compatibility table and its rank-to-group semantic rewrite are gone. The validated goal and SemanticRequest retain rank; its typed read anchor uses the existing grouping operation. The previous direct-call rank-on-group and rank-on-peak_year forms retain their prior compatibility and capability checks.

## Operation matrix

Each positive row was passed through the actual provider-facing schema parser, resolver and SemanticRequest construction using deterministic fixtures. Every row also has wrong-intent and operation-specific invalid controls. A compatible pair can still lack required or authorized meaning.

| Operation | Derived intent | Resolver and valid outcome | Invalid control and disposition | Execution eligibility |
|---|---|---|---|---|
| count | count | Ready with registered source and optional validated filters/time | A projection on count fails the gateway | Phase 3 count |
| select | analysis | Ready with explicit registered projection and a verified limit when requested | Missing projection blocks resolution | Phase 3 select |
| retrieve | analysis | Ready with a scoped curriculum evidence retrieval request | Unsupported postings retrieval target blocks handoff | Separate existing retrieval session path |
| group | analysis | Ready with registered grouping keys; temporal pair retained | Missing keys blocks the typed read | Phase 3 composite group |
| rank | rank | Ready for document-count ranking with registered grouping keys, verified explicit limit and direction | Missing measure/limit, arbitrary secondary sort and invalid date evidence block | Existing composite group read, then bounded exact order and limit |
| metric | analysis | Validated peak_year proposal selects the registered metric/version and normalized period | Missing metric blocks resolution | Existing Phase 5 MetricStep when contract parameters are supported |
| relationship | analysis | Validated course_witness preserves registered endpoints and keys | Missing relationship blocks resolution | Existing RelationshipRequest for supported anchor |
| compare | compare | Compatible pair with a registered relationship, validated as deferred | Unknown relationship fails schema validation | Deferred under current comparative execution contract |
| forecast | forecast | Compatible pair, recognized as deferred | Filter field outside forecast slots fails the gateway | Deferred |

A real-reference rank on university_courses retains the real classification, exact source and reference scope. Missing literal classification evidence blocks it. Unsupported queries, additional sort-field semantics and deferrals retain their existing boundaries. The test matrix asserts all resolver intent pairings against the shared definition, including preserved legacy intent aliases.

## Ranking handoff and bounded execution

The prior complete temporal control used explicit top 5 and 2024 publication time. It previously stopped on incompatible_intent_operation. The same goal now compiles with operation rank, document_count descending, limit 5, and a group anchor carrying published_at >= 2024-01-01 and < 2025-01-01. The old incomplete captured ranking stays blocked. Its first applicable downstream error is now the unsupported field sort.

Execution uses the existing AnalyticalAccess composite group request and shared ReadBudget. It reads a single bounded page with a cap of 500 buckets and emits a rank result only with evidence of a complete set below the cap. The controller checks dataset, scope and classification, exact population and bucket shape, cursor, approximation and completeness. It sorts by document count in the requested direction, keeps composite key order on ties and applies the verified result limit after sorting. Missing values retain Phase 3 grouping semantics. Cursor, cap, and invalid evidence controls return no ranked rows. The output retains rank and its evidence and is rendered through the existing bucket presentation.

Controls cover unrestricted and 2024 ranks, a March–May interval normalized to [2024-03-01, 2024-06-01), ascending and descending order, tied counts, equivalent grouping, missing or invalid dates, ordered multiple goals, explicit inclusion/exclusion, AND/OR and protected fields. Independent field sort is rejected rather than repurposed as ranking direction. Ranking a high-cardinality population beyond the bounded evidence contract remains unavailable.

## Prior package and Phase 5 parity

- Byte-for-byte payload comparison against the published Package 2.2 gateway passed 6/6 offline cases. Ollama native, Groq best effort and Groq Strict representation were each compared with and without context. No new model calls were required.
- The parser reproduced 48/48 archived dispositions, with 16 analytical requests eligible for resolver replay. Four fresh dialogue-only outcomes and one historically unobservable dialogue remain distinct. The two broad captured counts and all 50 Package 2.1 controls were rechecked. The earlier resolver-only record predated the conversation material-constraint guard; those blocked cases are expected.
- Registry, Phase 5 dispatch and computational engine files were unchanged relative to the published Package 2.2 baseline. All 21 metric contracts remain present. Corresponding Phase 5 regression and SemanticExecution tests were included. Unauthorized backend reads were zero in the controls.
- Final affected regression selection: 543 passed, 0 failed, 0 skipped. The new operation/ranking file contains 35 passing checks. These are deterministic application results, not provider comprehension.

[Versioned handoff replay and operation evidence](package23-handoff.json).

## Live read-only parity

The existing authorized MCP reader queried the operational synthetic job_postings_synthetic_iran_ce alias. The single backing job_postings_synthetic_iran_ce__v_bde694fcf05847c4 matched before and after. The verifier made **5 typed searches** (four execution reads and one skill grounding read), **3 independent searches** and **2 alias metadata reads**. The independent job-field check requires exact totals, zero failed shards, zero truncation/count error and reconciles the missing bucket. It uses terms rather than the production composite grouping path. The metric comparison uses an independent exact term count with the registered posting grain and synthetic classification.

| Live case | Observed | Independent |
|---|---|---|
| All-period job-field rank | 100,000 postings; top counts 23,000, 11,000, 9,000 | Exact match, same group keys and order |
| 2024 job-field rank | 18,500 postings; top counts 4,137, 2,050, 1,658 | Exact match, same group keys and order |
| 2024 job-field grouping | 12 groups totaling 18,500 postings | Exact match of every group and count |
| demand_count v1.0.0, Python | 22,029 synthetic postings | Exact match |

[Sanitized live evidence](package23-live.json) records per-case classification, provenance, read trace, keys and numbers. No Elasticsearch writes, configuration changes or deployment occurred. Live model accuracy and Groq Strict adoption remain in Package 2.4.

## PowerShell reproduction

From the repository root, use a fresh pytest basetemp per run. The live command requires the authorized existing development reader and runs read-only searches.

~~~powershell
python -B scripts/replay_phase4_package23_operations.py
$phase = Get-ChildItem tests -File | Where-Object { $_.Name -match '^test_phase[45].*\.py$' } | ForEach-Object FullName
$testTemp = Join-Path build ('package23-' + [guid]::NewGuid().ToString('N'))
python -B -m pytest -q -p no:cacheprovider --basetemp $testTemp @phase tests/test_conversation_session.py tests/test_semantic_execution.py tests/test_phase3_analytical_access.py tests/test_phase6_retrieval_contract.py
python -B scripts/verify_nexusops_v1_phase4_package23.py --container nexusops-local-mcp-1
~~~

Proceed to Package 2.4 matched provider verification. Original thresholds and the full independent A–N requirement still apply.
