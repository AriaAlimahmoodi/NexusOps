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

## Fifth delivered slice: remaining market and curriculum metrics

The audit retained the existing formulas and reused existing implementations
where they were already exact. The new typed service contracts are
`read_demand_growth`, `read_market_frequency_share`,
`read_documented_course_coverage`, and
`read_documented_market_curriculum_gap`. The metric registry now points those
four entries to the typed readers. `peak_year` now points to its existing
typed `read_peak_year` implementation. Formula text, versions, units,
denominator descriptions, sources, classifications, and limitations were not
changed.

| Registered metric | Existing formula/implementation | Phase 5 outcome |
|---|---|---|
| `demand_growth` | Existing `compute` formula: 100 × (current all-posting demand share − previous share) / previous share. | Typed publication-month histogram with exact matching facets, missing-date coverage check, and explicit empty/zero-denominator handling. Synthetic operational source. |
| `market_frequency_share` | Existing contract: skill posting occurrences / all deduplicated posting-skill occurrences. | Reuses the complete Phase 3 skill-frequency composite buckets. The denominator is the sum of unique canonical skill-per-posting bucket counts; a population over the existing 500-bucket limit is unavailable. Synthetic operational source. |
| `documented_course_coverage` | Existing approved explicit-text relationship semantics. | Typed `course_witness` relationship; unique `(program_id, course_id)` memberships form the denominator, duplicate witness mentions are deduplicated, orphan witnesses remain excluded, and the curriculum source remains real. |
| `documented_market_curriculum_gap` | Existing market-share percentage minus documented course-coverage percentage. | Composes the two typed readers while preserving separate synthetic market and real curriculum classifications and their distinct denominators. Incomplete components make the result unavailable. |
| `documented_content_alignment` | Existing `course_alignment.evaluate` calculation and `operational_report` full scan. | Reused without rewriting. Live independent comparison passed for `CSE-101` in collection batch `synthetic-iran-ce-final-2020-2025-v2` (0/4 documented skills matched). Its existing title-pattern supplement remains in the legacy calculation. |
| `top_pair` | Existing `market_chat.answer_scenario` counts unordered, distinct canonical skill pairs per posting and sorts by descending count then pair IDs. | Reused without rewriting. Live result matched an independent nested terms aggregation over all 100,000 postings: `git` + `rest api`, 8,187 postings. |
| `peak_year` | Existing `read_peak_year` reduces verified `publication_years` counts; earliest year wins ties. | Corrected the registry implementation pointer. Live histogram matched the typed count map and selected 2023; unit tests exercise tied counts and earliest-year selection. |

The live growth comparison used inclusive months January and February 2025,
with the next month boundary exclusive. Each month had 363 Python postings of
1,581 total postings (22.960151802656547%); the registered growth was 0.0%.
Missing publication dates make the reader unavailable, and an empty month or
zero earlier share is not reported as zero growth.

The independent market skill terms aggregation was complete and exact: 80
canonical buckets, no omitted buckets or count errors. Python contributed
22,029 of 317,330 deduplicated posting-skill occurrences, or
6.941984684713074%. The course-coverage check matched 13 of 336 distinct
national program-course keys (3.869047619047619%). The independently calculated
gap was 3.0729370656654553 percentage points. The market remains synthetic;
the curriculum and evidence remain real.

### Acceptance matrix

| Metric | Contract | Typed Phase 3 connection | Independent live evidence | Status |
|---|---|---|---|---|
| `demand_growth` | Preserved v1.0.0 formula and denominator | Yes | Exact month shares and growth parity | Accepted |
| `market_frequency_share` | Preserved v1.0.0 occurrence denominator | Yes, reuses exact skill buckets | Exact complete terms parity | Accepted within the 500-skill bucket bound |
| `documented_course_coverage` | Preserved v1.0.0 approved-mention formula | Yes, `course_witness` | 13/336 direct-key join parity | Accepted |
| `documented_market_curriculum_gap` | Preserved v1.0.0 percentage-point subtraction | Yes, composes the prior two typed metrics | Independent component and result parity | Accepted |
| `documented_content_alignment` | Preserved v1.0.0 course-level formula | Existing complete scan/evaluator retained | One course/batch independent check passed | Existing implementation accepted; broad per-course live enumeration was not performed |
| `top_pair` | Preserved v1.0.0 unique-pair formula and tie order | Existing complete scan retained | Independent exact nested-aggregation parity over 100,000 postings | Accepted through existing calculation |
| `peak_year` | Preserved v1.0.0 formula and earliest-year tie | Yes, `read_publication_years` → `read_peak_year` | Live histogram matched; selected 2023 | Accepted |

