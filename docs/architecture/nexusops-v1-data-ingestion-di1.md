# NexusOps V1 Data Intake and Dynamic Dataset Engine — DI.1 Audit

**Status: PARTIAL — owner review required.** This is an evidence-backed source and test audit with a proposed target architecture. The selected safe test suites pass, but the checkout contains extensive concurrent work, including changes to an ingestion-adjacent Elasticsearch adapter and a governance test. Consequently this is not a clean, reproducible committed-tree test baseline. No runtime changes are part of DI.1.

**Audit date:** 2026-12-13 (client date, Asia/Tehran)

## DI.2 baseline follow-up (2026-12-13)

The DI.2 start-of-work check found local `nexusops-v1` at `94798d4eef78a5981cbf9e36d43d7fba158dc21c`; GitHub's branch API reported the same tip. The user-specified DI.1 reference `ebf8d8d7967e925347d9fbfed6fbcebd85fab4c8` is in the current branch history. GitHub Actions returned no `push` workflow run for that exact commit. The repository's existing Python test workflow supports manual dispatch, but the available GitHub connection has no workflow-dispatch action, and `nexusops-v1` is absent from its push branch filter. The shared worktree could not be made pristine under the no-checkout/no-worktree restriction. The clean committed-tree baseline is still unavailable; DI.1 remains PARTIAL. No checkout, reset, stash, rebase, or test workflow was introduced to manufacture the baseline.

The recorded 18-file DI.1 regression command was also run during DI.2 on the shared checkout after implementation changes: **200 passed, 0 failed, 0 skipped**. This verifies current regression compatibility but does not replace the required exact committed-tree baseline.

**Repository:** `AriaAlimahmoodi/NexusOps`

**Branch:** `nexusops-v1`

**Audit source revision:** `bb6551b4b` (`Record Phase 4 hybrid recovery and prompt experiment`)
**Previously cited reference:** `f24574d7c1d7a03b16468dd551687f3569f504c0` is an ancestor, not the current baseline.

## 1. Executive summary

NexusOps already has useful pieces for a controlled ingestion lifecycle: streaming file and API adapters, bounded source profiling, fixed-contract semantic mapping, canonical normalization, provenance validation, preflight evidence, fake-backed publisher tests, and versioned Elasticsearch publication behind stable aliases. The main generic source path is `ingestion_run.run_ingestion_with_evidence` → adapter registry → `data_ingestion.ingest_source` → mapping/normalization/preflight → `atomic_data_publisher.ingest_real_records_atomically`.

That path currently resolves only contracts known by the code-defined `Dataset Registry`. It does not create, version, approve, or register previously unseen dataset contracts. The Persian UI's contract gateway also uses six hard-coded signatures and explicit mappings into registered datasets. The separate historical “dynamic” dataset feature writes skill/course records into one Elasticsearch document with `data.enabled: false`; it is not a general record-level dataset and is not exposed through `AnalyticalAccess`.

Four issues need priority before broadening publication: (1) the legacy semantic workflow directly instantiates an Ollama assistant whose default is the prohibited `qwen3:4b`; (2) upload and publication routes in the Persian UI do not bind draft/review ownership or approval to an authenticated principal (chat history has separate bearer authentication); (3) the generic HTTP adapter permits configured HTTP(S) destinations without private-network/DNS destination controls; and (4) the current Dataset Registry/read scope is intentionally bounded, so an Elasticsearch index alone cannot make a new dataset available to V1 analytics, computation, retrieval, or analysis.

The recommended architecture is one lifecycle and publication boundary reused by file, API, configured-source, and UI entry points. Keep the current fixed operational contracts intact; add a separately approved, versioned dynamic contract registry only after agreeing ownership and interface with Phase 2 Semantic Registry and Phase 3 `AnalyticalAccess` owners. Route all model proposals through the existing Shared Model Gateway. No separate analytics, retrieval, computation, or model-routing engine belongs in ingestion.

## 2. Repository baseline and preservation

| Item | Observed evidence |
|---|---|
| Branch | `git branch --show-current` → `nexusops-v1` |
| HEAD / local upstream | `bb6551b4b`, `origin/nexusops-v1`; status reported the branch aligned with its local tracking ref at audit start |
| Recent history | `bb6551b4b`, `c880cbd1f`, `f24574d7c`, `dea5cc3bb`, `0a91f9c24` |
| Remote | `origin` points to `https://github.com/AriaAlimahmoodi/NexusOps.git`; a live remote ref check is required immediately before publication |
| Worktree | 10 tracked files modified and 80+ untracked work/evidence artifacts at audit start. These include Phase 4/7 documents and code, a Phase 7 workflow, test edits, `.vscode/settings.json`, reports, pytest temp data, deployment/evidence files, and backups. See the initial `git status --short --branch`; the working tree is shared. |
| Ingestion-adjacent concurrent edits | `tools/adapters/elasticsearch_adapter.py` changes the import to `get_serving_elasticsearch_client`; `tests/test_data_governance.py` adds synthetic outcomes mapping assertions. Neither was modified by DI.1. |
| Uncommitted changes | Preserved; no stash, checkout, reset, rebase, or destructive Git operation was used. No unrelated path was staged by this audit. |
| Runtime / infrastructure | No Elasticsearch request, index/alias/mapping/template change, credential or model setting change, container/service change, deployment, workflow publication, or operational data write was performed. |

