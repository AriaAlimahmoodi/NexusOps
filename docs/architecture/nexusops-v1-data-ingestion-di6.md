# NexusOps V1 — DI.6 controlled review and publication

Status: IN PROGRESS — increments A through D implemented; owner-system acceptance is required after each published increment.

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
| E | Integration and acceptance | All relevant publishers and failure paths accounted for; real owner-system tests after each published change; final owner acceptance |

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

## Controlled verification

The current local revision passed Python compilation and 59 tests across the
publication ledger, atomic publisher, Persian gateway and artifact suites, with
no Elasticsearch credentials. Tests cover ledger intent persistence across
restart and staged corruption blocking the alias switch. Owner-system acceptance
is pending for this revision; no operational alias or data was changed.
