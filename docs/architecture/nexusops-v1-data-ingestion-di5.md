# NexusOps V1 — DI.5 validation, quality and provenance

Status: IN PROGRESS — DI.5-A scoped verification passed; DI.5-B implementation pending verification.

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