No repository `AGENTS.md` is tracked. Existing architecture records reviewed include `docs/phase9-source-agnostic-ingestion.md`, `docs/universal-api-ingestion-engine-fa.md`, `docs/architecture/nexusops-v1-baseline.md`, and the Phase 2/3/5/6/7 architecture records. Phase 9 and the source-discovery record describe predecessor states and should not be read as proof of current route behavior; source and tests below take precedence.

## 3. Development history and authoritative constraints

The relevant Git history shows the ingestion engine evolved incrementally rather than as one unified feature. Notable commits include `404853fa9` (validated real-data boundary), `95b06c2` (versioned atomic publication), `76715fc` (protect staging index when alias outcome is uncertain), `abb32f1` (streaming source coordinator), `3a90724` (bind mapping spec to source manifest), `9a3da05` (configuration-driven API acquisition), `f9ff157` (raw acquisition evidence checks), `3e9f26d` (offline integrity-checked API reader), `ddd7efb` (same-origin redirect correction), `edc8ff7`/`9b0e50e` (unify Persian intake and verified publication), and `a31a23be2` (V1 semantic data layer). These commits document capability history, not proof that every historical CLI or UI path remains deployed.

The approved constraints for subsequent work are: preserve Phase 1–9 ownership and existing acceptance contracts; use the approved Groq `qwen/qwen3.8-27b` primary and Ollama `qwen3:8b` fallback through the existing quota-governed Shared Model Gateway; never use `openai/gpt-oss-120b` or `qwen3:4b`; do not create another registry, model router, analytics engine, RAG engine, compute engine, service, or dependency without demonstrated need; and do not infer runtime deployment from files or historical CI alone.

## 4. AS-IS architecture

```mermaid
flowchart TD
  F[File / configured source / API] --> A[SourceAdapterRegistry]
  A --> P[Source profiling and schema compatibility]
  P --> M[Fixed Dataset Registry contract]
  M --> S[Reviewed SourceMappingSpec]
  S --> N[Canonical normalization and provenance]
  N --> Q[Ingestion preflight and evidence]
  Q --> W[AtomicDataPublisher]
  W --> X[Versioned physical index]
  X -->|atomic alias switch| L[Registered stable alias]
  L --> R[Fixed Dataset Registry / AnalyticalAccess]
  R --> C[Authorized V1 consumers]

  U[Persian UI legacy intake] --> T[Temporary drafts / reviews]
  U2[Persian UI contract gateway] --> G[Six known signatures and registered contracts]
  T --> D[Legacy single-document dynamic index]
  D --> H[Regex intent + Python calculations]
  G --> N
  G --> SP[Specialized synthetic posting publisher]
  SP --> L
```

The diagram distinguishes implemented code paths from live deployment. Deployment state of all UI and CLI entry points was not independently verified in this source-only audit.

### Actual execution-path matrix

| Path | Evidence and observed lifecycle | Classification / limitation |
|---|---|---|
| Generic file / mapped-source CLI | `scripts/ingest_mapped_source.py` → `tools/ingestion_run.py:run_ingestion_with_evidence` → `tools/adapters/registry.py` → `tools/data_ingestion.py:ingest_source` → mapping, normalization, preflight → atomic publisher. Evidence report is written atomically. | Implemented, contract-driven, verified with fake client; runtime invocation/deployment not established. |
| Generic configured API acquisition | `tools/source_engine/config.py`, `runner.py:acquire_api_source`, `checkpoint.py`, `raw_reader.py`, `adapters/configured_api_adapter.py`; raw pages/checkpoints/hash manifest feed adapter registry and generic ingestion after complete acquisition. Supports JSON REST/POST and configured pagination/retries. | Implemented and tested offline; no Elasticsearch write in acquisition itself. |
| Direct API adapter | `tools/adapters/api_adapter.py:APISourceAdapter` fetches JSON/JSONL with byte budget, paging, receipts, and optional retries, then emits records to generic pipeline. | Implemented; initial destination/private-network protections are insufficient for untrusted caller use (F-03). |
| Legacy Persian upload | `/api/intake/file` and `/api/intake/source` in `tools/persian_ui/app.py` → `tools/persian_ui/datasets.py:intake` → review → `datasets.publish`. CSV/JSON parsed into an in-memory list and stored in temporary drafts. | Retained compatibility path; limited domain and memory amplification concern; review ID is not user-bound. |
| UI contract file intake | `/api/gateway/intake` → byte-limited temporary file → adapter registry → PDF template extractor or `RecordSpool` → six-signature `infer_dataset_type` → suggested mapping → review/preflight → generic publisher or specialized pathway. | Implemented, explicit review and validation; known signatures only; no unseen-contract creation. |
| UI contract API intake | `/api/gateway/source` validates registered HTTPS hostname, then direct API adapter → spool → six-signature inference → review path. | Implemented; host allowlist exists, but DNS resolution/address binding and private destination checks are not demonstrated. |
| Semantic mapping CLI/workflow | `scripts/match_source_semantics.py`, `scripts/assist_source_semantics_with_ollama.py`, `tools/semantic_mapping_workflow.py:analyze_source_mapping`, `semantic_review.py`, then mapping CLI. Deterministic bilingual/alias score plus optional direct Ollama proposal; fingerprinted review artifact. | Existing-dataset mapping only; no approved V1 Gateway integration in this path; model default violates policy (F-01). |
| Source profiling/compatibility | `tools/source_discovery.py` bounded CSV/record profile; `tools/source_compatibility.py` and `tools/source_engine/compatibility.py` compare to known profiles. | Read-only and reusable; physical profile/type is not a semantic contract. No generic arbitrary schema contract publisher. |
| Real-data publication | `tools/data_ingestion.py:ingest_real_records` delegates to `tools/atomic_data_publisher.py:ingest_real_records_atomically`; validates manifest/records/identity, stages a versioned index, copies previous snapshot, bulk indexes, checks count, rechecks base alias, switches alias, retains old versions. | Strong controlled boundary for registered real datasets. In-process lock only; cross-process writer coordination remains deployment-owned. |
| UI dynamic skill/course dataset | `tools/persian_ui/datasets.py:publish` creates `nexusops_real_dynamic_datasets_v1`; each ID is one document, `data` is `enabled: false`; `answer_dataset` regex-selects count/top-skill work and computes in Python. | Historical specialized feature, not generic dataset-level search/aggregation/pagination, schema discovery, or AnalyticalAccess availability (F-02). Duplicate document ID uses create semantics and conflicts. |
| Synthetic posting publication | `tools/persian_ui/posting_stage.py`, `synthetic_postings.py`; bounded staging, explicit synthetic classification, specialized validator/publisher, alias and readback verification. | Specialized retained path with separate contract; not equivalent to generic unknown-dataset intake. |
| Other specialized publication | e.g. `tools/reviewed_national_witness_publisher.py`, scripts in `scripts/`, dataset-specific importers under `tools/datasets/`. | Keep where domain-specific invariants are not expressible in canonical generic contracts; map consumers and contracts before consolidation. |
| Dynamic dataset selection and analysis | `tools/dataset_registry.py` code-defined profiles and fixed operational semantics; `tools/analytical_access.py`, `tools/relationship_access.py`, `tools/agent/v1_mcp_access.py` consume registered scope/contracts. | New index is not automatically discoverable or accessible. Registry extension and authorized read contract are required. |

