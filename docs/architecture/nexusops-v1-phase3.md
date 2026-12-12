# NexusOps v1 Phase 3 acceptance record

Baseline: e98de92722c1e61a34227e5a834ee94016a1dc30.

| Requirement | Component | Acceptance check |
|---|---|---|
| P3-1 | Typed analytical reads | Registry-only target and field resolution, read-only operations, strict types, explicit reference classification, exact totals and bounded pages. Invalid requests make zero backend calls. |
| P3-2 | Analytical primitives | Compare projected search, sort, exact counts, composite grouping and distinct keys, calendar buckets, and numeric metrics to independent expected results. Distinguish missing values and exactness from page completeness. |
| P3-3 | Relationship execution | Exercise all seven registered contracts, batched lookups, exact keys, repeated observations, latest date selection and diagnostic results. Reject ambiguous identities and unresolved explicit prior references. |
| P3-4 | Result and reliability | Typed versioned results, provenance, timed execution, bounded retries and requests, distinct failure statuses and sanitized errors. Test timeout, unavailable, authorization, partial and malformed responses. |
| P3-5 | Compatibility and preservation | Phase 2 and adapter regressions, representative consumer integration, independent read-only live checks, compare mappings, alias targets, counts, service identities and workflow revisions before and after. |

## Technical design

The existing analytics pipeline resolves fields, validates a general query model,
builds a filter and aggregation plan, and formats compatibility responses.
Its Elasticsearch adapter already translates validated filter and metric
operations. Existing domain consumers also build direct search and scan
queries. These provide useful evidence for requirements, but raw request
syntax, top-term buckets and scan logic do not form the v1 access contract.
Intake and publication have an independent validation, write, and readback
boundary and continue to use their existing interfaces.

The shared analytical service validates logical requests using Phase 2
contracts and reuses the filter and metric models and Elasticsearch adapter.
The adapter owns transport, DSL and response decoding. Exact grouping uses
composite buckets, and explicitly bounded dates constrain calendar buckets.
Relationship requests name a registered contract and select a bounded cohort.
The engine uses exact batched lookups, identifies missing and ambiguous keys,
and returns one row per selected endpoint record with a bounded match list.
Skill comparison returns independent endpoint aggregates. Existing public
compatibility paths remain available and a focused retained reader will
exercise the new interface without changing indicator formulas or response
shapes. Scope violations, incomplete execution and budget exhaustion fail
closed. Multi-request reads target the current alias views and provide no
transactional snapshot guarantee.

## Interfaces and compatibility

Use AnalyticalAccess.execute(ReadRequest(...)) for discovery, projected
structured search, exact count, batched named counts, numeric aggregation,
composite grouping and distinct keys, and calendar buckets. Filters,
metrics and sorting reuse the Analytics Engine model objects. Use
RelationshipAccess.execute(RelationshipRequest(...)) for the seven logical
relationships. Both return ReadResult version 1.0, with scope, source,
classification, grain, count units, applied filters, completeness, date and
key diagnostics where applicable, provenance, execution time, request
count and a correlation ID. Callers supplying their own adapter or client
retain ownership. The default access object supports explicit closing and
the context manager protocol.

The existing adapter owns Elasticsearch query translation and response
decoding, using its existing filter and metric builders. The v1 entry uses a
new typed plan for exact grouping and pagination rather than using the
legacy top-terms aggregation to count distinct entities. Legacy public
analytics and intake callers retain their adapter interfaces. The retained
named-skill market reader uses one shared named-count request, derives the
same denominators and preserves its response. The metric registry and all
19 accepted metric definitions are byte-for-byte unchanged.

The runtime enforces 500 records or buckets per page, a 5,000-document
select window, 25 lookup keys per batch, up to 2,500 match rows and 60
transport attempts per relationship, with a 30-second execution deadline.
A request is limited to eight seconds of transport time, with an earlier
search timeout and at most one retry on an eligible transient failure.
The budget includes retries. Invalid requests and authorization failures
make zero retry attempts. Partial, unavailable, authorization, schema and
timeout failures return structured status and error codes without raw
backend messages. Cursor pagination reports exact returned keys and
explicit continuation. Multi-valued skill arrays cannot act as one part
of a composite identity. A window or match-limit failure never produces
a complete join. Unbounded fan-out can be handled by querying narrower
cohorts. Live latencies are single-run observations.

## Verification

Run the read-only local source implementation against the existing
operational reader:

```powershell
python -m scripts.verify_nexusops_v1_phase3 --docker-reader nexusops-local-mcp-1
```

The optional reader command uses stdin and stdout on the installed client in
the existing MCP container. It uses its configured identity and TLS. No
listener, container or deployment is created. The independent comparisons
use separate bounded Elasticsearch requests. The recorded timing run took 5,324.7 ms
including 26 independent comparison requests and initial client startup. The final rerun included the catalog and program-rule type checks and took 2,152.7 ms with 29 independent requests.

