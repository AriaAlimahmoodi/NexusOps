# Phase 5 – computational and statistical engine

Status: IN PROGRESS; typed skill counts/shares and bounded publication-year
counts have read-only live parity evidence. Broader Phase 5 acceptance remains
open. Phase 4 limited development closure is preserved; no workflow deployment
is needed for these slices.

## Non-negotiable constraints

Use the current five operational aliases and their existing mappings and data.
No ingestion, index creation, reindexing, mapping changes, alias switching or
fabrication. Prefer Elasticsearch's existing aggregation operations, the
Phase 3 typed reader and the existing versioned metric registry/evaluators.
Do not use language models for numerical arithmetic or invent absent fields.
Keep synthetic scenario statistics distinct from real documented evidence.
Never treat unknown or incomplete evidence as zero.

## First delivered slice: skill counts and shares

| Metric contract | Numerator | Denominator |
|---|---|---|
| demand_count | Matching posting documents | None |
| demand_share | Matching posting documents | All scoped posting documents |
| recorded_share | Matching posting documents | Scoped postings with indexed skills |

The service exposes a typed reader for these contracts and the
`posting_frequency` alias. One filters aggregation reads numerator and both
populations; the existing compute function evaluates the registered formula.
Base filters apply to every population; skill-condition and protected identity
filters cannot silently alter denominators. Input is an already approved
canonical skill label, not free-text semantic grounding. Results retain typed
read evidence, source, classification, trace and registry limitations.
Incomplete or inconsistent read evidence is not computable; an empty valid
population yields a zero count and undefined share. No Phase 4 prompt or
production interface is changed.

## Second delivered slice: publication-year counts

The existing `publication_years` registry contract now resolves to
`tools.computational_engine.service.read_publication_years`. It uses the
registered synthetic operational posting scope, the actual `published_at`
date field and Phase 3's typed calendar aggregation. The caller supplies an
inclusive start and exclusive end date; the existing reader validates dates
and caps a window at ten years. Results include the explicit window,
classification, source, population and window counts, plus the registered
formula and limitation. A complete empty window returns an empty year map and
zero window documents. Incomplete reads, inconsistent buckets/totals, and any
operational posting missing `published_at` return `unavailable` without a
computed result.

Live read-only inspection resolved `job_postings_synthetic_iran_ce` to one
backing index and confirmed `published_at` is mapped as `date`. The Phase 5
verifier compared the typed engine with an independent Elasticsearch date
histogram for `[2020-01-01, 2026-01-01)`: all 100,000 synthetic postings had a
publication date and both paths returned 2020: 12,000; 2021: 14,500; 2022:
17,000; 2023: 20,000; 2024: 18,500; 2025: 18,000. The mapping response was
identical before and after the verifier. No data, index, mapping, alias, or
template mutation was performed.

## Verification record

- Focused run of publication-year, skill metric, and Phase 3 read tests:
  81 passed.
- Combined Phase 2–5 regression run covered Phase 2 semantic contracts,
  Phase 3 typed access, Phase 4 regression files, semantic execution, and both
  Phase 5 metric suites: 219 passed, 0 failed, 0 skipped.
- One initial broad test invocation could not create pytest temporary paths
  under the host Temp directory (25 setup errors, 193 passed). Re-running the
  then-current 218-test suite with a temporary directory inside the existing
  checkout passed all 218 tests. After adding calendar-read incompleteness
  coverage, the expanded suite passed all 219 tests. Generated temporary
  directories were removed after the runs.
- Live verifier: all eight comparisons passed, including mapping type,
  missing-date coverage, independent year counts, population counts, window
  counts and stable mapping response. This verifies only the explicit window
  above; the existing production route was not changed or deployed.

## Next slices

1. Reuse typed grouping/date aggregation for rankings and monthly scores;
   verify complete buckets, zero periods and tie rules.
2. Reuse the approved relationships and existing computation functions for
   documented course coverage, curriculum gap and alignment; enforce distinct
   membership keys and real/synthetic provenance.
3. Audit outcome metrics for denominator, eligibility, identity privacy and
   missingness; reuse existing outcome calculations rather than new pipelines.
4. Audit reference-pool contracts separately from operational metrics; do not
   mix grains or infer national market estimates.
5. Expose only verified supported indicators through the existing typed
   semantic execution boundary; defer unsupported calculations safely.
6. Run independent numerical acceptance and Phase 2–4 regression tests, plus
   before/after read-only alias/mapping/document-count parity on the live host.
   Existing implementations are not automatically accepted merely because
   they are registered.

## Reproduction

    python -m pytest tests/test_phase5_publication_years.py tests/test_phase5_skill_metric.py tests/test_phase3_analytical_access.py -q
    python -m scripts.verify_nexusops_v1_phase5_years --docker-reader nexusops-local-mcp-1 --start 2020-01-01 --end 2026-01-01

Both live verifiers perform only read requests. Local fixtures are in-memory
test doubles, not project data. The year metric requires an explicit date
window of at most ten years; a future population with missing publication
dates is reported unavailable instead of extrapolated or silently reduced.