## 5. Component inventory, reuse, and disposition

The inventory below covers 41 directly inspected Python modules. Tests and secondary consumers are called out where material; the repository contains additional dataset-specific importers and operational scripts that must be included in per-stage integration tracing.

| Component(s) | Responsibility / contract / observed boundary | Status, coverage, disposition |
|---|---|---|
| `tools/adapters/base.py`, `registry.py` | `SourceSpec`, adapter protocol, default format registry, shared 500 MiB source byte constant. | Reuse as common parsing boundary; keep format-specific adapters. |
| `adapters/csv_adapter.py`, `json_adapter.py`, `xlsx_adapter.py` | Iterator parsers for CSV, JSON array/JSONL/envelopes, and XLSX. | Reuse; test via source adapter and UI gateway suites. Resource limits beyond byte caps and parser-specific hostile-input limits need acceptance evidence. |
| `adapters/pdf_adapter.py`, `persian_ui/pdf_templates.py` | pypdf text per page; extraction only from known labeled fields/templates. Pages without extractable text report OCR may be needed. | Reuse parser; extend template/extraction contract only when needed. No OCR, general table or arbitrary-document extraction verified. |
| `adapters/api_adapter.py` | HTTP(S) JSON acquisition, bounded bytes, paging, retries, origin comparison for pagination, receipt. | Reuse with generalized destination policy before untrusted use. |
| `source_engine/config.py`, `runner.py`, `checkpoint.py`, `raw_reader.py` | Declarative API request/pagination, same-origin next-URL redirects, checkpointed raw pages, hash manifest, contained raw reader. | Reuse; configured JSON API only. |
| `adapters/configured_api_adapter.py`, `mapped_source.py` | Bridge saved API config to adapter registry; derived-record adapter support. | Reuse after tests across API and generic flow. |
| `tools/source_discovery.py`, `datasets/data_profiler.py`, `datasets/schema_discovery.py` | Source-side bounded CSV/record profiling; live Elasticsearch mapping/field capability and quality profiling. | Reuse for physical discovery; do not treat as contract approval. Live schema discovery was not called in DI.1. |
| `source_compatibility.py`, `source_engine/compatibility.py` | Deterministic comparison against Dataset Registry profiles and target mappings. | Reuse for known contracts; no new contract registration. |
| `semantic_matching.py`, `semantic_mapping_workflow.py`, `semantic_review.py` | Bilingual alias/type scoring, optional LLM-assisted candidates, reviewed field mapping, fingerprinted source analysis artifact. | Reuse deterministic core; extend gateway/interface only after Phase 4 coordination; ensure artifact binds exact data/contract/target. |
| `ollama_semantic_assist.py` | Direct Ollama structured semantic proposals, network client and model default. | Migrate its proposal backend behind shared gateway; policy conflict F-01. |
| `data_normalization.py`, `data_governance.py` | Registry-driven normalization; real provenance/manifest checks and dataset audits. | Reuse; test generalized negative and provenance contracts. |
| `ingestion_preflight.py`, `source_ingestion_preflight.py` | Stream canonical/source-mapped records, count quality issues, block invalid batches before publication. | Reuse and consolidate diagnostics with future lifecycle record. |
| `ingestion_run.py`, `ingestion_evidence_verifier.py` | CLI orchestration, run receipt/evidence, bounded atomic JSON report; verifier checks evidence shape. | Reuse as run orchestration/evidence. Evidence verifier validates report, not independent live index state. |
| `source_mapping.py` | Immutable `SourceMappingSpec`; source-to-canonical projection and iterator. | Reuse. Mapping contract currently points at a registered dataset. |
| `data_ingestion.py` | General real record and mapped source facade, attaches existing normalization and registry. | Retain as stable call surface; route to one publisher. |
| `atomic_data_publisher.py` | Staging index, strict mapping, bounded bulk, ID dedupe, count checks and alias swap. | Retain/extend as primary controlled write boundary; implement distributed lease/CAS or deployment serialization before concurrent writers. |
| `dataset_registry.py`, `tools/datasets/*` | Code-owned profiles, mappings, identities, provenance, fixed operational IDs and query contracts. | Retain existing contracts. Coordinate dynamic contract registration with Phase 2/3 rather than arbitrary index access. |
| `persian_ui/data_gateway.py` | UI bounded spool, six fixed signatures, mapping/review checks, key dedupe, provenance and generic publisher bridge. | Reuse safe helpers; consolidate orchestration with generic lifecycle. UI is not a new registry. |
| `persian_ui/datasets.py` | Legacy UI CSV/JSON/API and skill/course singleton-document feature. | Preserve compatibility pending consumer/migration audit; deprecate singleton dataset only after verified migration. |
| `persian_ui/api_hosts.py` | SQLite hostname allowlist, rejects literal IP/local names. | Reuse as policy input; add DNS pinning / resolved-address checks and revalidation on redirects before security acceptance. |
| `persian_ui/temporary_items.py` | SQLite temp items scoped by namespace and random token, expiry 30 min, retain latest eight per namespace. | Reuse short-lived state, add principal ownership and approval binding. |
| `persian_ui/posting_stage.py`, `synthetic_postings.py` | Specialized bounded synthetic posting validation, snapshot publication and readback. | Retain until the shared lifecycle has parity and synthetic data controls pass. |
| `persian_ui/app.py` | FastAPI routes for legacy intake, gateway, publication, admin host allowlist, and V1 conversation. Chat history has bearer authentication; intake/review/publish routes do not show principal authentication. | Shared UI integration boundary; security owner coordination required before reuse/publication changes. |
| `analytical_access.py`, `relationship_access.py`, `agent/v1_mcp_access.py` | Existing typed read, registered relationship, and MCP read contracts. | Reuse for published data; extend registry contract only through Phase 2/3 owners. |

