# NexusOps v1 Phase 2 acceptance record

Baseline: 37e9d30219c0cf04e869248ae32c0445cb8fa265.

| Requirement | Component | Expected evidence |
|---|---|---|
| P2-1 | Dataset and scope resolution | Exactly five default aliases; explicit reference resolution; unsupported scope, dataset and field rejected. |
| P2-2 | Live query contracts | Registered operational types match the live mappings; record types and key completeness recorded; student academic fields resolve without changing publication mappings. |
| P2-3 | Relationship registry and entity dictionary | Existing scoped keys and supported record types resolve; ambiguous, missing or unsupported keys have documented handling and negative checks. |
| P2-4 | Metric registry | 19 approved indicators resolve with versions, formulas, inputs, denominators and limitations; existing calculation regressions pass. |
| P2-5 | Configuration control | Focused source changes and fast-forward only; read-only Elasticsearch validation; workflow and serving routes remain untouched. |

Design review: extend the existing dataset registry. Resolve operational read
contracts from existing profile and mapping definitions, isolate the publication
mapping from read-side changes, and use existing metric formula definitions where
available. Join contracts must preserve grain and expose missingness and
duplicate handling. No deployment or chat integration is required for this
source phase. The empty v1 workflow cannot exercise an end-to-end contract yet.

## Technical review and verification results

The Dataset Registry builds operational reads from the existing profiles and
strict mapping declarations. Its Scope Registry uses five fixed targets by
default. Other registered profiles resolve through an explicitly selected
reference target. The serving MCP and its legacy search and analytics routes
remain on their deployed revision. The Scope Registry applies to v1
operational consumers as they adopt these contracts.

The Metric Registry uses the retained operational calculation paths as its
inventory. The source baseline gives a count of 19 and does not enumerate
their IDs. Registry version 1.0.0 records existing behavior for previously
unversioned outputs. The two monthly score contracts retain version 2.0.0.
The existing numerical implementations and rounding rules are preserved.

### P2-1 and P2-2 — Operational scope and schema

The live MCP reader issued GET /<alias>/_mapping and size-zero searches with
track_total_hits, exists filters and record_type buckets through the existing
nexusops-local-mcp-1 container using docker exec -i and its configured TLS
and read identity. Searches disallowed partial results. The returned mapping
properties, including strict_date formats, matched the checkout's contracts
for all five aliases.

| Alias | Documents | Matching fields | Relevant completeness |
|---|---:|---:|---|
| curriculum_catalog_national_real | 336 | 34 | 336 program/course keys and syllabus text values. Specialization present in 256. |
| curriculum_program_rules_national_real | 2 | 30 | Both program IDs, record types and total credits present. Optional credit components vary by rule. |
| course_skill_evidence_real | 854 | 29 | All program/course/skill IDs, evidence status and source text present. Term present in 664 and taxonomy version in 841. |
| job_postings_synthetic_iran_ce | 100,000 | 18 | All posting IDs, publication dates, skills and classification present. |
| student_outcomes_synthetic_iran_ce | 629,272 | 64 | All record IDs, person IDs, program IDs and record types present. Degree-episode ID in 473,777. Prior-episode ID in 3,843 rows across record types. |

The student query profile derived its types from the pilot mapping and
omitted live academic-path fields. The gateway also repeated the academic V2
mapping extension in two places. Query discovery, intake review and the
existing publication code now share the academic mapping definitions. The
pilot contract remains separately versioned and the existing publishing
decisions are preserved.

### P2-3 — Relationships

Exact keywords and paged composite aggregations verified the following
relationships. Their contracts specify the allowed record type, keys,
cardinality, duplicate handling and treatment of unmatched records.

- The 336 national catalog program/course pairs were unique. Witnesses
  covered 318 distinct course pairs with zero orphans and zero repeated
  program/course/skill keys. Unmatched courses have no qualifying witness in
  the selected evidence scope.
- The six existing skill crosswalk entries had indexed evidence on both
  sides. The course and posting counts are independent and use distinct
  denominators.
- All 315 distinct academic-attempt course pairs resolved via
  catalog_program_id and course_id. All 54 feedback course pairs resolved.
