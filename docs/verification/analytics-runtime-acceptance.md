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

The live concurrency harness submits independent English graduate-count, Persian C002 ambiguity, and Persian skill-gap requests with distinct session IDs to the verified local Production Chat route. It validates the versioned independent count, requires every canonical full-ID candidate for the ambiguous short ID, checks each response's expected language, and requires at least five visible ranked skill-gap entries. This is a cross-session isolation smoke test; Python-client same-conversation ordering is covered by automated concurrency tests; this harness does not claim n8n same-session ordering or full numerical parity with Kibana.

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


## Stage 5 audit acceptance — 2026-12-02 (resumed from `ba4a498`)

**Verdict: OPEN.** This decision is limited to Stage 5 of the six-stage audit.
The detailed sanitized case evidence is in
[`stage5-live-evidence-20261202.json`](./stage5-live-evidence-20261202.json);
the current gate summary is in
[`stage5-acceptance-20261202.json`](./stage5-acceptance-20261202.json).

### Runtime and revision

The authorized checkout is `nexusops-development`, based on
`ba4a498011d6e14b17a51280ca7cd1d55bf50aaf`. The production Chat URL is
`http://localhost:5678/webhook/bb04e460-7b14-4e42-aab0-a907c8d614c6/chat`.
Fresh requests were matched by their unique session IDs to stored executions
in the local n8n SQLite database, establishing active workflow
`AXPFfETDMRCczlY5` and published revision
`eeaf6e28-cf75-43e9-bd86-c6d6239b6a48`. The read-only workflow API returned
HTTP 401; no `N8N_API_KEY` was available, so no workflow write or publication
was attempted.

A live workflow backup is retained outside the checkout at
`C:\Users\DearUser\NexusOps-backups\stage5-live-workflow-AXPFfETDMRCczlY5-20261202.json`
(SHA-256 `cc0164016a48643f391299a26dc2d80eaef36fadc1a7c4b148b1e99e05440c2a`).
The repository export still identifies inactive workflow
`tful5Cg4acuqsUTJ`. The canonical export contains the A15 formatter repair,
but that revision is not the one serving production.

### Fresh live evidence and findings

All 22 A01–A22 requests returned HTTP 200 and were correlated to executions
1018–1039 and trace IDs `nx-1018`–`nx-1039`, all on the same published
revision. Reevaluation against the independent, versioned synthetic reference
passed 21/22; A15 failed because the active formatter did not disclose the
ambiguous C013 identifier and its canonical candidates. The original
12 PASS / 10 FAIL report remains historical. Session IDs and full answers
are excluded from the committed evidence.

- **A10 — PASS:** `university_graduates_synthetic`, physical index
  `university_graduates_synthetic__v_188ca87a745f4ad7`, classification
  `data_classification=synthetic`. The filter was
  `career_relevance >= 4.5 AND (job_field = AI OR job_field = Data)`;
  independent count: **0**.
- **A16 — PASS:** the Persian Computer Engineering group has 1,000 records
  and employment metrics; the distinct “Synthetic Computer Engineering” row
  has 256 and null employment metrics. The narrative was consistent with the
  1,000-record Persian row.
- **A22 — PASS:** execution `1039`, trace `nx-1039`, revision
  `eeaf6e28-cf75-43e9-bd86-c6d6239b6a48`; graduate count 1,256.
  Stored timings: pre-answer 45,291 ms, answer generation/compose 10,483 ms,
  total 55,774 ms, analytics query 207 ms.
- **Concurrency — FAIL (1/3):** C03 passed with five unique ranked skills and
  synthetic classification. C01 failed on invalid planner JSON; C02 failed
  because the plan omitted required classification. Both failed closed before
  MCP or Elasticsearch.

The current Elasticsearch cluster is green (9.5.5); observed project sources
include the synthetic graduate, course, relationship, skill, job-posting and
classified `labor_market` sources. No data or alias was modified. Four
registered indices remain absent: `us_unemployment_monthly`,
`us_college_institutions`, `course_skill_evidence`, and `curriculum_catalog`.
None was selected by A01–A22; the temporal case reported the available-data
limitation. Their absence still keeps the complete registered-index preflight
non-green.