Test evidence includes `tests/test_source_ingestion.py`, `test_source_ingestion_integration.py`, adapter-format tests, `test_atomic_data_publisher.py`, `test_ingestion_run.py`, `test_ingestion_preflight.py`, `test_ingestion_evidence_verifier.py`, semantic workflow/review tests, `test_persian_data_gateway.py`, and `test_dataset_registry.py`. Mock-backed pass does not establish operational Elasticsearch acceptance.

## 6. Confirmed findings and potential risks

| ID / priority | Evidence and root cause | Consequence / general correction / regression requirement |
|---|---|---|
| **F-01 / P1 — approved-model policy violated by semantic proposal path** | `tools/ollama_semantic_assist.py:DEFAULT_OLLAMA_MODEL` is `qwen3:4b`; `semantic_mapping_workflow.py` directly imports/constructs `OllamaSemanticAssistant`; client uses direct Ollama HTTP. The V1 builder in `persian_ui/app.py:build_v1_model_gateway` and `tools/conversation_gateway.py:ModelGateway` are separate. | Semantic intake bypasses approved Shared Model Gateway, quota/routing/fallback, and approved model names. DI.4 must route structured proposals through existing gateway (`qwen/qwen3.8-27b`, local `qwen3:8b`) and reject prohibited settings. Regression: mock gateway calls, quota/fallback and policy rejection; no live inference required. |
| **F-02 / P1 — no general unseen-dataset contract/publication path** | `data_gateway.infer_dataset_type` enumerates six signatures; `dataset_registry.DATASET_PROFILES` and `_DATASET_SEMANTICS` are code-defined; publisher calls `get_dataset_profile`. The historical singleton index has one document per ID with `data.enabled=false`. | Unknown schemas cannot become registered analytical datasets; singleton object disables document-level field indexing and does not provide generic pagination/aggregation/cross-dataset access. Design a governed dynamic contract that resolves through existing authorized access interfaces. Regression: unseen domains, strict mapping, lifecycle registration and authorized analytical query. |
| **F-03 / P1 — HTTP destination controls are not uniform** | `APISourceAdapter._validate_url` accepts any HTTP(S) hostname and `_request` calls `urlopen`; there is no initial private/reserved IP or DNS rebinding check. Same-origin pagination is not an initial destination policy. UI has an allowlist but no observed address pinning. | If callable by an untrusted source submitter, can expose SSRF to private services/metadata endpoints. Separate trusted configured-source use from user-submitted API intake; resolve and validate addresses, pin connection, revalidate redirects/origin, block private/reserved ranges, and protect credentials. Regression: loopback/private IPv4/IPv6, DNS rebinding, redirects, alternate encodings and public allowlist. No operational attack testing. |
| **F-04 / P1 conditional — upload/review routes lack principal-bound authorization** | `/api/intake/*`, `/api/gateway/*`, `/api/review`, `/api/publish` have no authentication dependency in `create_app`; only API-host administration checks token. Chat-history routes separately call `history_owner`. Draft/review items are opaque random tokens with 30-minute expiry, but no principal ownership or approver identity is stored. | Any caller able to reach the UI can submit/read/approve by token capability; no authenticated approval audit exists. Confirm deployment exposure and auth ownership with Phase 4; bind drafts/reviews/approval digest to authenticated identity and authorize publish. Regression: cross-user token access, unauthorized publish, replay, expiry, altered mapping/content/destination. |
| **F-05 / P2 — publication coordination is process-local** | Atomic publisher uses `_PUBLISH_LOCK`, rechecks alias before update, and documents one publisher process per dataset; process-local lock does not coordinate multiple workers. | Concurrent processes can race between recheck and atomic alias action. Add deployment-level per-dataset serialization/CAS/lease or make write orchestration single-writer. Regression: multi-writer race, crash at each publication step, retry and alias-state recovery. |
| **R-01 / P2 — partial receipt/idempotency state is UI process-local and incomplete** | `gateway_submissions` is an in-memory set keyed by `(source sha256, collection_batch)` and checked only within process; it omits dataset and reviewed mapping/contract. | Restart loses replay memory; the same bytes/batch routed differently may collide within one process. Bind idempotency to canonical approval digest including principal, source hash, contract/version, mapping, destination and mode; persist according to approved lifecycle. |
| **R-02 / P2 — bounded upload bytes do not prove bounded parser memory/CPU** | Legacy `datasets.intake` materializes rows in a list; modern gateway uses `RecordSpool`, but XLSX/PDF decompression/page costs and concurrency budgets are not established. Shared byte cap is 500 MiB. | Memory/CPU amplification and availability risk for hostile large files. Add format-specific row/page/decompression/CPU/concurrency budgets and cleanup tests; retain streaming parser paths. |
| **R-03 / P2 — review is not approval-bound immutable evidence** | Generic semantic review fingerprints analysis report; UI gateway persists a review tuple and publish token, but no principal and canonical digest over exact reviewed bytes + contract version + mapping + destination + publication mode is enforced across all paths. | A future edit path or alternate entry could reuse stale approval. Implement one immutable lifecycle artifact and invalidate approval on any digest change. |
| **R-04 / P2 — operational acceptance unavailable in this audit** | No live schema/readback or deployment checks were run; prohibition on operational mutation honored. CI and mock tests are not live service evidence. | Avoid claiming runtime availability or full security acceptance. Obtain separately authorized read-only operational checks at DI.9. |
| **U-01 / owner decision — dynamic storage and retention** | Existing generic publisher supports registered mappings; legacy singleton storage is unsuitable for arbitrary analytical records. No dynamic contract publication API or retention policy is established. | Decide contract ownership, versioning/compatibility, physical storage selection by grain/size/security, alias/version retention and rollback before DI.6/DI.7 implementation. |