- All 14,000 student-profile IDs were unique and matched the 14,000 people
  observed in student_status. Person counts and episode counts have
  different grains.
- All 14,427 academic-path person/episode keys were unique. Components
  resolved to all 14,427 keys. All 427 academic paths with an explicit
  prior-episode link resolved for the same person.
- Graduate outcomes had zero duplicate person/horizon keys in the live
  snapshot. The existing follow-up calculation matches a horizon to its
  graduation baseline and rejects duplicates.
- The 9 catalog program IDs and 2 program-rule/structure IDs were disjoint.
  No catalog-to-rule join was registered. A degree or title match would
  produce unsupported relationships.

### P2-4 — Unit, negative and regression checks

The expanded suite used an isolated pytest scratch directory and SQLite UI
test state, with no service or index created:

```powershell
python -m pytest -q -p no:cacheprovider --basetemp $phase2Tmp --tb=short tests/test_phase2_semantics.py tests/test_dataset_registry.py tests/test_adapter_registry.py tests/test_persian_data_gateway.py tests/test_student_outcomes_publication.py tests/test_student_outcomes_main_publication.py tests/test_course_alignment.py tests/test_unified_market_analytics.py tests/test_university_market_analytics.py tests/test_data_layer_reference_case.py tests/test_analytics_real_alias.py tests/test_analytics_pipeline_integration.py tests/test_retained_ui_catalog.py tests/test_retired_coverage_route.py tests/test_synthetic_query_isolation.py
```

Observed 163 passed, 5 skipped, zero failures. The skipped replay tests
require the exact reviewed main-outcomes JSONL via
NEXUSOPS_MAIN_OUTCOMES_TEST_FILE, which was absent from the checkout.
The rerun corrected a default pytest temp-directory permission failure, two
gateway tests that shared the allowlist bootstrap state, and a stale outcome
test that bypassed the required n8n route configuration. The outcome test
now exercises the retained calculations against independently generated
expectations. No serving behavior changed to accommodate those tests.

The read-only January 2023 Python scenario check expected the exact share
from independent all-postings, recorded-skills and matching-skill counts.
The respective counts were 1,667, 1,667 and 359. The local computation
returned the independently calculated 21.5356928614277%. The focused monthly
regression also verified deduplication, a zero denominator and equal weighting
of computable months.

### P2-5 — Configuration control

Readback from n8n showed active production workflow tful5Cg4acuqsUTJ still at
revision 22ad585d-4d99-423e-bf53-20912ac67ad7, and v1 workflow
4LrG7V023b4xNeHH still empty and unpublished at
78c0838e-5c6b-4e7e-9423-434e134adfbe. The v1 workflow has no active revision.
No end-to-end chat execution was available for the empty v1 workflow.
The live checks used the Phase 1 runtime and produced no Elasticsearch
mutations. Source publication does not deploy this change.

## Final acceptance review requirements

Use the operator-approved inventory to verify each indicator's identity,
formula, version and scope. Check the peak-year tie and empty cases,
distinguish the two pooled reference counts from posting and row counts, and
verify the monthly component and its parent separately. Exercise the
existing implementations and compare bounded live Elasticsearch counts with
independent expectations. Verify the SHA-256 of any reviewed main-outcomes
fixture before running the five replay checks against their fake cluster.

### Approved indicator inventory

