# NexusOps Analytics Runtime Acceptance

This runbook validates the full local path:

**n8n → Ollama (qwen3:4b) → MCP Streamable HTTP → Analytics Engine → Elasticsearch**

The automated Python suite validates planning, request validation, the analytics pipeline, and Elasticsearch adapter translation. The checks below are additionally required because GitHub-side changes cannot execute against local services.

## 1. Local code gate

Run on **feat/agentic-workflow-hardening**:

~~~powershell
git pull --ff-only origin feat/agentic-workflow-hardening
python -m py_compile llm_query_planner.py
python -m py_compile llm_mcp_client.py
python -m py_compile query_planner.py
python -m py_compile server.py
python -m py_compile config.py
python -m py_compile runtime_logging.py
python -m py_compile scripts/runtime_preflight.py
python -m pytest -q tests
~~~

The last user-reported baseline before the Phase 4 changes was **233 passed**. Phase 4 adds additional tests, so do not use that historical count as the expected total. Record the exact result from the current local run.

## 2. Verify live services before opening n8n

Run the consolidated preflight first:

~~~powershell
python scripts/runtime_preflight.py
~~~

All four checks must report ok=true before continuing.

- Elasticsearch responds at http://127.0.0.1:9200 and the required indexes are available.
- Ollama is running and ollama list shows qwen3:4b.
- NexusOps MCP server is running at http://127.0.0.1:8000/mcp using Streamable HTTP.
- n8n is running at http://localhost:5678; the active workflow's MCP client points to the local MCP endpoint.

## 3. End-to-end acceptance scenarios

**Previously completed gates (2026-11-09):** local code gate passed with `102 passed in 1.52s`; the dataset-aware preflight returned `ok: true`, and all five registered Elasticsearch indexes existed. A subsequent MCP tool-routing contract change and its regression test have since been committed; rerun syntax checks and pytest before treating the current branch head as green. These results establish code-suite and service-readiness status only. The n8n execution scenarios below remain pending until they are run through the actual workflow.

Run each prompt through the actual n8n workflow, not only through a direct Python function call.

| ID | Prompt | Expected route | Acceptance condition |
|---|---|---|---|
| A | تعداد فارغ‌التحصیلان در سال ۱۴۰۲ چقدر است؟ | analytics_query / COUNT | Returned count equals the live Elasticsearch filtered count. |
| B | میانگین ارتباط شغلی و مدت اشتغال را به تفکیک رشته فارغ‌التحصیلان مقایسه کن. | analytics_query / AGGREGATE | Each major has both averages; values agree with an equivalent Elasticsearch aggregation. |
| C | فهرست مهارت‌هایی که market_demand >= 4.8 و market_gap >= 2.5 دارند. | analytics_query / SELECT | Both thresholds appear in one AND filter; every returned row satisfies both conditions. |
| D1 | اطلاعات فارغ‌التحصیل G0001 را نشان بده. | search_elasticsearch | Exact ID lookup is retained; no generic analytics planner replaces it. |
| D2 | اطلاعات درس C002 را نشان بده. | search_elasticsearch | Exact course ID lookup is retained. |
| D3 | ۵ مهارت با بیشترین شکاف بازار را نشان بده. | get_top_skill_gaps | Specialized skill-gap tool is selected and returns five rows if five exist. |
| D4 | ۵ مهارت دارای بیشترین تقاضای بازار را نشان بده. | get_top_market_skills | Specialized market-skill tool is selected and returns five rows if five exist. |
| E | Compare average market demand and market gap by skill, rank by highest market gap. | analytics_query / AGGREGATE | Both metrics are returned per skill and ordering is by average_market_gap, descending. |

## 4. Independent Elasticsearch numerical checks

Use Kibana Dev Tools to independently verify the values returned by the workflow.

### A. Exact graduate count

~~~http
GET university_graduates/_count
{
  "query": {
    "term": {
      "graduation_year": 1402
    }
  }
}
~~~

The count value must equal scenario A.

### B. Grouped graduate averages

~~~http
GET university_graduates/_search
{
  "size": 0,
  "aggs": {
    "by_major": {
      "terms": {
        "field": "major",
        "size": 100
      },
      "aggs": {
        "average_career_relevance": {
          "avg": {
            "field": "career_relevance"
          }
        },
        "average_employment_months": {
          "avg": {
            "field": "employment_months"
          }
        }
      }
    }
  }
}
~~~

