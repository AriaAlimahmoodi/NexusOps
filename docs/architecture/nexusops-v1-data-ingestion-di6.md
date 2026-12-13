# NexusOps V1 — DI.6 controlled review and publication

Status: IN PROGRESS — increment A: gateway artifact-bound review.

## Baseline

DI.5 owner acceptance was reported on Windows using the isolated worktree at
`fcaf6b896e6a762bc9e0d1ff3c87b289615f93fa`: 352 backend tests in 29.86 s,
25 runtime tests in 2.15 s, and 2 frontend tests passed. DI.6 starts from
`9cd921dbb03d632a2a50dfe17bfccdca15244d08`, which includes the independent
Phase 4 diagnostics commit. The owner's dirty checkout is not modified.

## Current audit

- The registered real publisher stages a versioned index and retains old versions,
  but its lock is process-local. Concurrent processes and ambiguous transport
  outcomes need coordinated publication and recovery.
- The authenticated UI gateway stored owner-bound reviews and required explicit
  approval, but accepted an ID alone and kept replay state in memory.
- The synthetic posting stage has an internal content digest; generic real
  records did not expose a comparable approval artifact. Gateway readback occurs
  after publication; pre-switch verification requires separate work.
- Legacy direct publishing paths and specialized publishers must be inventoried
  and included in the appropriate authority boundary before DI.6 acceptance.

## Increments and acceptance gates

| Increment | Work | Acceptance gate |
|---|---|---|
| A | Bind gateway approval to exact reviewed artifact | Stable digest over complete ordered records and publication metadata, explicit digest in owner-bound approval, mismatch rejected before Elasticsearch, frontend invalidation and receipt |
| B | Durable approval intent and idempotency | Immutable target and contract/version binding, authorized reviewer/publisher, durable conditional transitions, exact replay and conflict distinction |
| C | Multi-process coordination and staging | Shared dataset coordination, safe contention, pre-switch contents and mapping verification, no active alias changes on failed pre-verification |
| D | Recovery and retention | Reconcile ambiguous alias swap, verify exact target and receipt, safe rollback/retention with auditable ownership and no automatic destructive cleanup |
| E | Integration and acceptance | All relevant publication entry points accounted for, failure-injection and replay tests, owner acceptance on exact committed revision |

DI.7 remains responsible for unseen contract/registry integration; DI.9 owns
operational end-to-end acceptance.

## Increment A

The contract gateway returns a versioned SHA-256 artifact digest derived from
metadata and every ordered normalized record, without materializing the batch.
The posting path incorporates its actual stage records and posting document
metadata. The publication API requires the exact digest, recomputes it before
creating an Elasticsearch client, and returns it in a successful receipt.
The browser displays and echoes the digest, clears it with owner/review changes,
and requires explicit approval again for each successful review.

This increment is not a durable approval ledger, cross-process publication
coordination, alias recovery or protection against out-of-band mutation during
publication. Those remain later gates. No production data changes or model
calls are needed for the controlled tests.

Controlled local verification (without ELASTICSEARCH_PASSWORD): 49 Python
tests passed in 24.06 seconds across `test_di6_artifact.py` and
`test_persian_data_gateway.py`; both frontend tests passed.
`git diff --check` passed. Owner Windows acceptance and remote publication
of this increment are pending.

## Increment B — durable replay guard

Publication idempotency is now stored in the shared UI SQLite state database
with WAL and FULL synchronous commits. A transaction using `BEGIN IMMEDIATE`
reserves an owner/artifact pair across worker processes. The ledger persists only
a SHA-256 owner key and artifact digest, publication state and receipt.

- A successfully verified publication stores its receipt; an exact retry returns
  that receipt without opening Elasticsearch or calling a publisher again.
- A competing request, or a request after process interruption while state is
  `publishing`, receives conflict and cannot start another write. The state is
  deliberately held for the recovery increment; it is not automatically reset.
- Tests cover process-style ledger restart, owner scoping, exact replay and
  concurrent claims.

Controlled tests after A+B: 52 Python tests passed across the artifact, durable
ledger and Persian gateway suites. Frontend and broader regression verification
remain pending for this increment. Current implementation does not yet expose
an operator recovery/reconciliation action; an interrupted publication needs
the DI.6-D recovery workflow before replay can be enabled safely.