| Approved capability | Registry ID | Meaning |
|---|---|---|
| Demand count | demand_count | Postings containing the selected skill. |
| Demand share | demand_share | Matching postings divided by all scoped postings, as a percentage. |
| Recorded share | recorded_share | Matching postings divided by scoped postings with indexed skills, as a percentage. |
| Total frequency | total_frequency | Matching posting occurrences plus eligible reference-fixture frequency weights, rounded to two decimals. |
| Record count | record_count | Matching posting records plus the number of eligible reference-fixture observations for the skill. |
| Skill frequency ranking | skill_frequency_ranking | Count each canonical skill once per posting, then rank by descending count and skill ID. |
| Skill-pair co-occurrence | top_pair | Count each unordered pair of distinct canonical skills once per posting and report the leading pair. |
| Annual posting count | publication_years | Count scoped posting documents by publication year. |
| Peak publication year | peak_year | Select the year with the largest annual count, choosing the earliest year on a tie. Empty results have no peak. |
| Monthly demand growth | demand_growth | Percentage change between two publication-month posting shares, relative to the earlier share. |
| Market skill frequency share | market_frequency_share | Percentage of all deduplicated posting-skill occurrences attributable to the selected skill. |
| Documented national curriculum coverage | documented_course_coverage | Percentage of national program-course pairs with approved explicit textual evidence of the skill. |
| Documented market-curriculum gap | documented_market_curriculum_gap | Market skill frequency share minus curriculum coverage, in percentage points. |
| Documented content alignment | documented_content_alignment | Percentage of distinct documented course skills matched in the selected market evidence. |
| Unique student status counts | distinct_people | Count unique people using their latest eligible status as of the requested date. |
| Average course satisfaction | mean_satisfaction_1_to_5 | Mean of the latest eligible course feedback per respondent. |
| Employment follow-up categories | employment | Eligible, observed, employed, no job observed, missing, and pending counts by horizon. |
| Observed employment rate | employment_rate_pct_among_observed | Observed employed divided by observed follow-ups at the selected horizon, as a percentage. |
| Average demand score | average_demand_score | Arithmetic mean of unrounded monthly demand scores with nonzero denominators. |

The registry has 19 approved indicator identities. The two pooled measures
use the configured reference pool and stay outside the default operational
scope. The existing operational scenario's posting_frequency label resolves
to the same contract as demand_count. Supporting scenario row_count counts
all scoped posting documents, including those without the selected skill.
It has its own contract and does not resolve to pooled record_count. The
monthly report's frequency is a supporting count of distinct matching
posting IDs over the selected period. The monthly demand_score is a
registered component that divides distinct matching postings by distinct
postings with recorded skills in one publication month and yields no score
for an empty denominator. Peak year depends on the annual count series.
The pooled reference calculation also exposes an older 0–5 score under the
same average_demand_score response label. The approved registry entry uses
the operational publication-month percentage and its version 2.0.0.
The other approved indicators retain registry version 1.0.0. No calculation
or response shape was changed in the acceptance review.

### Final verification results

The five previously skipped tests used the existing reviewed file
D:/Downloads/NexusOps-Iran-CE-Student-Outcomes-Synthetic-Main-v1.jsonl.
Its SHA-256 matched the pinned digest
2e8fd578ebca8aa1e41d895909705ddd1725281edcf4fe7c9577bdcb19baa640.
All five tests in tests/test_student_outcomes_main_publication.py passed:
136,055-row strict mapping and exact readback on the fake cluster,
idempotent repeat, refusal to promote on partial bulk or readback mismatch,
late invalid chronology rejection, and the main-fixture outcomes
calculations. These replay guarantees are verified for the test harness.
The mapping refactor leaves the base main/pilot schema in place, and the
academic V2 read schema independently matched the live mapping. No
publication was executed against Elasticsearch.

The same targeted pytest regression suite listed above ran with the replay
file isolated in its own invocation. The remaining selection passed 169
tests, and the reviewed-file invocation passed five, for a combined
174 passed, zero skipped and zero failed. Assertions checked versioned
identity, dependencies, input scope, count units and formulas, alias
equivalence, peak-year ties and empty results, skill alias deduplication
and pair co-occurrence. The separate pooled fixture produced Python
total_frequency 103 and record_count 4 with the existing calculation.

Live read-only checks compared all five operational mappings with the
registry and verified that all fields requested by the four pooled
reference sources were mapped. Elasticsearch's calendar-year histogram
counted 12,000 (2020), 14,500 (2021), 17,000 (2022), 20,000 (2023),
18,500 (2024), and 18,000 (2025). The independent total was 100,000
and the peak was 2023. A bounded live read of 3,334 unique posting IDs
exercised the local monthly calculation for January and February 2023.
Independent Elasticsearch filters counted 359 and 362 Python postings out
of 1,667 recorded-skill postings per month. The calculated mean was
21.62567487% and relative share growth was 0.83565460%, both matching the
independent rational calculation.

Phase 2 source acceptance is complete. These checks cover source contracts,
the exact fixture and read-only live inputs. The unpublished v1 workflow
has no executable chat path for end-to-end verification.