### Final verification for this milestone

- Relevant Phase 2–5 regression selection: **414 passed, 0 failed, 0 skipped**.
- Focused Phase 5 metric selection: **78 passed, 0 failed, 0 skipped**.
- The read-only market/curriculum verifier passed all 12 checks, including
  every registered target, the five accepted mapping hashes and counts,
  independent numerical checks, pair ranking, and the selected course
  alignment example.
- Before/after comparisons matched the accepted Phase 3 baselines for all five
  operational aliases: target, SHA-256 of mapped properties, and document
  count. Counts were 336, 2, 854, 100,000, and 629,272 respectively.
- No data, index, mapping, alias, template, workflow, credential, or service
  changes were made.

The existing 500-skill-bucket exact limit remains. Content alignment and pair
co-occurrence continue to use their existing full scans because replacing
those working calculations with partial bounded reads would weaken their
semantics. No metric is deferred to V1.1 based on current evidence.

## Remaining work to close Phase 5

The registered computational contracts and this milestone's independent
checks are accepted. The next Phase 5 milestone is the already planned
SemanticExecution integration: hand off these validated contracts through the
existing semantic execution boundary, add end-to-end intent-to-computation
checks, and rerun the Phase 2–5 regression and live read-only parity checks.
No Phase 4 redesign or Phase 6 work is part of that remaining milestone.

## Reproduction

    python -m pytest tests/test_phase5_publication_years.py tests/test_phase5_skill_metric.py tests/test_phase3_analytical_access.py -q
    python -m scripts.verify_nexusops_v1_phase5_years --docker-reader nexusops-local-mcp-1 --start 2020-01-01 --end 2026-01-01
    python -m pytest tests/test_phase5_skill_ranking.py -q
    python -m scripts.verify_nexusops_v1_phase5_skill_ranking --docker-reader nexusops-local-mcp-1 --limit 10
    python -m pytest tests/test_phase5_monthly_demand_typed.py -q
    python -m scripts.verify_nexusops_v1_phase5_monthly_demand --docker-reader nexusops-local-mcp-1 --skill python --start-month 2025-01 --end-month 2025-02
    python -m pytest tests/test_phase5_remaining_metrics.py tests/test_phase5_peak_year.py -q
    python -m scripts.verify_nexusops_v1_phase5_market_curriculum --docker-reader nexusops-local-mcp-1 --previous-month 2025-01 --current-month 2025-02 --skill python --course-id CSE-101

All live verifiers perform only read requests. Local fixtures are in-memory
test doubles, not project data. The year metric requires an explicit date
window of at most ten years; the monthly metric is bounded to 120 months and
the typed reader's 29,500 month/posting-ID page budget. Missing publication
dates are reported unavailable instead of extrapolated or silently reduced.
The skill ranking remains bounded to 500 skill buckets and is unavailable
when more buckets exist.

## Final acceptance review (partial)

The registry contains 21 versioned contracts: 19 indicators, one component
and one supporting output. `posting_frequency` is an alias of `demand_count`.
The table distinguishes computational evidence from controller availability.
Phase 2 contract assertions and the tests and verifiers cited above remain
part of the cumulative acceptance record.

