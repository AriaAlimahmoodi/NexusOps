# NexusOps V1 — DI.6 controlled review and publication

Status: CLOSED — increments A through G passed their scoped acceptance gates on the owner's Windows worktree. Live production Elasticsearch/n8n end-to-end acceptance remains in DI.9.

## Baseline and process

DI.5 owner acceptance passed on the isolated Windows worktree at
`fcaf6b896e6a762bc9e0d1ff3c87b289615f93fa`: 352 backend, 25 runtime and
2 frontend tests. DI.6 development follows the latest `nexusops-v1` history,
including Phase 4 diagnostics and analytical-constraint corrections. The
owner's original dirty checkout remains untouched.

Each DI.6 change is delivered as a small revision. Local regression runs first;
the revision is then made available in a clean owner worktree, where its
acceptance tests must pass before the next increment begins.

## Increments and acceptance gates

| Increment | Work | Acceptance gate |
|---|---|---|
| A | Bind gateway approval to exact reviewed artifact | Streaming digest over complete ordered records and publication metadata; digest required and recomputed before publication |
| B | Durable idempotency and receipt | SQLite transactional claim across workers; exact replay returns stored receipt; pending/ambiguous state blocks replay |
| C | Verify candidate before alias switch | Staged incoming records read back in bounded pages and compared exactly; injected mismatch leaves prior alias untouched |
| D | Reconcile an uncertain alias switch | Persist candidate intent before switching; owner-authenticated recovery checks alias target and full staged count before completing a receipt |
| E | Bind legacy review and publication to approval | `/api/review` returns a content digest; `/api/publish` recomputes it and uses a durable review-specific idempotency key and receipt |
| F | Reconcile uncertain legacy writes | Persist candidate intent before the legacy write; owner-authenticated `/api/publish/recover` verifies the active alias/count or stored document digest before completing a receipt |
| G | Integration and acceptance | All UI publishers and ambiguous-ack recovery paths covered; every published code increment passed the focused owner-system test set |

DI.7 remains responsible for unseen contract/registry integration; DI.9 owns
full operational end-to-end acceptance.

## DI.6-A — artifact-bound approval

The gateway returns a versioned SHA-256 digest derived from review metadata and
every ordered normalized record without loading the complete batch into memory.
Synthetic posting reviews include their stage records and publication metadata.
The API requires the digest, recomputes it before opening Elasticsearch, and
returns it in the receipt. The browser displays and echoes the digest and clears
it with review or owner changes.

## DI.6-B — durable idempotency

Publication idempotency is stored in the shared UI SQLite database with WAL and
FULL synchronous commits. A transaction using `BEGIN IMMEDIATE` reserves an
owner/artifact pair across worker processes. The ledger persists only a hashed
owner key, artifact digest, publication state and receipt. Exact retries after
successful verification return the original receipt without another publisher
call. In-progress states remain blocked until recovery reconciles them safely.

## DI.6-C — staging readback gate

For real atomic publication, normalized incoming documents and identities are
recorded in a bounded SQLite spool. After refresh and staged-count validation,
the publisher retrieves every incoming document in bounded pages and verifies
identity, backing index and exact source against the approved normalized record.
Only after successful readback and alias-base recheck does it atomically update
the alias. A readback mismatch fails closed and leaves the prior alias in place.

## DI.6-D — uncertain-switch recovery

Immediately before the alias operation, the publisher records the dataset,
alias, prior backing index, candidate backing index, total staged count and
incoming record count in the durable publication ledger. If the process loses
the alias response, the owner-authenticated `/api/gateway/recover` operation
reads the stored intent and checks that the alias points to the exact candidate
and that its count matches the recorded staged total. Only then does it mark
the ledger published and store a recovery receipt. Other observed states remain
blocked for manual reconciliation; the recovery route never changes aliases or
deletes indices.

This recovers the ambiguous acknowledgement case when the alias switch and
pre-switch exact readback completed. It does not repair out-of-band edits to the
candidate, recover a process stopped before a candidate intent was recorded, or
provide cross-host coordination through SQLite. Those limits stay explicit.

## DI.6-E — legacy approval and replay protection

The legacy `/api/review` response now includes a SHA-256 digest over the dataset
identity, publication metadata, mapping, generation and ordered records. The
legacy `/api/publish` endpoint recomputes that digest and rejects a mismatch
before opening Elasticsearch. Its durable ledger key also includes the review
ID, so replaying the same approval returns its stored receipt while a separate
stale review of identical content still reaches the generation check.

## DI.6-F — uncertain legacy-write recovery

Legacy publishing persists a candidate intent before committing a document or
switching the synthetic-postings alias. The owner-authenticated
`/api/publish/recover` endpoint is read-only against Elasticsearch: for
synthetic postings it requires the alias to point to the recorded candidate
and verifies the staged count; for ordinary legacy datasets it reloads the
stored document and recomputes its approval digest. It completes the ledger
only when the persisted write matches the approval. It does not retry writes,
change aliases, or resolve cases where no candidate intent was recorded.

## Controlled verification

DI.6-E was published as `2a4910c2c31e5b6dfb50ed34c46f31fa5e313261` and passed
66 Python tests plus 2 frontend tests in the owner's Windows worktree.

DI.6-F was published as `a000e95dc43b636399f929866be046b2a9cf747d` and passed
68 Python tests plus 2 frontend tests in the owner's Windows worktree. The
suite exercises both legacy recovery branches and exact replay behavior.

The focused acceptance tests simulate lost acknowledgements and recovery
verification; they do not claim a live Elasticsearch/n8n publication. No
operational alias or data was changed by these tests. This boundary is
intentional: DI.9 owns full live end-to-end release acceptance, while DI.7 owns
remaining contract/registry integration.
