# NexusOps V1 Data Intake and Dynamic Dataset Engine — DI.2

**Status: PARTIAL — DI.2-C implementation is in the shared branch; exact committed-tree CI and remote publication remain blocked.** This addendum records the DI.2-C corrections and supersedes prior statements below where they conflict. DI.2 remains separate from DI.3.

**Implementation baseline:** `94798d4eef78a5981cbf9e36d43d7fba158dc21c` (`Record compact Phase 4 tool interface assessment`). The local `nexusops-v1` branch and GitHub branch pointed to this same revision at the start of DI.2; DI.2 changes were uncommitted on top of it. DI.1 reference: `ebf8d8d7967e925347d9fbfed6fbcebd85fab4c8`.

## 1. Scope and boundary

DI.2 covers source acquisition and raw record parsing. It does not infer a semantic contract, register a dataset, authorize a publication, or issue Elasticsearch writes. Unknown field sets remain raw records and do not enter the fixed Dataset Registry by virtue of acquisition.

The shared contract is the existing `SourceSpec`, extended with source identity/kind, declared format, trust policy, allowed host set, byte budget, and a mutable `SourceReceipt`. Registry dispatch wraps the existing adapter iterators to record status, timestamps, fingerprints, format, counts, and bounded diagnostics. The record iterator remains lazy. Acquisition alone carries no write authority.

## 2. Execution paths

| Path | DI.2 behavior | Remaining limitation |
|---|---|---|
| Adapter registry and generic file adapters | Registry computes a bounded file fingerprint, checks the byte budget and declared/detected format, and streams CSV, JSON, XLSX, or PDF page records through common shape limits. | File hash and parse are separate reads; local files can change between them. |
| Direct API adapter | Existing streaming/page logic now uses the shared destination policy and pinned transport; response bytes, digest, page count, and completeness populate the receipt. | Legacy callers outside the registry may still buffer records for review. |
| Configured API adapter | Existing request, pagination, retry, checkpoint, raw-page, and resume mechanisms are retained. The runner uses pinned transport; persisted raw pages are hash-checked and consumed by the adapter. | `raw_reader` parses one preserved page as a whole JSON document. A single very large configured page can therefore use substantial memory within the 500 MiB source cap. |
| Persian UI Data Gateway file intake | Existing route continues to spool parsed records and use registry adapters. The upload is byte-limited and temporary upload directory is removed on exit. | Route still performs format sniffing and known-dataset suggestion after acquisition; it is not a general registration path. |
| Persian UI Data Gateway API intake | Registered host list is passed as the untrusted-source allowlist; records go through the direct API adapter. The returned source URL is sanitized before it enters the draft. | Principal-bound authorization for intake remains a Phase 4 composition requirement. |
| Legacy Persian upload and API routes | Kept for response and client compatibility. API calls use the shared pinned transport; query secrets are not included in `SourceSpec` receipts. | Legacy file parsing still materializes payload/records separately and does not route through the common registry. It must migrate with UI ownership coordination. |
| Specialized staging | Posting and PDF-template staging keep their domain-specific validation after raw acquisition. | Not replaced by the generic parser. |

## 3. Destination policy

`tools/source_engine/safe_http.py` provides one transport boundary for direct, configured, and legacy API acquisition. It disables ambient proxies, resolves destinations, and connects to the selected numeric address while preserving the original hostname for HTTP Host and TLS SNI. TLS certificate validation stays enabled. Redirects are capped at five hops, must remain on the same origin, and each redirected connection is resolved and checked again. Pagination next URLs are also required to remain on the configured origin.

Untrusted destinations require HTTPS on port 443, no userinfo or fragment, an exact configured hostname allowlist, and globally routable DNS answers. IP literals, loopback, private, link-local, reserved, mapped-private IPv6, and mixed public/non-public answer sets are rejected. The UI obtains the allowlist from its operator-maintained `ApiHostRegistry`; request data cannot select `operator_configured` trust. Operator-configured sources may target internal addresses and nonstandard ports, but their DNS answer is pinned. API receipts omit URL query strings and credentials.