| Contract (version) | Scope and inputs | Existing test and independent evidence | SemanticExecution and remaining limits |
|---|---|---|---|
| demand_count (1.0.0) | Synthetic operational, grounded skill and population filters | Typed skill metric tests and 22,029 matches across 100,000 postings | Connected. Multi-goal integration checks filtered counts. |
| demand_share (1.0.0) | Synthetic operational, share of all scoped postings | Typed denominator and empty tests, independent Phase 5 count verifier | Connected. Filtered share verified by controller test. |
| recorded_share (1.0.0) | Synthetic operational, share of postings with indexed skills | Typed denominator and empty tests, independent Phase 5 count verifier | Connected. Filtered share verified by controller test. |
| total_frequency (1.0.0) | Explicit pooled reference scope, weighted occurrences | Phase 2 fixture 103, mapping checks only for live pooled sources | Deferred at controller. Mixed source grains and weights. |
| record_count (1.0.0) | Explicit pooled reference scope, contributing records | Phase 2 fixture 4, mapping checks only for live pooled sources | Deferred at controller. Distinct from operational posting count. |
| row_count (1.0.0) | Supporting synthetic posting document count | Phase 2 semantics and exact Phase 3 count of 100,000 | Normal count operation supports this output. |
| publication_years (1.0.0) | Synthetic operational, explicit inclusive start and exclusive end | Unit tests for invalid windows, missing dates and reconciliation, six-year live histogram | Connected for bounded date periods. |
| peak_year (1.0.0) | Same evidence and window as publication_years | Six focused tests including ties, live 2023 peak at 20,000 | Connected. Live histogram had no tie. |
| demand_growth (1.0.0) | Synthetic operational, two complete publication months | Typed empty and zero tests. Jan–Feb 2023 yielded +0.8356545961%, Jan–Feb 2025 yielded 0% | Structured two-period handoff connected. Current language resolver emits at most one period. |
| demand_score (2.0.0) | Synthetic operational, grounded skill and whole months | Monthly typed tests for deduplication, boundaries, incomplete evidence and zero denominators. Live Jan–Feb 2025 parity | Connected within existing 29,500 posting-month bucket cap. |
| average_demand_score (2.0.0) | Same window, equal weight for computable months | Same typed suite and live unrounded mean parity | Connected. Undefined without computable months. |
| skill_frequency_ranking (1.0.0) | Synthetic operational snapshot, top 1–50 | Ranking tests include tie order and approximation rejection. Live exact 80 buckets | Structured metric connected within 500-bucket limit. |
| top_pair (1.0.0) | Synthetic operational snapshot, unique unordered pairs | Phase 2 deduplication test and independent live nested aggregation, 8,187 | Existing full scan. Controller deferred pending bounded evidence contract. |
| market_frequency_share (1.0.0) | Synthetic operational snapshot, selected skill divided by all occurrences | Exact bucket tests and live Python 22,029/317,330 | Connected within 500-bucket limit. |
| documented_course_coverage (1.0.0) | Real curriculum and approved witnesses keyed by program and course | Unit cases for duplicate keys and mixed scope, live Python 13/336 | Structured grounded witness-skill goal anchored on catalog. |
| documented_market_curriculum_gap (1.0.0) | Real coverage and synthetic occurrence share | Independent component parity, Python +3.072937 points | Connected for grounded market skill on the operational snapshot. |
| documented_content_alignment (1.0.0) | Real course membership and documented skills against a synthetic batch | Existing course-alignment tests. Independent live CSE-101 0/4 | Controller deferred. Partial and complete live examples and title supplementation still need evidence. |
| distinct_people (1.0.0) | Synthetic latest status as of date, grouped by degree and status | Independent live latest-record reconstruction returned 11,144 and 13,222 at the 2022 and 2024 year ends | Controller deferred. Requires bounded exact latest-per-person reducer. |
| mean_satisfaction_1_to_5 (1.0.0) | Synthetic latest feedback per person for a verified national course | Independent live course lookup and respondent calculation. CSE-112 3.4281 over 6,069, CSE-101 undefined over zero | Controller deferred. Current relationship window cannot exhaust CSE-112 and the legacy path has a special-case program selection. |
| employment (1.0.0) | Synthetic graduation cohort with 6- and 12-month follow-up | Independent live cohort reconciliation for 2024 and 2025. All observed, missing, no-job and pending groups matched | Controller deferred. Requires bounded cohort identity reconciliation. |
| employment_rate_pct_among_observed (1.0.0) | Synthetic cohort and horizon, observed follow-ups denominator | Independent 2024 rates 43.94% and 74.44%. 2025 rates 44.30% and undefined at 12 months | Controller deferred with its employment evidence dependency. |

Focused metric and SemanticExecution selection passed 109, with zero failures
or skips. The Phase 2–5 regression selection passed 417, with zero failures
or skips. The market/curriculum verifier passed 12 checks including five
baseline checks. The outcomes verifier passed eight comparisons over two
live runs. Five contracts gained fresh scenario coverage in this review:
demand growth and the four student outcomes. Both student scenarios use the
same real catalog program for satisfaction, so cross-program satisfaction
remains unverified. The market/curriculum run confirmed all five accepted
alias targets, mapping hashes and counts before and after the checks.

The controller consumes only validated handoffs, preflights all goals before
reading, and shares one read budget. Its metric result includes the registered
formula and version, evidence, trace and scope limitations. The student verifier
uses identifiers only in local memory and reports aggregate counts.

Closure remains open. Complete bounded outcome and remaining legacy metric
handoffs, verify temporal and relationship metrics through the controller,
and expand live numerical evidence for negative growth, low and absent skills,
multiple curriculum programs, and partial and complete alignment. Reference
pool numerical live acceptance also remains open. No V1 metric is removed.
If exhaustive typed co-occurrence or pooled reference verification exceeds the
approved bounds, those extensions are V1.1 candidates subject to owner approval.

