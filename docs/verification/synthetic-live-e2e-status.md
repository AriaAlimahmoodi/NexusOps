# Synthetic live end-to-end verification status

## Status: synthetic-only guard added; live proof remains unverified

Earlier live requests `nx-3` and `nx-5` cannot be certified as synthetic-only.
Their route metadata is audited below; neither response is reproduced. A
follow-up sent four explicitly synthetic-only requests through the local chat
webhook. Each webhook returned HTTP 200 and a trace ID, but the response did not
include tool, index, or classification metadata. Therefore none is counted as a
verified synthetic-only query, and HTTP 200 is not treated as proof that the
downstream tool completed.

The verification used the local n8n 2.45.6 instance, local Ollama model
`qwen3:4b`, local MCP service, and the published synthetic Elasticsearch
aliases. No external API was called. The live traces below are the IDs returned
by the chat workflow; n8n execution IDs were not exposed in the webhook
response. A read-only request to the local n8n executions endpoint returned
HTTP 401, and no credentials were used to access it.

## Live request record

| Trace | Request | Result and evidence | Elapsed |
| --- | --- | --- | ---: |
| `nx-2` | Synthetic skill-demand analysis | Live response returned. Its `job_postings_count` label did not establish that the values represented individual postings, so no count is treated as verified evidence. | approximately 62 s |
| `nx-3` | Generic course lookup | Routed to `search_elasticsearch` without classification. Exact indexes searched are not recorded; excluded as unverified. | not recorded |
| `nx-4` | Query after publishing a synthetic freshness probe | The post-start request returned the new synthetic probe. A direct read of `university_courses_synthetic` independently confirmed the document with ID `SYN-IR-SUT-BSC-CE-C002`, its updated synthetic name, and `data_classification=synthetic`. No service restart occurred between publication and query. | approximately 84 s |
| `nx-5` | Top skill-gap request | Routed to `get_top_skill_gaps` without classification; the historical implementation targeted unqualified `skill_mapping`. Exact backing target is unknown; excluded as unverified. | 69.144 s |
| `nx-6` | Synthetic curriculum recommendations | Live response returned ten recommendations and included the freshness-probe course `SYN-IR-SUT-BSC-CE-C002` with the updated name. The domain-analysis implementation obtains skill gaps through the registered `skill_mapping` dataset, whose default analytics classification resolves to its synthetic index. | 60.250 s |
| `nx-7` | Synthetic skill-gap analysis | Live response returned five aggregated synthetic skill/course combinations. The request explicitly selected `analyze_university_market` with `analysis_type=skill_gaps`; the analytics dataset resolver defaults to the synthetic index. | 66.361 s |

For `nx-5`, the local request took 69.144 s and the workflow-reported total was
68.989 s (pre-answer pipeline 44.326 s; answer generation and composition
24.663 s). For `nx-6`, the corresponding values were 60.250 s and 60.101 s
(35.007 s; 25.094 s). For `nx-7`, they were 66.361 s and 66.063 s (47.729 s;
18.334 s). The webhook supplied trace IDs but no n8n execution IDs.

Historical code-path notes:

- The prior `nx-3` request supplied only a `query` argument. The historical
  `search_elasticsearch` implementation iterated the unqualified targets
  `university_graduates`, `university_courses`, `course_graduate_records`,
  `labor_market`, and `skill_mapping`, without a classification filter. The
  execution metadata does not say which targets existed or were searched, so
  its actual index/alias cannot be determined.
- The prior `nx-5` request supplied only `limit`. Its historical
  `get_top_skill_gaps` implementation searched unqualified `skill_mapping`
  with an `exists market_gap` query and no classification filter. The actual
  alias/backing target cannot be determined from the trace metadata.

Both traces are **unverified**, not successful synthetic-only evidence. No
document contents or response text were inspected for this audit.

## Synthetic-only routing guard

The current code requires explicit classification at the MCP boundary.
Specialized market-skill tools and generic document search resolve indexes
through the classified dataset registry and add a mandatory
`data_classification=synthetic` filter for synthetic requests. Analytics
requests require `options.data_classification`, the Elasticsearch adapter
checks the resolved target against the registry, and the workflow's
deterministic routes supply the synthetic classification. The workflow and
`skill_evidence` tool reject synthetic-only requests that would select the
unscoped evidence route. Missing or unavailable synthetic indexes fail closed;
there is no fallback to a generic or real index.

