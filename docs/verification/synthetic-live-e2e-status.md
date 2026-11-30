# Synthetic live end-to-end verification status

## Status: partial live pass; synthetic-only scope was not maintained for every request

The local chat workflow, n8n, Ollama, MCP, and Elasticsearch were exercised. The
intended demand, skill-gap, curriculum-recommendation, and post-publication
freshness paths produced live responses. However, two extra requests were routed
through generic/unscoped tools and cannot be certified as synthetic-only. Their
results are excluded below and are not reproduced. This report does not claim
that every live request stayed within synthetic data.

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
| `nx-3` | Generic course lookup | The request was not explicitly scoped to a synthetic dataset. The returned course identity was not found in the synthetic alias; this response is excluded and no result details are repeated. | not recorded |
| `nx-4` | Query after publishing a synthetic freshness probe | The post-start request returned the new synthetic probe. A direct read of `university_courses_synthetic` independently confirmed the document with ID `SYN-IR-SUT-BSC-CE-C002`, its updated synthetic name, and `data_classification=synthetic`. No service restart occurred between publication and query. | approximately 84 s |
| `nx-5` | Top skill-gap request | The request was routed to `get_top_skill_gaps`, whose implementation uses the unqualified Elasticsearch index `skill_mapping`. This is not a synthetic-only route. The response is excluded and no result details are repeated. This was an unintended non-synthetic-scope read; no further requests used this tool. | 69.144 s |
| `nx-6` | Synthetic curriculum recommendations | Live response returned ten recommendations and included the freshness-probe course `SYN-IR-SUT-BSC-CE-C002` with the updated name. The domain-analysis implementation obtains skill gaps through the registered `skill_mapping` dataset, whose default analytics classification resolves to its synthetic index. | 60.250 s |
| `nx-7` | Synthetic skill-gap analysis | Live response returned five aggregated synthetic skill/course combinations. The request explicitly selected `analyze_university_market` with `analysis_type=skill_gaps`; the analytics dataset resolver defaults to the synthetic index. | 66.361 s |

For `nx-5`, the local request took 69.144 s and the workflow-reported total was
68.989 s (pre-answer pipeline 44.326 s; answer generation and composition
24.663 s). For `nx-6`, the corresponding values were 60.250 s and 60.101 s
(35.007 s; 25.094 s). For `nx-7`, they were 66.361 s and 66.063 s (47.729 s;
18.334 s). The webhook supplied trace IDs but no n8n execution IDs.

The code path explains the scope distinction:

- `tools.university_market_analytics._skill_gaps` requests the registered
  `skill_mapping` dataset through `run_analytics_query`; the registry resolves
  it to the synthetic index by default. This is the path used by `nx-6` and
  `nx-7`.
- `tools.analytics.get_top_skill_gaps` directly searches `index="skill_mapping"`
  and does not resolve a classification. This is the path that invalidates
  `nx-5` as synthetic-only evidence.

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

- The demand, gap, recommendation, and freshness responses are live synthetic
  scenario evidence only, not labor-market measurements or claims about Iran.
- `nx-3` and `nx-5` are excluded because synthetic-only scope was not
  established. The `nx-5` implementation is demonstrably unqualified; no
  contents from either excluded response are recorded here.
- Because unscoped routes were invoked, this run cannot certify that no
  non-synthetic index was read. The live workflow should be changed or
  constrained before repeating the full suite of live questions.
- n8n execution IDs remain unavailable; only workflow trace IDs and elapsed
  times are recorded. No ID is inferred.
- Final local validation after the report update: 754 tests passed;
  `compileall` passed; `git diff --check` passed.
- GitHub Actions has not yet been triggered for the final changes.