### Acceptance gates

| Gate | Status | Evidence / remaining action |
|---|---|---|
| Production workflow identity and execution correlation | PASS | Exact session-to-execution matching identified workflow `AXPFfETDMRCczlY5`, revision `eeaf6e28-cf75-43e9-bd86-c6d6239b6a48`; workflow API remains HTTP 401. |
| Backup and recovery point | PASS | External backup path and SHA-256 are recorded above. |
| MCP handshake and synthetic read-only tool call | PASS — host-side | Existing evidence: Streamable HTTP initialize, protocol `2024-11-05`, 14 tools, synthetic `get_top_skill_gaps` call without tool error. Not an n8n end-to-end proof. |
| A01–A22 on the published revision | FAIL | 21/22 pass; A15 fails. Publish the canonical formatter repair and rerun the full suite on that revision. |
| A10 filter and independent count | PASS | Nested AI/Data filter and threshold preserved; count 0. |
| A16 table/narrative consistency | PASS | 1,000-record Persian row is distinct from 256-record synthetic-labelled row. |
| A22 execution/trace/timings | PASS | Execution 1039, trace `nx-1039`, and stage/tool timings recorded. |
| Concurrent Chat Trigger acceptance | FAIL | 1/3; resolve planner invalid JSON and missing classification, then rerun. |
| Failure behavior automation | PASS — tests only | Dependency, timeout, partial-result, invalid-plan and isolation behavior is covered locally; not fresh production evidence. |
| Full local test suite | PASS | `python -m pytest -q tests`: 807 passed. `compileall` and post-report `git diff --check` passed. |
| Implementation commit, push, and CI | PASS | Commit `7b384faca39b932644ba9ac4e150aee44bbd3312` was pushed; `python-tests` passed: [GitHub Actions run](https://github.com/AriaAlimahmoodi/NexusOps/actions/runs/46880655349). |

To close Stage 5, provide an authorized `N8N_API_KEY` locally (do not share it
in chat), fetch and reconcile the active workflow against the retained backup,
publish the canonical repair, rerun A15 and A01–A22, repair the two
concurrency planner failures, and verify CI. Do not create empty Elasticsearch
indices to make preflight appear green.

### Resume attempt after the owner confirmed API authorization

The current tool process could not see `N8N_API_KEY` in its process, user, or
machine environment, nor in the expected local env files. No API request,
fresh backup, live request, or publication was attempted in this resume. The
previous external backup remains, but is not treated as a fresh pre-update
backup. The canonical workflow now routes the exact English C01 count
deterministically even if the LLM output is malformed, and routes the Persian
C02 short-ID candidate request to synthetic-classified search. The prompt
also marks classification mandatory for tools that accept it. A regression
now checks Persian C013 ambiguity formatting. These local contracts pass;
they do not verify the currently published workflow. Full local pytest now
reports 810 passing tests. The Stage 5 verdict remains OPEN until API access
is present in the tool process, the current workflow is backed up and
published, and the requested live reruns finish.

The local planner/formatter changes and their evidence were pushed in commit
`49a6844e613cf5ee2440186cd5529fa2ef07b297`; its `python-tests` CI check passed:
[GitHub Actions](https://github.com/AriaAlimahmoodi/NexusOps/actions/runs/46884116742/job/143470614946).


## 11. Phase 4 execution record — 2026-11-12

The repository already contains three distinct acceptance layers and they must remain separate:

1. **Python contract/reliability tests:** deterministic tests for planning, validation, MCP protocol, runtime failure handling, and conversation isolation.
2. **MCP Runtime Test Suite:** six live protocol/tool/analytics checks without Ollama.
3. **Agentic E2E Acceptance Suite:** five sequential requests through the active production Chat Trigger and local Ollama.

The live concurrency harness submits three independent Chat Trigger executions concurrently. Its assertions cover:
- exact graduate count from the versioned synthetic reference, not a stale fixed fixture;
- Persian ambiguity disclosure with all canonical full IDs for short course identifier C002;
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