## Follow-up synthetic-only chat attempts

| Trace | Requested path | Webhook result | Source metadata |
| --- | --- | --- | --- |
| `nx-910` | Skill demand | HTTP 200; 101.417 s | Tool, alias, and classification not present; answer-generation timing was 0 ms; unverified |
| `nx-911` | Skill gaps | HTTP 200; 37.584 s | Tool, alias, and classification not present; answer-generation timing was 0 ms; unverified |
| `nx-912` | Curriculum recommendation | HTTP 200; 94.062 s | Tool, alias, and classification not present; answer-generation timing was 0 ms; unverified |
| `nx-913` | Freshness lookup | HTTP 200; 38.392 s | Tool, alias, and classification not present; answer-generation timing was 0 ms; unverified |

These are chat trace IDs, not n8n execution IDs. The configured local
executions endpoint previously returned HTTP 401; no alternate credential was
tried and no execution ID is inferred. The webhook response did not expose the
MCP request metadata needed to certify the actual tool/index/filter for these
four attempts.

The earlier `nx-906`–`nx-909` batch was sent before the updated MCP process was
reloaded and is excluded as well. Its route cannot be certified from the
available webhook metadata.

Separate live MCP calls, made after the updated server was loaded, returned
source metadata without displaying or storing document contents:

| Purpose | Tool | Classification | Reported target |
| --- | --- | --- | --- |
| Skill demand | `get_top_market_skills` | `synthetic` | `labor_market` |
| Skill gaps | `get_top_skill_gaps` | `synthetic` | `skill_mapping_synthetic` |
| Curriculum recommendations | `analyze_university_market` | `synthetic` | `skill_mapping_synthetic` |
| Freshness lookup for `C002` | `search_elasticsearch` | `synthetic` | `university_courses_synthetic`, `course_graduate_records_synthetic`, `skill_mapping_synthetic` |

The registry defines `labor_market` as a synthetic target distinct from
`labor_market_real`; Elasticsearch metadata shows it is a concrete index
rather than a suffixed synthetic alias. The skill-demand request also requires
the `data_classification=synthetic` filter. Regression tests verify that each
synthetic search/aggregation query includes that filter. These direct MCP
checks validate backend source metadata, but are not correlated to the four
chat traces and do not replace the missing n8n execution evidence.

## Synthetic publication and audit

The local synthetic publication completed after a green-cluster preflight. All
five synthetic aliases were atomically switched and audited:

| Alias | Documents |
| --- | ---: |
| `university_graduates_synthetic` | 1,256 |
| `university_courses_synthetic` | 367 |
| `course_graduate_records_synthetic` | 8,256 |
| `skill_mapping_synthetic` | 633 |
| `job_postings_synthetic` | 600 |

The five active mappings matched the registry, relationship checks passed, and
the six job fields each had 100 synthetic postings. Real aliases were disjoint
from synthetic targets; previous backing indices were retained. The published
graduate audit found no `graduation_year=9999`; generated graduate years are in
the documented 2015–2024 range. See `synthetic-domain-coverage.json` and
`synthetic-graduate-candidate-supplement.json`.

## Interpretation and limitations

- The historical demand, gap, recommendation, and freshness responses are
  synthetic-scenario reports only, not labor-market measurements or claims
  about Iran. The four follow-up attempts above are not counted as verified
  synthetic-only results.
- `nx-3` and `nx-5` are excluded because synthetic-only scope was not
  established. The `nx-5` implementation is demonstrably unqualified; no
  contents from either excluded response are recorded here.
- The earlier unscoped routes prevent certifying that no non-synthetic index
  was read in that run. The code now fails closed, but the follow-up webhook
  did not expose enough metadata to prove each live request used the guard.
- n8n execution IDs remain unavailable; only workflow trace IDs and elapsed
  times are recorded. No ID is inferred.
- Final local validation after the report update: 770 tests passed;
  `compileall` passed; `git diff --check` passed.
- GitHub Actions has not yet been triggered for the final changes.
