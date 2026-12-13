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

## Third delivered slice: skill frequency ranking

The registered `skill_frequency_ranking` contract was not connected to the
Phase 3 typed read boundary. The older Persian market-chat path scans posting
records and ranks in Python; that path remains untouched. The new
`read_skill_frequency_ranking` uses one typed composite `group` read over the
canonical `skills` keyword array. Elasticsearch counts a posting once per
bucket even if its array repeats that skill. The complete bounded bucket set
is then sorted deterministically by descending posting count and ascending
skill ID before applying the requested top-N (1–50).

The exact result is limited to one complete composite page of at most 500
skill buckets. A continuation key, incomplete read, shard/timeout failure,
missing indexed skill values (including empty arrays, which are not
distinguishable from absent values in the index), noncanonical indexed IDs,
source/classification mismatch, or approximation/omission diagnostic returns
`unavailable` with no ranked result. This avoids returning a plausible but
truncated ranking. The contract still describes the synthetic operational
scenario and its registered limitations.

Live read-only inspection confirmed `skills` is mapped as `keyword` and
supports typed grouping. For 100,000 synthetic postings the typed composite
read returned all 80 skill buckets and no missing values. An independent terms
aggregation returned `sum_other_doc_count=0`,
`doc_count_error_upper_bound=0`, and zero per-bucket count error. Its top ten
exactly matched the typed ranking, including tie order. The mapping response
was identical before and after verification; no Elasticsearch mutation was
performed.

## Fourth delivered slice: monthly demand score and average

Both contracts were already registered at version `2.0.0`, and
`monthly_demand.py` already implemented the exact formulas through a scan. The
missing connection was an evidence-bound typed reader. The existing set-based
calculation is now shared by the legacy scan reader and
`service.read_monthly_demand`; no second formula implementation was added.

The typed read uses the operational synthetic scope and a bounded calendar
composite grouped by `published_at` month plus `posting_id`. Per-bucket facets
count documents with recorded skills and the selected canonical skill. The
service builds the same distinct posting-ID sets used by the existing formula,
so duplicate documents for one posting in a month count once. The existing
calendar access contract now permits scalar composite keys and exact named
filter facets for calendar buckets. Month boundaries remain inclusive from
the first day of the start month through the selected end month, with the next
month's first day exclusive; the maximum selected range remains 120 months.

`demand_score` remains 100 × distinct matching posting IDs / distinct posting
IDs with recorded skills in that publication month. A zero denominator
produces `None`. `average_demand_score` remains the arithmetic mean of
unrounded, computable monthly scores; zero-denominator months are excluded and
an empty computable-month set yields `None`. `frequency` remains the count of
distinct matching posting IDs over the selected period. Missing publication
dates anywhere in the operational population, missing posting IDs, incomplete
or inconsistent composite pages, timeouts, shard failures, and page-budget
exhaustion return unavailable without partial scores.

The Phase 3 reader returns at most 500 composite buckets per request and
supports 60 shared transport attempts. One request checks missing-date
coverage, leaving at most 59 calendar pages (29,500 month/posting-ID buckets)
under a fresh budget. Larger requests fail closed. As with other multi-request
reads, pages observe the current alias view and do not provide a transactional
snapshot.

Live read-only verification covered `python` for January–February 2025.
`posting_id` and `skills` were mapped as `keyword`, and `published_at` as
`date`; the alias resolved to one backing index. All 100,000 synthetic
postings had publication dates, and the selected window contained 3,162
documents across both months. An independent direct composite query exhausted
all eight pages, found no missing posting IDs, and matched typed monthly
results: each month had numerator 363, denominator 1,581, score
22.960151802656547; the unrounded two-month mean was the same. The mapping
response was unchanged before and after verification.

## Verification record

- Focused run of publication-year, skill metric, and Phase 3 read tests:
  101 passed with the skill-ranking cases included.
- Focused skill-ranking tests cover duplicate values in one posting, stable
  count ties, empty populations, invalid limits, incomplete reads, bucket
  caps, approximate/omitted evidence, missing indexed values, and source and
  classification rejection.
- Combined Phase 2–5 regression run covered Phase 2 semantic contracts,
  Phase 3 typed access, Phase 4 regression files, semantic execution, and all
  Phase 5 metric suites: 253 passed, 0 failed, 0 skipped.
- Monthly-specific tests: 14 passed, covering shared-formula parity,
  inclusive/exclusive month boundaries, empty and zero-denominator months,
  missing dates, incomplete reads, malformed identities and source metadata.
- A focused assertion caught missing outer classification metadata on the
  typed monthly result. The service now returns the registered synthetic
  classification, and the final full regression run passed.
- One initial broad test invocation could not create pytest temporary paths
  under the host Temp directory (25 setup errors, 193 passed). Re-running the
  then-current 218-test suite with a temporary directory inside the existing
  checkout passed all 218 tests. After adding calendar-read incompleteness
  coverage, that suite passed 219 tests; after adding skill-ranking coverage,
  that expanded suite passed 239 tests. Generated temporary directories were
  removed after the runs.
- Live monthly verifier: all ten checks passed for the two-month window,
  including all eight independent composite pages, numerator/denominator
  parity, unrounded average, missing-date coverage and stable mappings.
- Live verifier: all eight comparisons passed, including mapping type,
  missing-date coverage, independent year counts, population counts, window
  counts and stable mapping response. This verifies only the explicit window
  above; the existing production route was not changed or deployed.

## Next slices

1. Reuse the approved relationships and existing computation functions for
   documented course coverage, curriculum gap and alignment; enforce distinct
   membership keys and real/synthetic provenance.
2. Audit outcome metrics for denominator, eligibility, identity privacy and
   missingness; reuse existing outcome calculations rather than new pipelines.
3. Audit reference-pool contracts separately from operational metrics; do not
   mix grains or infer national market estimates.
4. Expose only verified supported indicators through the existing typed
   semantic execution boundary; defer unsupported calculations safely.
5. Run independent numerical acceptance and Phase 2–4 regression tests, plus
   before/after read-only alias/mapping/document-count parity on the live host.
   Existing implementations are not automatically accepted merely because
   they are registered.

## Reproduction

    python -m pytest tests/test_phase5_publication_years.py tests/test_phase5_skill_metric.py tests/test_phase3_analytical_access.py -q
    python -m scripts.verify_nexusops_v1_phase5_years --docker-reader nexusops-local-mcp-1 --start 2020-01-01 --end 2026-01-01
    python -m pytest tests/test_phase5_skill_ranking.py -q
    python -m scripts.verify_nexusops_v1_phase5_skill_ranking --docker-reader nexusops-local-mcp-1 --limit 10
    python -m pytest tests/test_phase5_monthly_demand_typed.py -q
    python -m scripts.verify_nexusops_v1_phase5_monthly_demand --docker-reader nexusops-local-mcp-1 --skill python --start-month 2025-01 --end-month 2025-02

All live verifiers perform only read requests. Local fixtures are in-memory
test doubles, not project data. The year metric requires an explicit date
window of at most ten years; the monthly metric is bounded to 120 months and
the typed reader's 29,500 month/posting-ID page budget. Missing publication
dates are reported unavailable instead of extrapolated or silently reduced.
The skill ranking remains bounded to 500 skill buckets and is unavailable
when more buckets exist.
