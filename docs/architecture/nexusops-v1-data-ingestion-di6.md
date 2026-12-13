# NexusOps V1 — DI.6 controlled review and publication

Status: IN PROGRESS — increments A through C implemented; owner-system acceptance is required after each published increment.

## Baseline and process

DI.5 owner acceptance passed on the isolated Windows worktree at
`fcaf6b896e6a762bc9e0d1ff3c87b289615f93fa`: 352 backend, 25 runtime and
2 frontend tests. DI.6 development follows the latest `nexusops-v1` history,
including the Phase 4 diagnostics and analytical-constraint correction commits.
The owner's original dirty checkout remains untouched.

Each DI.6 change is delivered as a small revision. Local regression runs first;
the revision is then made available in a clean owner worktree, where its
acceptance tests must pass before the next increment begins.

## Current audit

- The registered real publisher stages a versioned index and retains old
  versions, but its lock is process-local.
- The authenticated UI gateway required explicit approval but originally bound
  approval only to a review token; DI.6-A binds it to the full artifact digest.
- The gateway's prior idempotency set was process-local; DI.6-B introduced a
  durable SQLite ledger with serialized claims and receipts.
- DI.6-C verifies incoming documents against readback from the staging index
  before the stable alias can move.
- Recovery/reconciliation for a process interrupted after alias switch remains
  outstanding. Specialized publishers and all publication entry points need
  coverage before final phase acceptance.

## Increments and acceptance gates

| Increment | Work | Acceptance gate |
|---|---|---|
| A | Bind gateway approval to exact reviewed artifact | Streaming digest over complete ordered records and publication metadata; digest required and recomputed before publication |
| B | Durable idempotency and receipt | SQLite transactional claim across workers; exact replay returns stored receipt; pending/ambiguous state blocks replay |
| C | Verify candidate before alias switch | Staged incoming records are read back in bounded pages and compared exactly; injected mismatch leaves prior alias untouched |
| D | Recovery and retention | Reconcile ambiguous alias switch, verify exact target and receipt, safe rollback/retention with auditable ownership |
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
call. In-progress states remain blocked until the recovery increment can
reconcile them safely.

## DI.6-C — staging readback gate

For real atomic publication, normalized incoming documents and identities are
recorded in a bounded SQLite spool. After refresh and staged-count validation,
the publisher retrieves every incoming document in bounded pages and verifies
identity, backing index and exact source against the approved normalized record.
Only after successful readback and alias-base recheck does it atomically update
the alias. A readback mismatch fails closed and leaves the prior alias in place.
The disk-backed expected record table is closed with the publisher operation.

Controlled local verification on the current revision, without Elasticsearch
credentials: 58 Python tests passed across atomic publisher, artifact,
publication ledger and Persian gateway suites. The changed publisher test
injects corrupted staged content and confirms the existing alias is preserved.
Owner Windows acceptance is pending. No operational data or alias was changed.

## Remaining boundaries

The SQLite ledger currently blocks interrupted publications; it does not yet
reconcile a lost acknowledgement after a completed alias switch. Cross-host
SQLite sharing is not a distributed database guarantee. Recovery, retention and
specialized publisher coverage remain DI.6-D/E gates. Production E2E remains
DI.9.