No observed evidence justifies calling current PDF support OCR, arbitrary PDF/table extraction, or general-purpose document ingestion. `pdf_adapter.py` extracts page text; `pdf_templates.py` recognizes labeled registered fields and reports unsupported pages.

## 7. Security and write boundaries

**Observed write authority:** generic publisher creates versioned Elasticsearch indices and changes aliases; legacy/synthetic UI publishers also write; configured API acquisition writes raw local files/checkpoints only. Read-side `schema_discovery`/`data_profiler` query Elasticsearch but were not invoked. No security claim is made from tests alone.

Existing controls worth reusing: byte ceiling; extension/content sniffing in UI gateway; duplicate CSV/JSON field checks; strict registry mappings; same-origin redirect logic in configured acquisition; API host registry; bounded tempfile spooling; source SHA-256 receipts; record-level provenance; exact readback on selected publishers; review tokens with expiry; explicit chat-history bearer auth.

Required security acceptance includes file size/type and malformed parser cases; path traversal and raw artifact containment; archive/decompression and parser CPU/memory limits; API allowlists, DNS pinning and private-network denial; redirect/origin validation; secret redaction; authentication, principal ownership and role authorization; approval digest integrity and expiry; prompt injection separation from deterministic validation; principal read/write separation; schema/field-growth quotas; duplicate/replay and cross-process publication races; unauthorized dataset discovery; and sensitive-field classification/exposure. Use fixtures and mocks; no intrusive operational testing.

## 8. TO-BE architecture and dataset contracts

```mermaid
flowchart TD
  E[File / API / configured / UI entry points] --> I[Shared secure intake and source receipt]
  I --> A[Existing source adapter registry]
  A --> D[Physical schema and bounded profiling]
  D --> C{Contract resolution}
  C -->|known| K[Existing Dataset Registry contract]
  C -->|unseen| N[Proposed versioned dynamic contract]
  N --> H[Shared Model Gateway proposal + confidence/ambiguity]
  H --> V[Deterministic contract validation and authorized review]
  K --> M[Reviewed semantic mapping]
  V --> M
  M --> Z[Normalization, quality, provenance, classification]
  Z --> R[Immutable review artifact and principal-bound approval]
  R --> P[Existing controlled publication boundary]
  P --> X[Versioned physical storage / staged candidate]
  X -->|verified activation| G[Approved Dataset Registry + Semantic Registry contract]
  G --> Q[Existing AnalyticalAccess / relationship contracts]
  Q --> O[Authorized compute, retrieval, analysis and MCP consumers]
```

These are logical responsibilities, not a proposal for separate services. Reuse adapter, mapping, normalization, governance, evidence, registry and publisher boundaries. A contract contains stable dataset ID, version, description, record grain, field physical types and semantic roles, required/optional rules, identity definition, provenance/classification rules, allowed operations, relationship proposals, mapping and compatibility policy, storage/publication metadata, and lifecycle/owner. LLM output is untrusted proposal data; deterministic validators enforce all fields and permissions.

