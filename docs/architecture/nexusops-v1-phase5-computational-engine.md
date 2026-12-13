# Phase 5 – computational and statistical engine

Status: STARTED; first typed indicator slice, live acceptance pending.
Phase 4 limited development closure is preserved. The automation and MCP
rearchitecture gates belong to Phases 8–9; no workflow deployment is needed
for this slice.

## Non-negotiable constraints

Use the current five operational aliases and their existing mappings and data.
No ingestion, index creation, reindexing, mapping changes, alias switching or
fabrication. Prefer Elasticsearch's existing aggregation operations, the
Phase 3 typed reader and the existing versioned metric registry/evaluators.
Do not use language models for numerical arithmetic or invent absent fields.
Keep synthetic scenario statistics distinct from real documented evidence.
Never treat unknown or incomplete evidence as zero.

## First delivered slice

| Metric contract | Numerator | Denominator |
|---|---|---|
| demand_count | Matching posting documents | None |
| demand_share | Matching posting documents | All scoped posting documents |
| recorded_share | Matching posting documents | Scoped postings with indexed skills |

The existing service now exposes a typed reader for these contracts and the
posting_frequency alias. One filters aggregation reads numerator and both
populations; the existing compute function evaluates the registered formula.
Base filters apply to every population; skill-condition and protected identity
filters cannot silently alter denominators. Input is an already approved
canonical skill label, not free-text semantic grounding. Results retain typed
read evidence, source, classification, trace and registry limitations.
Incomplete or inconsistent read evidence is not computable; an empty valid
population yields a zero count and undefined share. No Phase 4 prompt or
production interface is changed.

## Next slices

1. Verify live read parity for this slice and existing registry contracts.
2. Reuse typed grouping/date aggregation for temporal counts, rankings and
   monthly scores; verify complete buckets, zero periods and tie rules.
3. Reuse the approved relationships and existing computation functions for
   documented course coverage, curriculum gap and alignment; enforce distinct
   membership keys and real/synthetic provenance.
4. Audit outcome metrics for denominator, eligibility, identity privacy and
   missingness; reuse existing outcome calculations rather than new pipelines.
5. Audit reference-pool contracts separately from operational metrics; do not
   mix grains or infer national market estimates.
6. Expose only verified supported indicators through the existing typed
   semantic execution boundary; defer unsupported calculations safely.
7. Run independent numerical acceptance and Phase 2–4 regression tests, plus
   before/after read-only alias/mapping/document-count parity on the live host.
   Existing implementations are not automatically considered accepted merely
   because they are registered.

## Reproduction

    python -m pytest tests/test_phase5_skill_metric.py tests/test_phase3_analytical_access.py tests/test_phase2_semantics.py tests/test_semantic_execution.py -q
    python -m scripts.verify_nexusops_v1_phase5 --docker-reader nexusops-local-mcp-1 --skill python

The live verifier performs only read requests. The local fixture is exclusively
test data in memory, not a change to any project dataset. Live verification is
pending because the development sandbox does not have Docker.