To repeat the outcome checks:

    python -m scripts.verify_nexusops_v1_phase5_outcomes --docker-reader nexusops-local-mcp-1
    python -m scripts.verify_nexusops_v1_phase5_outcomes --docker-reader nexusops-local-mcp-1 --as-of 2022-12-31 --course CSE-101 --cohort 2025

## Phase 5 closure review

This review supersedes the controller statuses in the earlier matrix. The
approved formulas and versions remain as listed above. Here, acceptance means
the listed bounded operational scope. Pooled reference indicators remain
approved registry entries pending the owner's release-scope decision.

| Contract | Release status | Scope and acceptance evidence |
|---|---|---|
| demand_count | Accepted for V1 | Grounded skill and validated posting filters. Controller and independent count parity. |
| demand_share | Accepted for V1 | Same scope, all postings denominator. Controller and independent count parity. |
| recorded_share | Accepted for V1 | Same scope, recorded skills denominator. Controller and independent count parity. |
| total_frequency | Proposed V1.1 deferral | Explicit pooled reference scope only. Approved contract and fixture retained. No verified bounded controller route. |
| record_count | Proposed V1.1 deferral | Explicit pooled reference scope only. Approved contract and fixture retained. No verified bounded controller route. |
| row_count | Supporting/internal | Exact Phase 3 posting document count. |
| publication_years | Accepted for V1 | Bounded publication window. Six-year live histogram and incomplete-read tests. |
| peak_year | Accepted for V1 | Same publication window. Live result 2023 and earliest-year tie fixture. |
| demand_growth | Accepted for V1 | Two ordered complete publication months. Positive, zero and negative live cases, plus ambiguous and reversed handoff fixtures. |
| demand_score | Supporting/internal | Monthly component of the average. Operational whole-month window and exact bucket limit apply. |
| average_demand_score | Accepted for V1 | Whole-month window with equal weighting of computable months. Live monthly parity and empty fixtures. |
| skill_frequency_ranking | Accepted for V1 | Full operational snapshot, top 1–50 and up to 500 exact skill buckets. Live 80-bucket verification. |
| top_pair | Accepted for V1 | Operational snapshot only. 8,187 postings for git plus rest api. Scan completed in 42 requests. |
| market_frequency_share | Accepted for V1 | Operational snapshot with at most 500 exact skill buckets. Live Python, low-frequency ModelSim and a confirmed absent ID. |
| documented_course_coverage | Accepted for V1 | Approved witnesses and distinct national course memberships. Independent live Python 13/336. |
| documented_market_curriculum_gap | Accepted for V1 | Synthetic occurrence share minus real course coverage. Independent component parity. |
| documented_content_alignment | Accepted for V1 | One verified program-course key and one market batch. Independent live zero, partial and complete cases. |
| distinct_people | Accepted for V1 | As-of cutoff over all eligible synthetic status records. Live controller returned 13,222 in 33 requests. |
| mean_satisfaction_1_to_5 | Accepted for V1 | One verified program-course key and latest eligible feedback. Live controller returned 3.4281 over 6,069 respondents in six requests. |
| employment | Accepted for V1 | One Gregorian graduation cohort with 6- and 12-month follow-up. Independent eligible, pending, observed, missing and no-job counts. |
| employment_rate_pct_among_observed | Accepted for V1 | Same cohort. Live 2025 rates 44.30% and undefined at 12 months. |

There are 17 accepted public operational indicators, two supporting/internal
contracts and two proposed V1.1 deferrals. The controller handles 19 contracts
including the normal row count path. Incompatible filters and scopes remain
deferred during preflight. In particular, applying a degree or status filter
before selecting each person's latest observation would change the
denominator. The accepted status handoff takes an observation cutoff and
returns the full degree/status breakdown. Course-based metrics require an
exact grounded program/course key. Unsupported filter combinations receive
the controller's standardized capability response before any metric read.

The existing readers share the controller's 60-request and 30-second budget,
including scroll transport and retries. The scroll checks exact initial hit
counts, page completeness, timeouts, shard failures and a 125,000-row cap.
Only aggregate results cross the controller boundary. Pair processing also
bounds the input array size, and alignment fails unavailable for unresolved
course keys or multiple computed market batches. The two independent live
alignment comparisons used bachelor's CSE-104 (100%) and master's AI
NCE-MSC-ARTIFICIAL_INTELLIGENCE-P136 (50%), each in 49 requests.