## 4. Resource controls and guarantees

| Control | Limit | Evidence / tradeoff |
|---|---:|---|
| Source bytes | 500 MiB (`MAX_SOURCE_BYTES`) | Existing shared contract retained; direct API reads one byte beyond the limit to detect overflow. |
| Individual parsed record | 16 MiB | Registry checks serialized UTF-8 size and nested structure before yielding. JSON/JSONL and API cursors enforce record bounds during parsing. |
| JSON nesting | 128 levels | JSON parsers reject excessive nesting before decoder recursion. |
| CSV field | 16 MiB | Uses stdlib `csv.field_size_limit`; the limit is process-wide. |
| CSV columns | 16,384 | Format interoperability ceiling. |
| XLSX expanded archive | 1 GiB | Sum of expanded ZIP member sizes is checked before openpyxl reads the workbook. |
| XLSX archive shape | 10,000 members; 1,000:1 per-member compression ratio | Rejects archive expansion patterns before workbook parsing. |
| XLSX worksheet | 1,048,576 rows; 16,384 columns | Streaming worksheet iteration rejects excess dimensions. |
| PDF | 10,000 pages; 16 MiB extracted text per page | Page text callback stops extraction after the bound; OCR and general table extraction are unsupported. |
| Concurrent registry acquisitions | 2 | Shared bounded semaphore covers the lifetime of each dispatched iterator. |
| Temporary storage | Existing upload temp directory and `RecordSpool` | Upload temp directory is scoped for cleanup; spool usage follows existing UI draft lifecycle. Aggregate spool disk quotas are not established here. |

These bounds limit input and individual record growth, but do not constitute a hard wall-clock or process-memory quota. XLSX XML parsing and one configured API raw page remain areas where a parser can use substantial resources below the archive/source ceiling. A file may also be modified between fingerprinting and parsing; immutable snapshotting is not implemented.

## 5. Source receipt

`SourceReceipt` captures source ID/kind, sanitized location, trust policy, byte limit, source name, declared/detected format, start/completion time, bytes, SHA-256, record count, page count, checkpoint status, status, completeness, and up to 20 diagnostics of 240 characters each. Registry exceptions set `failed`/incomplete; consumer cancellation sets `cancelled`; partial API acquisition remains incomplete. The legacy UI gateway draft keeps its existing response fields while receiving a sanitized source URL.

Configured API receipts use page counts, total response bytes, content digest, page digests, and runner status. They retain the existing raw manifest/checkpoint format. Complete configured acquisition is required by default before records are exposed to the canonical pipeline.

## 6. Corrections and regression evidence

| Finding | Root cause | Shared correction | Verification |
|---|---|---|---|
| User API destinations lacked one DNS-to-connection boundary | Preflight hostname checks did not pin the eventual socket destination consistently | One policy validates URL and all DNS answers, pins actual HTTP(S) connections, disables proxies, revalidates same-origin redirects, and preserves TLS checks | Controlled DNS, private/mixed answers, mapped IPv6, same/cross-origin redirects, loopback HTTP fixtures, and direct adapter policy tests |
| Receipts could retain sensitive URL material or overstate completion | Source metadata and completion lived in entry-point-specific structures | Sanitized `SourceSpec` location and registry-managed receipt state; gateway source URL is redacted before draft persistence | URL credential/query receipt test; gateway response query-secret test; partial/failure receipt assertions |
| Parser ceilings stopped at raw upload bytes | Per-record, nesting, and archive expansion growth were not uniformly bounded | JSON/API record and depth checks, CSV field/column bounds, XLSX archive/member/worksheet limits, PDF page/text bounds, and a two-acquisition semaphore | Boundary tests and 20,000-record JSONL `tracemalloc` test |
| API engine compatibility and evidence needed preservation | Runner tests and consumers expect `_request` to return the decoded document | Runner preserves the decoded-document API and captures exact response bytes/hash via an optional evidence object; test doubles that return decoded documents remain supported | Existing source engine request, pagination, checkpoint, and resume tests |