### Existing registered dataset flow

1. Receive through any entry point with source URI/name, byte/hash receipt, requester principal and bounded parser options.
2. Discover structure and resolve one existing contract. Report ambiguity; do not silently choose.
3. Generate semantic mapping candidates, require review for low-confidence or consequential choices, validate target fields against registry.
4. Normalize deterministically; validate identity, provenance, classification, source/canonical types and dataset-level quality.
5. Freeze content, contract, mapping, destination, mode, evidence and approver identity into a digest; require authorized approval of that exact digest.
6. Publish by approved append/update/replace/version policy through atomic publisher, verify exact counts/identities/alias/readback, then record receipt. Failure leaves active alias untouched and staging recoverable/quarantined under explicit retention policy.

### Previously unseen dataset flow

1. Apply the same intake/parser/receipt/physical profiling boundary.
2. Ask the Shared Model Gateway only for candidate meanings, identity, classifications, operations and relationships; return confidence, alternatives and uncertainty.
3. Deterministically validate a proposed contract; assign no permissions from model output. Authorized owner reviews and approves a versioned contract and storage/retention policy.
4. Validate records and exact approval artifact. Stage a candidate using strict, explicit mappings and bounded field growth; use a record index for record-grain data and another reviewed representation where documents/aggregates warrant it.
5. Verify the physical publication, then activate the contract in coordinated Dataset/Semantic Registry interfaces. Registry activation must be recoverable/idempotent with publication and must not expose an unregistered target.
6. Add a scoped read/relationship contract to existing `AnalyticalAccess` and relationship registry before marking the dataset analytically available. Existing authorization/filter/classification protections remain authoritative.

### Lifecycle and consistency

Reuse existing state/evidence structures where possible; do not add a competing state manager. Required conceptual transitions: `RECEIVED → PARSED → PROFILED → MAPPED → VALIDATED → READY_FOR_REVIEW → APPROVED → STAGED → VERIFIED → PUBLISHED`; applicable terminal/side states include `REJECTED`, `CANCELLED`, `EXPIRED`, `QUARANTINED`, `FAILED`, and `RECOVERY_REQUIRED`. Each transition records actor, UTC time, artifact digest, contract version, evidence, destination and reason; unauthorized/invalid transitions fail closed.

Publication and registry activation span systems without one distributed transaction. Use an idempotent publication operation record/outbox or recoverable two-phase activation: stage and verify data; persist an activation intent; atomically switch the data alias; activate matching registry version; reconcile on restart. Do not expose data to analytical access until both active versions agree. Do not delete prior indices until approved retention and rollback checks pass. Approval expiry or any changed content, mapping, contract, destination or mode invalidates approval. Define cross-process lock/CAS, replay key, retry and crash-recovery behavior before implementation.

## 9. Dependency and coordination matrix

| Track | Existing interface / owner boundary | Ingestion dependency and coordination | Proceed independently? / milestone |
|---|---|---|---|
| Phase 1 architecture | `docs/architecture/nexusops-v1-baseline.md` and approved principles | Ensure contract, security, lifecycle, evidence, migration and reuse align. | Yes; DI.2–5 can proceed within fixed registry. Review at DI.1/DI.9. |
| Phase 2 semantic layer | `dataset_registry.py`, Semantic Registry/contract records and query fields | Agree dynamic contract owner, IDs/versioning, field semantics, classification, compatibility. No duplicate registry. | Yes for intake/parser and registered contracts. Integrate proposed contracts in DI.7. |
| Phase 3 analytics/relationships | `AnalyticalAccess`, `RelationshipAccess`, relationship registry | Scope, field visibility, identity/grain, operations and relationship approval; no arbitrary index selection. | Yes; dynamic datasets require Phase 3 adapter/registry integration before analytical availability (DI.7). |
| Phase 4 model/auth | `conversation_gateway.ModelGateway`, `HybridModelGateway`, `build_v1_model_gateway`, owner service | Replace direct legacy Ollama assistant; establish model proposal schema, quotas, provider policy, principal/role identity, approval authority. Shared UI files may conflict. | Parser/validator work proceeds; gateway and auth integration at DI.4/6 with owner review. |
| Phase 5 compute | `tools/computational_engine` and typed registry reads | Add supported operations only through registered contracts; no ingestion-local compute. | Yes; integrate new dataset when Phase 3 contract provides typed access (DI.7). |
| Phase 6 retrieval/RAG | `retrieval_contract.py`, retrieval interface and Phase 6 owner | Data classification, eligibility, provenance and authorized retrieval indexing; do not duplicate RAG. Phase 6 operational acceptance outstanding per project brief. | Yes; defer availability claims until owner acceptance and integration at DI.7/9. |
| Phase 7 analysis | `tools/agent` analysis services and evolving Phase 7 contracts | Consume authorized AnalyticalAccess results, classification/provenance; do not put analyst logic in ingestion. Shared model/UI files may conflict. | Yes; coordinate read contract after Phase 3; final integration DI.7/9. |
| Phase 8 MCP | Existing MCP contracts are being redesigned | Expose reviewed ingestion lifecycle as contracts/tools only after core authorization and lifecycle stable; avoid parallel MCP schema. | Core DI.2–7 can proceed; integrate at DI.8. |
| Phase 9 n8n | Existing workflow contracts/runtime | Optional orchestration over stable authorized API; no hidden publication bypass or credentials in workflow. | Yes; connect only after stable API, auth and recovery; DI.8/9. |