| Dataset alias | Mapped fields | Exact document count |
|---|---:|---:|
| curriculum_catalog_national_real | 34 | 336 |
| curriculum_program_rules_national_real | 30 | 2 |
| course_skill_evidence_real | 29 | 854 |
| job_postings_synthetic_iran_ce | 18 | 100,000 |
| student_outcomes_synthetic_iran_ce | 64 | 629,272 |

All 175 operational mapping properties and date formats matched their
contracts. Physical record-type counts were checked independently for the
catalog, program rules and student outcomes. A projected, sorted posting query returned non-overlapping
pages. The Python posting filter returned 22,029 matches. The exact
outcomes grouping produced ten record types summing to 629,272.
Calendar publication counts for 2020–2025 were 12,000, 14,500, 17,000,
20,000, 18,500 and 18,000. The sum of curriculum credits was 975.0.
These four grouped, filtered, calendar and numeric reads used one request
each and took 80.0 ms combined in the timing run.

| Relationship | Expected and observed | Requests | Observed ms |
|---|---|---:|---:|
| course_witness | 3 course keys, 2 matched, 6 approved witnesses, 1 without a qualifying witness | 3 | 75.6 |
| witness_market_skill | Python, Linux and Power BI each matched independent documented-course and posting aggregates | 2 | 41.2 |
| attempt_catalog_course | 36 attempt records resolved by catalog owner and course code | 3 | 109.1 |
| feedback_catalog_course | 18 latest eligible feedback records resolved to their exact program-course pairs | 2 | 48.9 |
| profile_status_person | 3 people matched the independent date and record-ID latest-status selection | 3 | 72.7 |
| episode_component | 6 paths resolved to 18 components, and all 18 components resolved back to their own path | 3 + 2 | 68.8 + 56.0 |
| episode_prior_path | All 427 explicit links resolved for the same person, with zero unresolved or ambiguous targets | 19 | 2,305.2 |

The regression command used a fresh pytest scratch directory and SQLite UI
test state, with NEXUSOPS_MAIN_OUTCOMES_TEST_FILE pointing to the existing
reviewed JSONL after its pinned SHA-256 was checked:

```powershell
$scratch = Join-Path ([System.IO.Path]::GetTempPath()) ('nexusops-phase3-' + [guid]::NewGuid().ToString('N'))
$env:NEXUSOPS_UI_STATE_FILE = Join-Path $scratch 'ui-state.json'
$reviewed = 'D:/Downloads/NexusOps-Iran-CE-Student-Outcomes-Synthetic-Main-v1.jsonl'
if ((Get-FileHash -LiteralPath $reviewed).Hash -ne '2e8fd578ebca8aa1e41d895909705ddd1725281edcf4fe7c9577bdcb19baa640') { throw 'Fixture digest mismatch' }
$env:NEXUSOPS_MAIN_OUTCOMES_TEST_FILE = $reviewed
python -m pytest -q -p no:cacheprovider --basetemp $scratch --tb=short tests/test_phase3_analytical_access.py tests/test_phase2_semantics.py tests/test_dataset_registry.py tests/test_adapter_registry.py tests/test_persian_data_gateway.py tests/test_student_outcomes_publication.py tests/test_student_outcomes_main_publication.py tests/test_course_alignment.py tests/test_unified_market_analytics.py tests/test_university_market_analytics.py tests/test_data_layer_reference_case.py tests/test_analytics_real_alias.py tests/test_analytics_pipeline_integration.py tests/test_retained_ui_catalog.py tests/test_retired_coverage_route.py tests/test_synthetic_query_isolation.py tests/test_analytics_tool_boundary.py tests/test_advanced_analytics_planning.py tests/test_national_curriculum_gaps.py tests/test_unified_curriculum_gaps.py
```

The last broad regression run returned 256 passed, zero failed and zero
skipped. A subsequent focused run of tests/test_phase3_analytical_access.py
returned 43 passed after adding component-to-path lookup and its orphan
regression. Across unique checks, 257 passed (214 retained and 43 Phase 3).
Earlier focused collection failed because a parameter was named request,
which pytest reserves. Renaming it restored collection. Review also exposed
implicit classification overrides, unbounded-width integer filters, and
orphan components invisible from a path-only entry. Preflight now validates
classification/record type and integer ranges. Component-anchored lookup
reports an orphan explicitly. The final focused and live checks passed.

## Infrastructure and remaining integration

Before and after snapshots matched all five alias targets and write-index
flags, mapping SHA-256 values and counts. Docker image IDs and startup
timestamps for the existing UI, MCP and n8n services matched. Production
workflow tful5Cg4acuqsUTJ retained active revision
22ad585d-4d99-423e-bf53-20912ac67ad7. The v1 workflow
4LrG7V023b4xNeHH stayed unpublished and empty at revision
78c0838e-5c6b-4e7e-9423-434e134adfbe. No workflow, route, index,
document, mapping, credential, permission or infrastructure mutation was
performed. The existing unstaged adapter import change was excluded from
the source commit.