No live external API was called by the new tests. The adapter memory test observed a peak below 4 MiB while iterating 20,000 JSONL objects. It demonstrates that JSONL record iteration does not retain the entire set; it is not a process-wide memory bound for all formats.

## 7. Verification

Exact focused command:

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$tmp=Join-Path $env:TEMP 'nexusops-di2-focused-verified'
python -m pytest -q -p no:cacheprovider --basetemp $tmp tests/test_source_acquisition_contract.py tests/test_api_adapter.py tests/test_adapter_registry.py tests/test_json_adapter.py tests/test_csv_adapter.py tests/test_configured_api_adapter.py tests/test_universal_api_engine.py tests/test_persian_data_gateway.py
```

Final focused run: 161 collected, 161 passed, 0 failed, 0 skipped. The new JSONL resource measurement observed a `tracemalloc` peak below 4 MiB for 20,000 records. The same 18-file regression command recorded by DI.1 collected 200 tests on the current shared checkout: 200 passed, 0 failed, 0 skipped. Its first run caught custom fixture adapters being mistaken for file sources; the common wrapper was corrected to apply file sniffing only to built-in file formats, and the complete 18-file set then passed. This is compatibility evidence on the shared dirty tree, not the clean committed-tree baseline. No full repository suite or live operational tests have been run. No Elasticsearch calls are part of the DI.2 acquisition path or new security fixtures.

DI.1's selected 18-file command is recorded in the DI.1 audit. GitHub Actions has no run for DI.1 commit `ebf8d8d7967e925347d9fbfed6fbcebd85fab4c8`. The existing workflow has `workflow_dispatch`, but its configured connection exposes no dispatch operation; the `nexusops-v1` branch is not in its push branch list. A safe exact-commit execution mechanism was therefore unavailable without a new checkout/worktree or new workflow, both disallowed. DI.1 remains PARTIAL.

## 8. Preservation and acceptance

No Elasticsearch documents, indices, aliases, mappings, templates, credentials, permissions, containers, services, production workflows, or model configuration were changed by this package. The existing operational five-dataset scope, publication contracts, model policy, and specialized posting path remain in place. Acquisition adapters do not publish or call Elasticsearch.

DI.2 remains **PARTIAL**. Remaining material work is:

1. Coordinate legacy `/api/intake/file` and `/api/intake/source` migration with Persian UI/Phase 4 owners; legacy file intake still buffers the payload and parses outside the shared registry.
2. Coordinate principal-bound intake authorization before exposing arbitrary intake to untrusted UI callers.
3. Bound configured API page parsing and aggregate temporary spool storage more tightly; the current overall cap does not provide hard process-memory, disk, or CPU quotas.
4. Run the DI.1 18-file command and broader compatible ingestion regression set on a safe, exact committed-tree baseline when an approved mechanism is available.
5. Run the final focused suite after the last correction, inspect/stage only DI.2 paths, commit, and fast-forward publish if the remote remains at the reviewed parent.

Next package remains **DI.2 completion and review**. Do not start DI.3 until the owner accepts this package and its remaining coordination work is resolved.

## 9. DI.2-C completion addendum — 2026-12-13

The DI.2-C work started from local `nexusops-v1` commit `2079c4a63438e8575930b0e339c90cbf6b464637`; that commit already included Phase 4 changes after DI.2 commit `1c70d38465be607c8effdec96efb71ef92b0dd84`. No branch, worktree, container, or service was created. Active Phase 4/6/7 working-tree files were left outside the DI.2 staging selection.

### Completion matrix

| Package | Result | Remaining acceptance gap |
|---|---|---|
| A — legacy intake | `/api/intake/file` and `/api/intake/source` now dispatch through `SourceAdapterRegistry`; the legacy response shape and review/publish handlers remain. Specialized posting CSV intake also enters through the shared registry before posting-specific validation. File uploads stream to temporary files before registry parsing. | Legacy review drafts still materialize row lists and SQLite JSON payloads; the HTTP temporary file is bounded by the source ceiling but is not charged to the process spool ledger. Legacy API response parity has focused regression coverage but no independent consumer inventory. |
| B — budgets | `SourceSpec.max_bytes` reaches configured API acquisition; the runner applies the remaining cumulative budget across pagination, retries do not reset accepted bytes, and checkpoint totals are checked against the caller's bound. On resume, retained contiguous raw pages, their byte total, and their hashes must match the checkpoint. Direct API and file paths use the same source ceiling. | If `preserve_raw_pages` is explicitly disabled, there are no retained raw files to independently reconstruct the checkpoint's byte total. |
| C — configured API streaming | Runner responses spool to a bounded in-memory threshold then disk; record counting, pagination fields, and raw-page writing avoid a full decoded page object. The raw reader streams preserved pages and verifies page hashes, total bytes, content digest, and record counts. | `SpooledTemporaryFile` spill bytes and persistent raw-page directory bytes do not use the UI aggregate temporary-storage ledger. The 8 MiB spool threshold bounds that buffer's in-memory staging only; this is not a process-wide memory bound. |
| D — immutable evidence | File adapters parse a temporary snapshot whose bytes are hashed during the same copy; receipt state resets before each acquisition, and cancellation/failure/completion remain distinct. | The snapshot copy adds temporary I/O and does not provide a cross-process disk quota. |
| E — aggregate resources | UI file uploads are limited to two concurrent requests per process; the registry separately limits active acquisitions to two. `RecordSpool` and `PostingStage` account actual serialized bytes against a shared process-local 1,000 MiB staging ceiling. `TemporaryItems` accounts active UTF-8 payload bytes across draft and review namespaces against a shared 1,000 MiB SQLite state-file ceiling, with SQLite serialization across app processes. Spool bytes release on close/finalization; expired rows are pruned on reads and writes. | These ceilings exclude SQLite page overhead/free pages, upload snapshots, Python parser objects, and configured API raw-page directories. Legacy compatibility drafts still materialize rows for their historical response/review shape. Host-wide disk and hard memory/CPU/time guarantees are not established. |
| F — destination policy | Shared DNS-pinned transport remains in use; the untrusted-address predicate explicitly requires public unicast and rejects special-use classes including mapped IPv4, shared, documentation, multicast, and reserved addresses. | Verification uses controlled address fixtures; no operational hosts were contacted. |
| G — principal ownership | The existing `ConversationOwners` bearer-token store authenticates acquisition, review, and publish routes. Posting and gateway drafts/reviews carry the opaque owner; SQLite draft/review reads are owner-filtered. Missing or invalid credentials fail closed. | Operator-specific policy for broader administrative actions remains the separate existing API-host admin token boundary. Legacy client inventory and rollout of bearer credentials require deployment coordination. |
| H — committed-tree baseline | Local tests ran on the shared dirty checkout. The GitHub CLI is installed but its configured token is invalid; outbound GitHub access is blocked in this environment. | No exact committed-tree GitHub Actions run, remote push, or remote acceptance result is available. |

### Resource contract

The general source interval remains inclusive: `0 <= source_bytes <= 524288000`. Empty files are accepted by the byte policy and may fail later format/content validation. The parser/source maximum is not a minimum. Configured API acquisition applies `min(SourceSpec.max_bytes, MAX_SOURCE_BYTES)` to the cumulative response bytes for a run or resume; each HTTP response is limited by the remaining budget. Individual records remain bounded separately at 16 MiB. The UI accepts at most two concurrent file-upload requests per process; each request is individually bounded by the 500 MiB source maximum. The registry permits two acquisitions per process, each with a bounded source snapshot. The spool ceiling is `2 * MAX_SOURCE_BYTES` actual serialized `RecordSpool`/`PostingStage` bytes per process. The SQLite draft/review ceiling is another `2 * MAX_SOURCE_BYTES` active payload bytes per configured state file, shared across namespaces and app processes. These are separate accounting dimensions: raw source bytes, per-response bytes, cumulative API bytes, parsed-record bytes, spool bytes, and retained JSON payload bytes.

### Verification for this addendum

The focused ingestion and UI set was run after the streaming, ownership, snapshot, and resource-ledger changes:

```powershell
pytest -q -p no:cacheprovider --basetemp=.pytest-di2c-20261213 tests/test_configured_api_adapter.py tests/test_source_engine_compatibility.py tests/test_source_acquisition_contract.py tests/test_api_adapter.py tests/test_adapter_registry.py tests/test_persian_data_gateway.py tests/test_synthetic_postings_intake.py
```

Result: 160 passed, 0 failed, 0 skipped. The 20,000-record configured API page was 1,108,924 response bytes and measured a 2,595,997-byte `tracemalloc` peak while iterating and discarding records. This is one representative API JSON fixture, not a hard process-memory bound or evidence for XLSX/PDF. The recorded 18-file DI.1 selection passed 215 tests, 0 failed, 0 skipped, with no cleanup warnings. These selections overlap and are not additive. The earlier 161 focused and 200 DI.1 counts above remain historical shared-checkout evidence, not clean-commit CI evidence. The test command used a writable in-repository pytest base because the sandbox denied pytest's default system temp directory. No live API, Elasticsearch, credential, service, workflow, index, alias, or model-policy operation was performed.

The final full repository run on the shared checkout before the SQLite draft-byte ledger and upload-capacity test were added collected 1,513 tests: 1,483 passed, 25 failed, and 5 were skipped for an unavailable reviewed main outcomes fixture. The failures are in active Phase 4/7 workflow and patcher contracts plus one existing `test_ui_observability` mock-signature mismatch; none were in the 160-test DI.2 focus or the final 18-file DI.1 selection. The Phase 4/7 files were already dirty before DI.2-C and were not staged. This is not a full-suite pass and is not committed-tree evidence.

### Acceptance state

**DI.2-C implementation: substantially completed, acceptance PARTIAL.** The new authorization, legacy-route consolidation, immutable file evidence, configured API streaming, bounded active UI draft/spool accounting, and concurrent upload limit have focused regression coverage. Independent full-suite verification on the exact committed tree, a verified remote push, and remote CI evidence remain outstanding because the configured GitHub credential is invalid and outbound access is blocked. Aggregate storage outside the instrumented UI draft/spool stores and host/process memory, CPU, and wall-clock isolation remain explicit limitations. A future host-wide quota needs an approved shared storage location and crash-recovery policy; stronger CPU/memory/time isolation needs an approved worker/process boundary and deployment coordination. Do not begin DI.3.

## 10. DI.2-F integration and resource governance

DI.2-F started from local and independently verified GitHub tip `991493cd07f700ca2be7a0a4863da63fb01b6806`. DI.2-C was published by fast-forward, including `a47d60261caa62268d354b2fbd93afc6bfe990f5` and `991493cd07f700ca2be7a0a4863da63fb01b6806`, with concurrent Phase 4 commit `958df84ecee2a1db801b08ca5a7aaa32aa815c81` preserved. The publication blockers in §9 describe the earlier session.

The intake and V1 chat interfaces share the existing in-page conversation owner credential. The browser sends the bearer header on gateway file, source, review and publish requests. An owner token edit clears the draft, review, approval, rendered data and visible conversation. Responses started under the previous identity cannot repopulate these views. The backend still authenticates every protected request. API host administration retains its separate admin credential.

| Consumer | Acquisition and ownership boundary |
|---|---|
| Gateway and legacy Persian file/source routes | HTTP owner verification, then registry dispatch via SourceSpec. Gateway and legacy review/publish keep their existing contracts. |
| Synthetic posting uploads | Owner verification and shared CSV parsing precede the domain-specific posting validator and owner-bound stage. |
| Direct and configured API | Registry adapters apply source limits and shared destination policy. Configured API uses Source Engine for pagination, checkpointing and preserved response evidence. Programmatic callers supply applicable trust and provenance context. |
| Generic ingestion CLI, preflight and programmatic mapping | Ingestion run, preflight, mapped-source, Iran data intake and discovery use the registry. The standalone Source Engine runner is an operator-level acquisition primitive with independent configuration and budget enforcement. CLI execution relies on operator access. Publication authority stays at downstream publication interfaces. |

The inclusive raw-source policy remains zero through 524,288,000 bytes. Custom limits can only narrow it. Byte acceptance, aggregate availability, record and format constraints, and publication eligibility remain separate. The existing per-process 1,000 MiB ledger now also charges upload files, file snapshots, configured response spools (including the in-memory portion), and raw-page copies until the atomic rename. Chunks reserve their actual size before each write. Concurrent copies are separate allocations and each is charged. Failed reads, writes, iterator cancellation, and normal close release live reservations. Promoted raw pages are retained evidence and require separate retention and storage planning. SQLite continues to account active draft/review payloads across processes sharing the state file.

Owner review remains required for physical disk and process isolation. A worker restart loses its in-memory ledger and a hard stop can leave orphan upload/snapshot directories or raw-page staging files. SQLite pages and side files, parser allocations, retained evidence, and legacy materialized rows are outside this ledger. The existing application controls are per-process acquisition/upload limits, bounded parser inputs, network timeouts, shared active SQLite payload accounting, and cleanup during Python unwinding. Before multi-worker production intake, agree on a managed temporary volume with a measured quota, separate evidence retention, orphan recovery based on ownership/age, and supervised parser processes with memory, CPU and wall-clock limits. Existing OS or container controls could enforce those limits after deployment authorization. Acceptance evidence should include concurrent workers, interrupted writes, quota exhaustion, cleanup after restart and valid near-ceiling input under the chosen deployment limits.

The historical 25-failure report lacks a retained per-case trace for exact one-to-one attribution. A DI.2-F run reproduced the legacy chat observability failure: the fixture supplies a two-argument mock, while the four-argument call already exists at the pre-DI.2-C baseline. It is a chat test contract issue. The V1 opt-in fixture also failed because it supplied a bare object where DI.2-C now shares the service's ConversationOwners instance. DI.2-F updates the fixture to supply that interface with a real temporary owner store. An intermediate DI.2-F run also found a changed staging diagnostic that broke the existing assertion. The diagnostic prefix was restored. Other reproduced workflow failures concern the real-chat trigger and MCP routing, analysis critic model and context, rendering and routing prompts, structured evidence/language rules and workflow response contracts. These Phase 4/7 and n8n checks need coordination with active owners. Intermediate release-gate results were affected by the repository syntax scan finding generated invalid.py fixture files under an in-repository pytest directory. DI.2-F removed those generated directories and used the release gate's excluded build directory for the final run.

Verification commands and results are recorded below. All local runs used the shared branch at the baseline above with DI.2-F changes and concurrent tracked edits still present. The Node test runs the production JavaScript with a controlled DOM and submits its generated upload request to the real ASGI route using TestClient. Its separate mocked transport case covers missing/invalid credentials, owner switching, API acquisition, review, publish and stale completion. No operational test endpoints or real publication targets were used.

| Verification | Result |
|---|---|
| `node --test tests/test_persian_intake_frontend.mjs` | 2 passed. |
| `python -m pytest -q -p no:cacheprovider --basetemp=.pytest-di2f-final --tb=short tests/test_configured_api_adapter.py tests/test_source_engine_compatibility.py tests/test_source_acquisition_contract.py tests/test_api_adapter.py tests/test_adapter_registry.py tests/test_persian_data_gateway.py tests/test_synthetic_postings_intake.py` | 162 passed before the final raw-page atomic-copy charge, which is covered by the final full-suite selection. |
| DI.1 §10 recorded 18-file command, with `--basetemp .pytest-di2f-di1` | 216 passed. Shared worktree evidence. |
| `python -m pytest -q -p no:cacheprovider --basetemp=build/pytest-di2f --tb=short tests` | 1,520 collected, 1,491 passed, 24 failed, 5 skipped for the reviewed outcomes fixture. The syntax gate's own fixture was excluded because this temp path contains build. No DI.2 acquisition tests failed in this run. |
| Final full suite, same command with an external unique temp path under `$env:TEMP` | 1,520 collected, 1,492 passed, 23 failed, 5 skipped. The syntax gate passed with external temp files. The remaining failures are 22 workflow checks and the legacy chat observability check. |

The storage tests used a scaled quota and measured reservations against actual fixture writes. A 13-byte upload exhausted a 13-byte available budget when its snapshot would allocate additional bytes. A 65,537-byte response encountered a 65,536-byte spool budget and released its partial reservation. These checks do not establish maximum-size parser performance. The checked-in compose UI runs one worker and health checks have deadlines. The UI service configuration does not establish per-acquisition CPU or memory isolation, or a quota for its temporary directory.

The existing NexusOps Python Tests workflow (`.github/workflows/python-tests.yml`) has manual dispatch, read-only repository permissions, loopback Elasticsearch configuration and a placeholder password. It runs compileall and pytest on a GitHub-hosted runner. Its push trigger excludes nexusops-v1. Exact-commit evidence must identify the workflow run's head SHA. An exact DI.2-F run does not resolve the historical DI.1 baseline.

DI.2 remains **PARTIAL** pending the deployment controls decision, legacy materialization and retention work, and independent acceptance evidence. The verified frontend and application resource changes do not authorize any change to live Elasticsearch, credentials, permissions, services, containers, model configuration or workflows.

### Committed-tree CI result

[NexusOps Python Tests run 49134111244](https://github.com/AriaAlimahmoodi/NexusOps/actions/runs/49134111244) was manually dispatched through the existing authenticated GitHub CLI. The run checked out `2c2960981ac0ffe32c679b19f9970ee1f66fb585` on nexusops-v1. Dependency installation and compilation passed. The Python 3.12 command `python -m pytest -q tests` collected 1,501 tests and reported 1,437 passed, 59 failed and five skipped. The standalone Node frontend test is outside this workflow's Python selection and passed separately on the shared checkout.

The 59 failures comprise 57 workflow or workflow-contract checks, one existing legacy chat mock mismatch and one Dataset Registry governance assertion for student_outcomes_synthetic_iran_ce provenance registration. Of the 57 workflow failures, 30 are analysis patcher checks against a committed export missing the expected Ollama Chat Model1 node. The other 27 cover agentic routing, n8n classification behavior, prompts, response composition and evidence/language contracts. The governance assertion passes with the concurrent local governance changes present, so the exact committed-tree discrepancy requires coordination with the dataset owner. The observed CI failure list includes no DI.2 acquisition, adapter, gateway or temporary-ledger tests. The CI result applies to the implementation revision above. The evidence-only commit recording it has the same implementation and test files.

This run establishes a reproducible DI.2-F result with a failing full-suite gate. DI.1's historical baseline remains open. DI.2 remains PARTIAL and requires owner review before DI.3.

## DI.2 targeted finalized-upload correction

Baseline: `0a8e9b9573104cec0a485007554d9f122d17772e` (shared temporary ledger relocation). The normal registry file path always took a second immutable snapshot even when the HTTP upload was already server-owned and finalized.

The registry now provides a server-owned `FinalizedUpload` context and a separate internal `iter_finalized_upload` entry point, sharing the existing adapter selection, record bounds, format validation and receipt lifecycle. It creates a private temporary directory and budgeted writer, closes the writer before parsing, binds the exact SourceSpec, verifies the byte count and SHA-256 before and after complete parsing, and releases the reservation on context exit. Ordinary SourceSpec requests still take the immutable snapshot path; HTTP options cannot select the internal path. Legacy file, specialized posting CSV, and Data Gateway file intake use the same context. Data Gateway releases its raw upload before further posting-specific staging. The source-size policy is unchanged (0–524,288,000 bytes inclusive); aggregate availability, parser constraints and output expansion remain independent limits.

Verification in a scratch source-only copy of the exact baseline (not a local Git checkout):

- Python compilation passed for the modified registry, UI and test modules.
- Direct registry smoke checks passed for scaled exact limit, over-limit invalidation, incorrect source identity, modified content rejection, external snapshot behavior, cancelled receipt and resource release.
- A real 524,288,000-byte (500 MiB) JSONL source containing 500 valid 1 MiB records was processed by the owned-upload registry path with matching SHA-256, exact record count, the single 500 MiB raw reservation and zero remaining reservation after cleanup. Observed initial elapsed time: 15.22 seconds on the scratch host. This is not a full HTTP, spooling, publication, process-memory or deployed-environment guarantee.
- Added regression cases for owned uploads, content mutation, cancellation, external snapshots, wrong source identity, and all three HTTP file routes (including a scaled aggregate-budget gateway case).
- The existing pytest selection could not run in this scratch environment: pytest and the Elasticsearch/OpenAI client dependencies are not installed, and the complete repository checkout is not available. These new HTTP regression cases remain unexecuted here and must run in the existing project environment. No operational service or Elasticsearch access was used.

DI.2 remains PARTIAL pending the relevant regression and integration evidence, explicit residual resource/retention decisions, and owner acceptance. DI.1 historical exact-revision baseline remains open. DI.3 has not begun.


### Post-correction project-environment verification

The operator fast-forwarded the existing shared worktree to `86444e514de71146ff2f26123a412d801112e33f` (compatibility-export syntax fix, following the finalized-upload change `6777f6e2d6bd2f7c49fde85444eb004a0f980887`). The compatibility shim was verified in isolation to import successfully and share the authoritative ledger functions and state. The operator supplied the following successful terminal runs on the shared worktree (Python 3.15 in the local environment):

```powershell
python -m pytest -q -p no:cacheprovider `
  --basetemp "$env:TEMP\nexusops-di2-final-$([guid]::NewGuid())" `
  --tb=short `
  tests/test_source_acquisition_contract.py `
  tests/test_adapter_registry.py `
  tests/test_configured_api_adapter.py `
  tests/test_source_engine_compatibility.py `
  tests/test_api_adapter.py `
  tests/test_persian_data_gateway.py `
  tests/test_synthetic_postings_intake.py
node --test tests/test_persian_intake_frontend.mjs
```