### Existing dependencies assessed

Current `requirements.txt` and lock files already include FastAPI, Pydantic, HTTPX, Elasticsearch client, openpyxl, pypdf and pdfplumber; locked values reviewed include Elasticsearch 9.5.1, FastAPI 0.165.1, HTTPX 0.29.0, openpyxl 3.1.5, pdfplumber 0.11.11, pypdf 6.21.4 and Pydantic 2.14.4. Standard library provides CSV/JSON, tempfile, SQLite, hashing, URL parsing and zip inspection. The adapters and fake clients cover useful local functions. No additional dependency or service is justified by DI.1. Elasticsearch bulk, mappings, field capabilities and alias operations are already used; use them via existing adapter/publisher boundaries and validate exact guarantees before extending.

## 10. Test baseline and limitations

**Exact command (PowerShell):**

```powershell
$env:PYTHONDONTWRITEBYTECODE='1'
$tmp=Join-Path $env:TEMP 'nexusops-di1-pytest'
python -m pytest -q -p no:cacheprovider --basetemp $tmp tests/test_adapter_registry.py tests/test_data_ingestion.py tests/test_data_governance.py tests/test_dataset_registry.py tests/test_atomic_data_publisher.py tests/test_source_ingestion.py tests/test_source_ingestion_integration.py tests/test_source_ingestion_preflight.py tests/test_source_ingestion_preflight_cli.py tests/test_ingestion_preflight.py tests/test_ingestion_run.py tests/test_ingestion_evidence_verifier.py tests/test_semantic_mapping_workflow.py tests/test_semantic_matching.py tests/test_semantic_review.py tests/test_ollama_semantic_assist.py tests/test_persian_data_gateway.py tests/test_pdf_template_contract.py
```

| Measure | Result |
|---|---:|
| Test files selected | 18 |
| Tests collected/executed | 200 |
| Passed | 200 |
| Failed | 0 |
| Skipped | 0 |
| Blocked in selected command | 0 |
| Full repository suite | Not run (unexecuted) |
| Live model / live API / live Elasticsearch acceptance | Not run (prohibited or not needed for non-destructive audit) |

The selected suites use fake publisher clients, local temp files, stub HTTP responses and mocked Ollama openers. They do not establish deployment behavior. The test command ran on the shared dirty checkout at `bb6551b4b` plus its local modifications; in particular `tests/test_data_governance.py` includes concurrent assertions not present at HEAD, and the Elasticsearch adapter is modified. Thus 200/200 is a useful safe local regression result, not a clean HEAD baseline. To establish a pristine committed-tree baseline later, use an owner-approved isolated checkout/worktree or equivalent CI artifact; DI.1 did not create one due explicit concurrent-work constraints. Full suite and live read-only service acceptance remain unexecuted.

## 11. DI.1–DI.9 roadmap and measurable gates

| Stage | Scope and acceptance gate |
|---|---|
| **DI.1 — Audit (this package)** | Evidence-backed paths, inventory, findings, architecture, safe baseline, dependencies and roadmap recorded. Status remains PARTIAL until owner accepts worktree/test-baseline limitation and final Git publication state. |
| **DI.2 — Unified File & API Intake** | One normalized `SourceSpec`/receipt contract across file, direct API, configured API and UI; adapter registry selected from content safely; no duplicate parsing lifecycle. Tests: CSV/JSON/JSONL/XLSX/PDF/API paths, malformed and empty inputs, redirects, private destination denial, hash/byte receipts, retry/checkpoint behavior; 100% assertions for cap boundaries; zero Elasticsearch calls in acquisition tests. |
| **DI.3 — Automatic Schema Discovery** | Bounded profiler returns physical field path/type/null/count/sample diagnostics and ambiguity; known contract resolution remains deterministic; unseen schemas produce proposal only. Tests: at least 3 subject domains, nested/variant schemas, missing/extra/conflicting types, large streaming input with bounded memory assertion; zero publication/registry mutations. |
| **DI.4 — Semantic Mapping & Normalization** | Existing Shared Model Gateway only; structured proposals validate against typed schema; human review required under ambiguity; normalization deterministic/replayable. Tests: approved primary/fallback policy, quota/routing mock, malformed model response, prompt injection, low-confidence and bilingual fields; no model can approve/publish/change permissions. |
| **DI.5 — Validation, Quality & Provenance** | One deterministic preflight contract covering source provenance, classification, grain/identity, quality and schema limits. Tests: invalid/missing provenance, real/synthetic conflict, duplicate/conflicting IDs, referential integrity, schema abuse; all invalid batches fail closed with bounded evidence. |
| **DI.6 — Controlled Review & Publication** | Exact artifact digest approval, authenticated roles/ownership, immutable publication intent, idempotency, multi-process coordination, alias verification, recovery and retention policy. Tests at each injected failure point; no active alias changes on pre-verification failure; concurrent same-dataset writers serialize/reject safely; replay semantics exact. |
| **DI.7 — Dynamic Dataset Registry Integration** | Approved unseen contract/version is discoverable only via registry; supports authorized typed access and explicitly reviewed relationships through existing engines. Tests: registered contract resolution, unauthorized target/field zero backend calls, schema evolution compatibility, mixed old/new dataset analysis with independently computed expected result. |
| **DI.8 — MCP Integration** | Expose stable authorized ingestion operations in Phase 8 contract; validate identity, scopes, payload sizes, status and errors. Tests: valid/invalid/authz cases, replay and lifecycle transitions; existing MCP contract regressions pass. |
| **DI.9 — End-to-end acceptance** | Full source→review→approval→publish→registry→authorized consumption and recovery across existing/unseen schemas and different domains. Include malformed/large inputs, ambiguous mappings, duplicate/conflicting identity, invalid provenance, unauthorized requests, publication failures, evolution and existing+new authorized analysis. Exact independent expectations and operational read-only before/after evidence; no reduced criteria or test-specific logic. |