Negative Python growth was -1.1049723757% from February to March 2023.
ModelSim accounted for 0.0690133300% of recorded skill occurrences, and the
independently confirmed absent label accounted for 0%. The final controller
verifier passed 15 checks, including 10 numerical scenarios and the five
accepted alias target, property-hash and document-count comparisons. All
Elasticsearch verification used read-only requests.

The reference registry describes a pool across four classified source
targets with mixed grains. Phase 3 reference requests authorize one explicit
dataset and classification. An operational handoff would therefore silently
broaden the scope or replace the approved weighted and record denominators.
Keep the existing reference calculators and their fixture evidence. Propose
carrying their bounded, explicitly authorized multi-source controller and
independent live numerical validation to V1.1. The Phase 2 inventory
retained both indicators, so the proposed V1 release scope of 17 operational
public indicators and two internal/supporting contracts requires owner approval.
Until that decision, Phase 5 remains PARTIAL. The two deferred reference
contracts are excluded from pass counts.

Reproduce the live controller checks:

    python -m scripts.verify_nexusops_v1_phase5_controller --docker-reader nexusops-local-mcp-1

Final local verification passed 421 relevant Phase 2–5 regression tests,
123 focused computation tests and 35 SemanticExecution tests. The selections
overlap. Each finished with zero failures, skips or blocked test cases.

## Reference acceptance and Phase 5 closure

The owner rejected the V1.1 deferrals for `total_frequency` and
`record_count`. This section supersedes those two deferral statuses in the
closure table. Both are accepted public V1 reference indicators at version
1.0.0. The other nineteen statuses in the table still apply. The final scope
is 19 public indicators, two supporting/internal contracts, 21 controller
paths and zero proposed metric deferrals.

| Contract | Final status | Numerical acceptance |
|---|---|---|
| total_frequency | Accepted for V1 | Existing rounded sum of posting skill occurrences and eligible fixture frequency weights. A fixture-only Programming request returned 1,760 weighted occurrences. |
| record_count | Accepted for V1 | Existing sum of matching posting records and eligible fixture observations. The same Programming request returned three contributing records. |

An explicit structured reference goal lists each dataset/classification pair
and supplies a compatible single-source anchor and a grounded skill equality.
SemanticExecution checks the complete plan before transport. Each source must
resolve to the exact registered reference target. The reader preflights every
mapping and projection, then verifies each record's source target,
classification and registered identity. Repeated skill labels contribute
once per posting. Duplicate record identities within a source make the result
unavailable. The verified source evidence includes classification, grain,
dataset, alias, backing target, records read, matching records and occurrence
weight. The existing calculator still decides eligibility for fixture weights
and scores. The Phase 6 retrieval contracts have a different evidence
projection and were left outside this computational handoff.

The per-source scan uses the existing 125,000-row cap and the same 60-request,
30-second budget shared by the semantic turn. A full-pool two-metric
request used 54 requests. The IranITJobs text source requires at least one
selected structured lexicon source. Exact normalized text matching uses only
vocabulary from the selected pool, so a change of source selection can change
text matches. Mixed grains remain visible in the evidence. Weighted pooled
frequencies cannot estimate national vacancies. The new handoff is available
to structured validated reference goals. Existing single-source selection and
operational defaults remain in effect for language resolution.

Focused reference authorization and computation tests passed 12, the
combined reference and SemanticExecution selection passed 47, and the Phase
2–5 regression selection passed 436. All had zero failures, skips and blocked
tests. The selections overlap.

    python -m pytest -q tests/test_phase5_reference_metrics.py tests/test_semantic_execution.py
    python -m scripts.verify_nexusops_v1_phase5_reference --docker-reader nexusops-local-mcp-1

The independent live verifier passed eight paired numerical scenarios
(16 metric comparisons), five operational parity checks and four reference
parity checks, with zero failures, skips or blocked checks. Full-pool
SQL Server matched 4,669 weighted occurrences and 4,669 records, including
4,538 real JobVision records and 131 IranITJobs records. Full-pool Programming
matched 2,153 weighted occurrences from 396 records: 393 IranITJobs postings
plus three fixture observations carrying a combined weight of 1,760. The
low-frequency ANSYS case returned one occurrence and one contributing record.
An absent skill returned zero for both metrics across all four sources.
Reference document counts of 29,900, 600, 1,300 and 60 and their mapping
targets and hashes matched before and after the read-only verification.
The five operational aliases matched their accepted baselines.

Phase 5 status is COMPLETE for the approved computational controller scope.