- Python: **167 passed, 0 failed, 0 skipped**, 44.91 seconds.
- Node: **2 passed, 0 failed, 0 skipped**, including the production frontend upload request against the real ASGI route in a controlled test (1.288 seconds total).
- These are operator-reported project-environment results tied to the checked-out HEAD, not a pristine committed-tree CI run; the earlier exact-commit full-suite failure (59 tests) is not superseded.
- The real 500 MiB Registry test and these scoped HTTP regressions are distinct evidence. Neither establishes all-format full-size HTTP, spooling, multi-worker, operational deployment, CPU/memory/time isolation, or host-wide disk guarantees.

**DI.2 scoped application-engine closure recommendation: ready for explicit owner review.** Unified acquisition, source integrity, authenticated intake, and application-level resource accounting now have direct and scoped integration evidence without a known failing ingestion-specific test in the selected runs. Final owner approval must explicitly preserve the outstanding host-level deployment/resource and retained-evidence obligations for DI.5/6/9, as applicable, and the independent full-project release blockers. DI.1 historical committed-tree baseline remains PARTIAL; a replacement baseline requires owner approval. No change to operational data, infrastructure, permissions or model configuration was performed to record this evidence. DI.3 is not started.

## Owner-approved scoped closure — 2026-12-13

The owner approved DI.2 scoped engineering closure using the verified source implementation, exact 500 MiB Registry evidence, and operator-reported 167 Python and 2 Node passing checks recorded at revision `2beab8d3a5a72f39774378a9c9e182997492bdfb`. DI.2 is CLOSED for the acquisition-engine scope. The baseline and operational limitations remain explicit: no pristine replacement CI pass, full-project release gate still open, evidence retention/provenance and publication obligations assigned to DI.5/6, multi-worker disk quotas, orphan recovery and host CPU/memory/time isolation and deployment acceptance assigned to DI.9. These are not waived. No operational publication or infrastructure changes are authorized by this acceptance. DI.3 starts as a separate scoped implementation increment.