Compare bucket keys and both metric values with scenario B. Allow only normal floating-point display rounding; do not accept missing buckets or substituted metrics.

### C. Compound skill filters

~~~http
GET skill_mapping/_search
{
  "query": {
    "bool": {
      "filter": [
        {
          "range": {
            "market_demand": {
              "gte": 4.8
            }
          }
        },
        {
          "range": {
            "market_gap": {
              "gte": 2.5
            }
          }
        }
      ]
    }
  }
}
~~~

The set of returned skill records must match scenario C. Both constraints must be present in the same Boolean AND filter.

### E. Multi-metric skill comparison

~~~http
GET skill_mapping/_search
{
  "size": 0,
  "aggs": {
    "by_skill": {
      "terms": {
        "field": "skill",
        "size": 100,
        "order": {
          "average_market_gap": "desc"
        }
      },
      "aggs": {
        "average_market_demand": {
          "avg": {
            "field": "market_demand"
          }
        },
        "average_market_gap": {
          "avg": {
            "field": "market_gap"
          }
        }
      }
    }
  }
}
~~~

Compare each skill bucket, both metric values, and the descending gap order with scenario E.

## 5. Concurrency and isolation

Submit two materially different questions through separate n8n executions at nearly the same time:

1. Scenario A (graduate COUNT).
2. Scenario E (skill AGGREGATE).

Both executions must complete with their own dataset, operation, filters, and result. Neither response may contain the other's rows, count, aggregation buckets, or metadata. Repeat with scenarios C and D3 to exercise the specialized-tool path alongside generic analytics.

## Acceptance record

Record the local pytest summary, the selected MCP tool for each scenario, the numerical comparison outcome for A/B/C/E, and the concurrency outcome. A green unit suite is necessary but does not replace these live acceptance checks.


## 6. Dataset-aware preflight interpretation

The Elasticsearch preflight now checks every index declared by the five registered
dataset profiles, not merely the cluster's `info` endpoint. Review the
`required_indices` object in its JSON output and confirm every entry has
`exists: true`; `missing_indices` must be empty.

The n8n preflight result proves only that the configured base URL is reachable.
It does not inspect workflow activation, credentials, MCP node configuration,
or execution history. These must be verified by running the actual workflow in
the scenarios above.


## 7. Acceptance record — 2026-11-09

### Completed gates

| Gate | Evidence | Status |
|---|---|---|
| Python syntax compilation | `runtime_preflight.py`, `server.py`, `llm_mcp_client.py` compiled successfully | PASS |
| Automated tests | `102 passed in 1.52s` | PASS |
| Elasticsearch connectivity | Cluster `my-elk-cluster`, version `9.5.5` | PASS |
| Registered index readiness | `labor_market`, `university_courses`, `university_graduates`, `course_graduate_records`, `skill_mapping` all exist | PASS |
| Ollama | `qwen3:4b` available | PASS |
| MCP | All five required tools listed | PASS |
| n8n HTTP reachability | Base URL returned HTTP 200 | PASS |

### Still pending — actual n8n workflow executions

Do not mark these scenarios passed based on preflight or pytest:

| Scenario | Actual tool selected | Result / reference comparison | Status |
|---|---|---|---|
| A — graduate count, year 1402 | Pending | Pending | NOT RUN |
| B — graduate averages by major | Pending | Pending | NOT RUN |
| C — combined market demand and gap filters | Pending | Pending | NOT RUN |
| D1 — graduate G0001 | Pending | Pending | NOT RUN |
| D2 — course C002 | Pending | Pending | NOT RUN |
| D3 — top five skill gaps | Pending | Pending | NOT RUN |
| D4 — top five market-demand skills | Pending | Pending | NOT RUN |
| E — demand and gap averages by skill | Pending | Pending | NOT RUN |
| Concurrency and conversation isolation | Pending | Pending | NOT RUN |

### TLS warning

The local Elasticsearch connection currently uses `verify_certs=false`. The resulting urllib3 / Elasticsearch security warnings are expected under that development configuration and do not mean the connection failed. Production or network-exposed deployments must validate the certificate chain; do not suppress the warning as a substitute for fixing TLS configuration.


## 8. MCP tool-routing contract

The MCP tool descriptions now define explicit precedence:

- `analytics_query` owns custom filters, nested AND/OR conditions, grouped analysis, multiple metrics, and user-defined sorting.
- `get_top_market_skills` is reserved for its predefined top-N market-demand ranking.
- `get_top_skill_gaps` is reserved for its predefined top-N skill-gap ranking.
- `get_market_skill_details` handles explicitly named skills and their demand/frequency details.
- `search_elasticsearch` handles document retrieval, not analytics.

This prevents a field-name mention such as `market_gap` or `market_demand` from overriding the shape of the requested operation. The regression test `tests/test_mcp_tool_routing_contract.py` protects the precedence language from reverting to broad, overlapping mandatory instructions.


## 9. Unified reliability release gate

Run from the repository root:

~~~powershell
python scripts/release_gate.py
~~~

This parses the Python source tree and runs the complete pytest suite. To include live service readiness:

~~~powershell
python scripts/release_gate.py --with-runtime-preflight
~~~

To include three simultaneous requests against the active production Chat Trigger in separate sessions, including both Persian and English requests (and automatically run preflight first):

~~~powershell
python scripts/release_gate.py --with-live-concurrency
~~~

The live concurrency harness reads the production Chat Trigger webhook ID from the canonical workflow JSON and submits independent English graduate-count, Persian C002 lookup, and Persian skill-gap requests with distinct session IDs. It validates each response's expected language and intent-specific evidence, reports per-request duration, and requires at least five visible ranked skill-gap entries. This is a cross-session isolation smoke test; Python-client same-conversation ordering is covered by automated concurrency tests; this harness does not claim n8n same-session ordering or full numerical parity with Kibana.

The release report uses NOT_RUN for any live gate that was not requested. A static-only PASS must not be described as a complete live release acceptance.

## 10. Numerical integrity rules

The analytics formatter rejects:
- boolean, floating-point, or negative COUNT values;
- SELECT metadata where returned_records differs from the actual records list;
- SELECT total_records smaller than returned_records;
- non-finite or non-numeric aggregate metric values.

Use the independent Kibana Dev Tools queries in sections 4A–4E to compare live values. Do not treat successful HTTP status, a passing text assertion, or a passing unit suite as proof that all live aggregate values match Elasticsearch.


## Elasticsearch logical backup and isolated restore

Use the repository's `scripts\elasticsearch_logical_recovery.py` utility when no
usable Elasticsearch snapshot repository is configured. The utility reads the
existing Elasticsearch settings through `config.py`; it does not print, store,
or commit credentials. The backup archive contains raw document sources and
must remain outside the checkout. Commit only the sanitized JSON evidence files.

The acquisition scope is derived from the dataset registry, the active
registered aliases, the derived alias catalog, and the documented standalone
project indices. It preserves concrete `_id` and routing, mappings, explicit
index settings, provenance coverage, and full alias definitions. Scroll
snapshots are accepted only if before/after index UUIDs, live document counts,
write counters, alias catalog, and cluster health remain stable. Inactive
versioned backing indices are reported as exclusions and are never changed.

Run from the repository root in PowerShell:

~~~powershell
$stamp = [DateTime]::UtcNow.ToString('yyyyMMddTHHmmssZ')
$artifact = "C:\Users\DearUser\NexusOps-backups\nexusops-elasticsearch-logical-backup-$stamp.zip"
$backupEvidence = "docs\verification\elasticsearch-recovery-backup-$stamp.json"
$restoreReport = "docs\verification\elasticsearch-recovery-restore-$stamp.json"
$verification = "docs\verification\elasticsearch-recovery-verification-$stamp.json"
$prefix = "nexusops_restore_$($stamp.Replace('T','_').Replace('Z','').ToLower())"

python scripts\elasticsearch_logical_recovery.py backup --output $artifact --evidence $backupEvidence
python scripts\elasticsearch_logical_recovery.py restore --artifact $artifact --prefix $prefix --report $restoreReport
python scripts\elasticsearch_logical_recovery.py verify --artifact $artifact --restore-report $restoreReport --evidence $verification
~~~

Proceed to cleanup only when the verification command reports `overall: PASS`.
Cleanup uses the exact names and index UUIDs in the restore report, removes
only that disposable namespace, and updates the verification evidence:

~~~powershell
python scripts\elasticsearch_logical_recovery.py cleanup --restore-report $restoreReport --verification-evidence $verification
~~~