Existing V1 phase acceptance gates remain in force; these DI criteria add coverage and do not weaken them.

## 12. Outstanding decisions and blockers

1. Owner/identity of dynamic Dataset Registry and Semantic Registry records, version compatibility and review authority (Phase 2).
2. How `AnalyticalAccess` admits dynamic versions, classifies fields and records relationship approvals without arbitrary index selection (Phase 3).
3. Authenticated principal/role boundary for existing UI intake routes; confirm deployment exposure and align with reopened Phase 4 work.
4. Shared Model Gateway structured-proposal interface and exact approved primary/fallback configuration for ingestion use.
5. Per-dataset physical storage selection, size/grain limits, version retention, rollback and quarantine policy.
6. Cross-process publication serialization and durable approval/idempotency record design.
7. Whether and when the singleton skill/course feature can be migrated/deprecated after consumer and data migration evidence.
8. A clean committed-tree test baseline and full-suite selection after unrelated active changes settle.
9. Live provider/model availability, serving deployment and operational Elasticsearch state were not verified and must remain unclaimed.

## 13. DI.1 acceptance recommendation

**PARTIAL — not accepted as complete.** The current repository baseline and source architecture are established; 41 code modules, 18 targeted test files, 13 principal execution families, reuse boundaries, confirmed findings, security boundaries, target flows, integrations, and DI.2–DI.9 gates are documented. The safe targeted suite passed 200/200. However, the checkout is substantially dirty, concurrent edits touch ingestion-adjacent code/tests, the committed-tree baseline is therefore not reproducible from this run, the complete repository suite was not run, and live deployment/model availability was not verified. Project owner should review these explicit limitations before accepting DI.1. This recommendation makes no operational acceptance claim for later stages.

## 14. DI.2 recommendation

Proceed next with **DI.2 only: unify intake contracts and secure parsing for existing registered contracts**. Begin with adapter/request/receipt interfaces and safe parser/resource limits; retain existing Dataset Registry scope, semantic workflow behavior behind an interface, and publisher as-is. Do not yet add unseen dataset registration, change live aliases, or integrate an unreviewed dynamic contract. Prerequisites: Phase 4 owner supplies the authenticated principal and Shared Model Gateway proposal interface; Phase 2/3 owners confirm the current fixed-contract call surface is stable; owner accepts or schedules a clean committed-tree regression baseline. SSRF and parser resource controls should be addressed before exposing arbitrary API/file intake to untrusted users. DI.2 must not silently expand the five-dataset operational scope.

## Evidence index

- Generic intake/publication: `tools/ingestion_run.py`, `tools/adapters/registry.py`, `tools/data_ingestion.py`, `tools/source_mapping.py`, `tools/data_normalization.py`, `tools/data_governance.py`, `tools/ingestion_preflight.py`, `tools/atomic_data_publisher.py`.
- Configured API: `tools/source_engine/{config,runner,checkpoint,raw_reader}.py`, `tools/adapters/{api_adapter,configured_api_adapter}.py`, `docs/universal-api-ingestion-engine-fa.md`.
- UI and legacy path: `tools/persian_ui/{app,data_gateway,datasets,temporary_items,api_hosts,pdf_templates,posting_stage,synthetic_postings}.py`.
- Registry and analysis: `tools/dataset_registry.py`, `tools/datasets/{schema_discovery,data_profiler}.py`, `tools/analytical_access.py`, `tools/relationship_access.py`, `tools/agent/v1_mcp_access.py`.
- Model policy: `tools/ollama_semantic_assist.py`, `tools/semantic_mapping_workflow.py`, `tools/agent/llm_settings.py`, `tools/conversation_gateway.py`, `tools/agent/model_failover.py`, `tools/persian_ui/app.py:build_v1_model_gateway`.
- Historical records: `docs/phase9-source-agnostic-ingestion.md`, `docs/architecture/source-discovery-and-semantic-ingestion-fa.md`, `docs/architecture/nexusops-v1-phase2.md`, `docs/architecture/nexusops-v1-phase3.md`, `docs/architecture/nexusops-v1-phase5-computational-engine.md`, `docs/architecture/nexusops-v1-phase6-retrieval-rag.md`, `docs/architecture/nexusops-v1-phase7a-analysis-foundation.md`, `docs/architecture/nexusops-v1-phase7b-model-evaluation.md`.
- Relevant tests: the 18 paths in the exact command in §10. Existing mock/fake tests are source evidence only, not production acceptance.

## Owner-approved scoped closure — 2026-12-13

The owner accepted the DI.1 architectural audit with the explicit replacement evidence baseline at DI.2 implementation revision `86444e514de71146ff2f26123a412d801112e33f` and verification record `2beab8d3a5a72f39774378a9c9e182997492bdfb`. This is scoped engineering acceptance. It does not retroactively represent the historical DI.1 dirty worktree as a pristine test baseline, supersede the failing exact-commit full suite, or waive any operational release requirement. DI.1 is CLOSED for the approved scope.