Phase 3 source acceptance passes. The v1 chat workflow has no executable
path, so end-to-end chat is not applicable here. MCP and n8n integration,
deployment, and wider migration of compatibility consumers are deferred.
Analytical pagination reads the current alias views, which can change
between requests. A stable cross-request snapshot is outside this contract.

## Final correction requirements

- Classification isolation must constrain every data query, including
  explicit reference requests and nested caller filters. Schema-only
  discovery stays a metadata operation. Prove missing and mixed classes
  cannot contribute, and reject unsafe reference mappings.
- Documented skill coverage must validate every candidate composite course
  key through the registered catalog endpoint. Prove orphan, missing and
  ambiguous cases, repeated witnesses and budget failures.
- Integrated acceptance covers groups A–G with independent read-only
  expectations, individual evidence, reviewed fixture replays, and
  before/after infrastructure comparison.

### Corrections and reconciliation

The reference path resolved an authorized alias but only operational reads
received the mandatory classification predicate. All data operations now
add the authorized classification as an outer conjunction, even when the
request supplies a nested Boolean group. Reference reads first check that
the live mapping supports exact classification without defaulting missing
values. Unsuitable mappings fail before data search. Schema discovery
continues to inspect metadata without a document-class constraint.
Controlled fixtures verified count, projected search, named count,
grouping and aggregation across real, synthetic and unclassified rows.

The witness-to-market comparison previously counted approved evidence keys
before checking catalog membership. It now resolves every candidate
program/course pair in bounded batches through the existing catalog
relationship endpoint. It deduplicates memberships, reports missing and
orphan witness counts, and fails closed on ambiguous catalog identities,
unfinished lookup, or expansion limits. The market side remains an
independent posting count. All 19 metric contracts are unchanged.

Run the integrated evidence generator in the existing checkout:

```powershell
python -m scripts.verify_nexusops_v1_phase3 --docker-reader nexusops-local-mcp-1 --acceptance-output docs/architecture/nexusops-v1-phase3-acceptance.json
```

| Group | Requirement | Passed |
|---|---|---:|
| A | Dataset and schema integrity | 10 |
| B | Retrieval and filtering | 16 |
| C | Aggregation primitives | 16 |
| D | Seven relationship contracts | 38 |
| E | Operational/reference isolation | 8 |
| F | Boundary and rejection behavior | 10 |
| G | Reliability, repeatability and performance | 7 |
| Total | Integrated acceptance | 105 |

The evidence file separates 90 successful live-data scenarios, 13
pre-transport rejections, and two application-side budget controls using
bounded live reads. No server failure was induced. Repeated reads within
one repeatability scenario are verification steps for that scenario.
Independent Elasticsearch reads and deterministic calculations supplied the
expected values. Individual inputs, results, diagnostics, durations, request
counts, classification and trace IDs are recorded. The measured scenarios used 176 execution requests plus 95 independent comparison and sampling requests. Transport-backed scenario latency had a median of 14.805 ms and a maximum of 795.230 ms. Record-level identifiers
and record collections are represented by digests in committed evidence.

Representative expected and observed results agree. The operational
scenario contains 100,000 postings and 22,029 exact Python matches.
The independently filtered reference aliases contain 29,900 real and 600
synthetic postings. Python has 13 documented national course memberships.
The complete prior-episode test reconciled all 427 links against exact
same-person target keys in 19 requests. Discovery compared all 175 mapped
properties, and independent grouping reconciled actual physical record
types for the catalog, rules and outcomes. Annual and monthly buckets,
numeric statistics and independent projected pages also reconciled.

The final regression selection uses the command above in the Verification
section, with the original reviewed main-outcomes JSONL checked against its
pinned SHA-256. It passed 274 tests, with zero failures and zero skips.
This includes 60 focused Phase 3 cases, including controlled transport
failure, authorization, partial responses, retry and budget behavior,
and all five publication fixture replays. The replays used the fake cluster
and made no live publication.

The before and after readbacks matched for all five alias targets,
write-index flags, document counts and mapping hashes, as well as the
serving container IDs, image revisions and start times. Both n8n workflow
IDs and revision states matched. The v1 workflow still has no active
revision. No data, credentials, permissions, infrastructure, production
route or workflow was changed. No deployment took place.

Final Phase 3 integrated acceptance passes. Reference targets with unsafe
classification mappings require an explicit contract correction before
their data can be read. Live acceptance uses stable views, and pagination
does not provide a cross-request snapshot. End-to-end v1 chat remains
deferred to its integration phase. Phase 4 has not begun.
