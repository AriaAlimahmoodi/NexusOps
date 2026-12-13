# NexusOps V1 — DI.5 validation, quality and provenance

Status: IN PROGRESS — DI.5-A through C scoped owner regression passed; DI.5-D implementation pending project verification.

DI.4 live primary-provider evidence is recorded at 3adbfeba5de1527189561358ca21e3edfa92260a. The scope for DI.5 is existing registered contracts, with no new registry or operational mutation.

## Initial source observations

- `tools/ingestion_preflight.py` already has a one-pass real-record audit with manifest checks, normalization, batch consistency, duplicate identities and bounded issue samples. Its identity set grows in memory and concatenates key components with a delimiter, allowing ambiguity between different composite keys.
- `tools/data_normalization.py` already enforces types, numeric ranges, required fields and real provenance. Input-only fields are intentionally projected out; this is not a general schema-approval mechanism. Object/nested values require separate review of their registered shape. Real classification is currently the only supported marker for this normalizer.
- `tools/persian_ui/data_gateway.py` independently validates projected fields, required fields, identities via SQLite, classification, and reference checks. Generic UI projection can set batch/classification/provenance defaults, so consistency with the explicit preflight contract needs review. The specialized synthetic academic and posting paths have separate contract restrictions and must retain their existing publication boundaries.

## Work and acceptance gates

1. Inventory every registered-contract validation entry point and the exact manifest/provenance rules, including specialized synthetic contracts.
2. Reuse deterministic validation for real/synthetic classification and manifest/record batch consistency, with explicit rejection of invalid or contradictory metadata.
3. Verify identity/grain requirements and duplicate/conflict handling, using collision-free identities and bounded storage; preserve publisher identity compatibility.
4. Validate registered schema types and permitted shape, required fields, numeric/domain quality and reference integrity. Keep unsupported source columns subject to explicit reviewed projection rather than automatically extending the mapping.
5. Unify the review/preflight decision and bounded diagnostics across supported entry points. Invalid batches must not become publishable; existing owner, explicit approval and downstream publisher boundaries remain in force.
6. Verify with controlled positive and negative fixtures and existing ingestion regression tests on a recorded revision. No operational Elasticsearch write or live model call is required for this stage.

DI.6 remains separate: artifact digest approval, publication coordination, replay, recovery and alias verification. DI.7 owns unseen contract registration and authorized analytical availability.


## DI.5-A — deterministic rejection and identity alignment

- Generic registered UI review rejects explicit unrecognized/contradictory source classification (including non-string values), mapped classification conflicts, and raw/mapped batch conflicts before the selected metadata can overwrite them.
- Generic UI review requires scalar nonempty document identity components and uses the existing publisher's exact composite document ID for duplicate detection, including legacy delimiter collisions. No persisted identity encoding changes; a collision-free migration remains a separate compatibility decision.
- Streaming preflight uses temporary SQLite uniqueness instead of an unbounded in-memory identity set; closes on iteration failure. This is not a host-wide disk quota.
- Normalization rejects empty required keyword arrays.
- Added controlled regression cases for metadata conflicts and nonadjacent duplicates. Scoped project test execution is pending in the owner environment. DI.5 remains IN PROGRESS; specialized synthetic contracts, unified diagnostics and reference checks require further work.


## DI.5-A owner evidence

At `bb023708c48899e2a54ee1d6f7ffb28c456eaf17`, the owner reported 93 passed in 14.82 seconds across the six requested preflight, normalization, governance, real ingestion, atomic publication and Persian gateway test files. This is scoped verification, not full release acceptance.

## DI.5-B — classification and provenance consistency

- Read-only provenance audits reject explicitly contradictory classification and malformed non-object records for both real and synthetic scopes. Legacy rows without explicit classification retain the existing audit-scope behavior; this is not proof of provenance.
- Dedicated posting staging keeps the first collection batch and a mixed-batch flag without storing an unbounded set. Gateway review requires the requested batch to match every posting. The existing legacy review interface retains its multi-batch semantics.
- Academic2 review rejects conflicting raw classification/batch even when a different source column maps into that field, rejects duplicate mapping destinations and non-scalar required metadata/identity, and releases failed record spools. Generic academic2 publication remains blocked.
- Controlled tests cover these cases. Full verification is pending in the owner environment. No operational write, model request, alias or identity migration was performed. Source authenticity beyond metadata validity and full unified provenance/quality policy remain open.


## DI.5-B owner evidence

The owner reported **113 passed in 25.37 seconds** after the requested merge/stash procedure. The preceding 104-pass run was on DI.5-A because the merge had aborted. The 113-pass output did not repeat HEAD or worktree status, so it is operator-reported scoped regression evidence, not an independently verified clean committed-tree baseline. Local governance-test modifications were previously reported.

## DI.5-C — field quality and registered structure

- Real normalization and academic2 mapped review use a schema-aware field validator. Registered object child fields are recursively normalized; unknown child names, wrong child types and non-object values are rejected. Existing top-level projection remains intentional. No arbitrary or newly inferred schema is registered.
- Numeric fields reject unsupported input types and values outside float/half-float storage range, in addition to finite and registered numeric domain checks. Integer exactness is preserved.
- Keyword values and each keyword-array element must be valid UTF-8 and fit the 32,766-byte Lucene term limit. Text fields are checked for Unicode validity without imposing the keyword term limit. Provenance keyword metadata is checked before publication. This is an individual field limit, distinct from the inclusive 0–500 MiB source policy and parser limits.
- Added regression cases for registered nested property validation, Unicode and byte boundaries, and floating-point storage bounds. Existing specialized posting and synthetic generator contracts remain separate. This does not establish all dataset-specific semantic domains, referential integrity, or scaled-float mapping behavior. No operational writes or model calls.

Controlled local verification: all 14 functions in `tests/test_data_normalization.py` executed directly with the exact registered dataset modules, governance module and mapping fixture; all passed. Pytest was unavailable in this executor. Python compilation of the three changed Python files passed. Full UI and ingestion regression execution remains pending.


## DI.5-C owner evidence

At `f2e1c2efc1bea0e762be4151eabee15add1ea639` the owner reported 117 passed in 26.40 seconds across the seven requested files. This is scoped evidence, not full release verification; no clean worktree assertion was provided.

## DI.5-D — national course reference gate

- Shared read-only reference module checks the exact (program_id, course_id) pairs against the registered national real catalog using keyed filter aggregations. This avoids false failures from truncating search hits at 10,000 when multiple catalog batches contain the same membership.
- Processing is bounded to 200 records per request and 100 issue samples by default. Missing references are counted per incoming record across the whole stream, including repeated pairs. Partial, timed-out and malformed aggregation responses fail closed.
- The authenticated gateway uses this report during review and repeats the reference check before invoking publication. If a referenced course is no longer available, no publisher call occurs and the user must repeat review. Failed review spool resources are released.
- This is the existing national curriculum intake scope only: generic CLI ingestion has historically supported other curricula and is not silently forced onto the national catalog. Wider relationship rules, catalog change atomicity and unseen schemas remain for DI.6/DI.7 or their designated owners. No operational data change or model call.

Controlled local verification: all three reference test functions passed by direct execution with the actual Registry and dataset modules; five changed Python files compiled. The authenticated stale-reference ASGI test and full scoped regression require Pytest in the owner environment.