The verification compares counts, deterministic ID/routing/content digests,
mappings, explicit settings, provenance coverage, all namespaced alias targets
and options, alias query counts, and the filtered synthetic graduate count.
It also checks Elasticsearch health and that official aliases did not change.
Do not delete the external backup after the drill; retain it according to the
project's backup-retention policy.


## Stage 5 audit acceptance — 2026-12-02

**Verdict: OPEN.** This record applies only to Stage 5 of the six-stage audit.
Machine-readable evidence is in
[`stage5-acceptance-20261202.json`](./stage5-acceptance-20261202.json).

### Environment and evidence boundary

The verified checkout is `nexusops-development` at base commit
`57348f469b23cb06e1f6224ca8e64e904c2db404`. The Windows host reports Python
3.15.1, Node.js 24.22.1, and the installed n8n package 2.45.6. Local listeners
were present for n8n (5678), MCP (8001), Elasticsearch (9200), and Ollama
(11434). Ollama exposed `qwen3:4b` and `bge-m3:latest`.

The latest existing A01–A22 report remains historical evidence:
`reports/agent-e2e-live-20261202-090827.json` records 12 PASS / 10 FAIL and
HTTP 200 for all requests, but contains no session, workflow, execution, or
trace IDs. Its answers therefore cannot be correlated to executions or used
to validate the repaired workflow. The report and the pre-existing untracked
`reports/` directory were preserved and are not part of this commit.

The last previously verified production workflow identity was
`AXPFfETDMRCczlY5`, revision `8e3f4a76-f275-461e-b9a8-414421a81b7f`; it was
not revalidated during this run. The repository workflow export uses the
different inactive ID `tful5Cg4acuqsUTJ`. An unauthenticated read-only request
to `http://localhost:5678/api/v1/workflows?limit=1` returned HTTP 401. The
ignored `.env` has no n8n API key or workflow ID configured. No credentials
were guessed, and no workflow write or publication was attempted.

The authenticated local runtime preflight found Elasticsearch 9.5.5,
`qwen3:4b`, and all required MCP tools. Its overall result was false because
four other registered indices were absent:
`us_unemployment_monthly`, `us_college_institutions`,
`course_skill_evidence`, and `curriculum_catalog`. The six other registered
indices were present. This preflight result is retained as a separate finding;
no dataset or index was modified.

### Acceptance gates

| Gate | Status | Evidence from this run | Remaining action |
|---|---|---|---|
| Local service reachability | PASS | n8n health HTTP 200; Elasticsearch 9.5.5; Ollama model available; MCP listener active | None for reachability |
| Current n8n workflow discovery and revision | BLOCKED | Workflow-list API returned 401; no n8n API credential configured. Prior identity is historical only. | Provide an authorized local n8n API credential; list, fetch, and back up the active workflow before any write. |
| Current Production Chat Trigger execution | BLOCKED | Historical 22 requests were HTTP 200 but lack all correlation IDs. No post-repair production request was sent. | Publish only after workflow backup, then run A01–A22 and capture session/execution/trace metadata. |
| MCP initialize and session negotiation | PASS | Streamable HTTP initialize returned 200; negotiated protocol `2024-11-05`; initialized notification returned 202. Session IDs were not retained. | None for host-side handshake. |
| MCP tools/list and read-only synthetic call | PASS | 14 tools listed; `get_top_skill_gaps` was called with `data_classification=synthetic`, HTTP 200, no JSON-RPC or tool error. | Repeat through the published n8n workflow for end-to-end acceptance. |
| Insufficient evidence, invalid plans, unavailable dependencies, partial results, timeouts, and isolation | PASS — automated tests only | Covered by `tests/test_gap_priority.py`, `tests/test_advanced_analytics_planning.py`, `tests/test_ollama_semantic_assist.py`, `tests/test_university_market_analytics.py`, `tests/test_reliability_acceptance.py`, and `tests/test_workflow_response_contract.py`. Full suite passed locally. | Run the applicable cases through the published workflow; the unit/isolated checks are not live evidence. |
| Full A01–A22 against one code/workflow revision | BLOCKED | Not repeated against the old published revision; repository workflow changes remain unpublished because n8n API access is unavailable. | Restore n8n API access, back up/publish the verified intended workflow, then run the full suite. |
| Local repository tests and static checks | PASS | `python -m pytest -q`: 800 passed; `python -m compileall -q .` and `git diff --check` passed. | CI must be checked for the pushed commit. |
| CI and release acceptance | BLOCKED | No commit or push was made before this record; no CI result exists for these changes. | Commit/push the relevant changes, inspect CI for the exact commit, then complete blocked live gates. |

