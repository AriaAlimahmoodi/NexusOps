# NexusOps V1 Data Intake and Dynamic Dataset Engine — DI.2

**Status: PARTIAL — independent review and coordinated route migration remain.** DI.2 adds a common acquisition receipt and registry boundary, bounded parsing controls, and a DNS-pinned HTTP transport. The direct adapters and Persian UI Data Gateway use these controls. The legacy Persian intake paths and some configured-source evidence handling still retain separate buffering/parsing behavior, so this is not a full intake consolidation or operational acceptance.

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