The four missing registered indices are not silently treated as a clean
preflight. They remain a separate readiness finding and must be reconciled
with the intended runtime scope. Neither the old 12/22 run nor the new
host-side MCP call closes the live chat acceptance gate.


## 11. Phase 4 execution record — 2026-11-12

The repository already contains three distinct acceptance layers and they must remain separate:

1. **Python contract/reliability tests:** deterministic tests for planning, validation, MCP protocol, runtime failure handling, and conversation isolation.
2. **MCP Runtime Test Suite:** six live protocol/tool/analytics checks without Ollama.
3. **Agentic E2E Acceptance Suite:** five sequential requests through the active production Chat Trigger and local Ollama.

The live concurrency harness submits three independent Chat Trigger executions concurrently. Its assertions cover:
- exact graduate count token (30), not a substring such as 130;
- Persian course identifier and expected course name;
- a five-entry skill-gap ranking;
- expected response language for each case;
- HTTP failures and explicit incomplete/integrity states fail closed.

The concurrency harness is a smoke test for cross-session separation. It does not prove same-session ordering in n8n, nor does it replace the numerical Kibana comparisons in sections 4A–4E.

### Current verification boundary

| Evidence | Status |
|---|---|
| Phase 3 local suite | PASS — 233 passed, as reported by the user before Phase 4 changes |
| Persian/English course-gap live examples | PASS — user-provided n8n outputs on 2026-11-12 |
| Phase 4 regression tests | PASS — GitHub Actions: 238 passed in 8.06s on commit `72c97f157dc9e3516275e20083b5d3e9e907a017`; local Windows rerun pending |
| MCP Runtime Test Suite (T01–T06) | Pending fresh live execution |
| Agentic E2E Suite (A01–A05) | Pending fresh live execution |
| Independent Kibana numerical comparisons (A/B/C/E) | Pending fresh comparison |
| Concurrent Chat Trigger acceptance (C01–C03) | Pending fresh live execution |

A Phase 4 release is not complete until the pending local and live evidence has been collected. A passing pytest run alone is not a live release acceptance.


## 9. Consolidated regression gate — 2026-11-12

The current workflow regression suite now executes the actual JavaScript source from the n8n Code nodes under Node.js with controlled n8n input bindings. It covers:

- deterministic exact lookup for course identifiers when the model proposes an unsupported plan;
- MCP `get_top_skill_gaps` result-envelope unwrapping and ranked-row normalization;
- the combined graduate count plus five-skill-gap request, including ranking-mode table rendering;
- preservation of course ID/name evidence;
- numeric-only scalar output and display-only decimal rounding;
- request-language detection and English result rendering.

These automated checks validate the Code node logic; they do not claim that the user's live n8n, Ollama, MCP, or Elasticsearch processes have passed runtime acceptance.

After pulling the consolidated change, run the local Python suite once. Then import the matching workflow JSON and perform one consolidated live acceptance pass for the affected n8n paths. Do not start a new code-edit cycle from an isolated prompt result: capture the selected tools, all plan outputs, and the complete execution result for the entire acceptance pass before diagnosing any remaining issue.


## 10. Phase 5 regression acceptance

The consolidated local suite includes executable Node.js tests for dominant-script language detection, exact JSON-RPC response correlation, rejection of incomplete or duplicated multi-plan batches, canonical course lookup filtering/deduplication, and analysis-only Answer Writer behavior.

After pulling the phase 5 commit, run `python -m pytest -q tests`, then re-import the workflow JSON into n8n. In one live acceptance pass:
1. Ask for course C002 by ID; the answer must use the canonical `university_courses` record and must not list repeated `course_graduate_records` rows.
2. Submit two separate chat sessions concurrently; each answer must contain only its own question and plan metadata.
3. Submit a multi-plan request and confirm indexes 0..N-1 appear exactly once.
4. Submit a Persian request containing several English technical names and an English request containing dataset identifiers; each answer must follow the dominant request language.

Record local pytest and live n8n concurrency outcomes separately. Node.js mock execution tests are not a substitute for live concurrency acceptance.
