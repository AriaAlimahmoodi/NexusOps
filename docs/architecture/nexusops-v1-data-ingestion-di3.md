# NexusOps V1 Data Intake — DI.3 automatic physical schema discovery

Status: implementation increment; scoped core tests passed; full application regression and final acceptance pending.

DI.3 extends the existing read-only source discovery and compatibility modules. It does not replace the historical profile used by preflight and semantic mapping. No new dataset registry, model, publication path, credentials or Elasticsearch operation is introduced. Existing known-contract review/publish behavior remains in force; previously unseen data may be acquired and structurally profiled but is not automatically registered or published.

- `discover_record_schema` streams mappings, preserves native physical types, describes nested fields and array item paths without dotted-name ambiguity, counts observations, row presence/missingness, nulls and blank strings, and marks incompatible mixed types. Root-record presence and nested occurrences are counted separately. Text hints are lexical candidates only and never change native string types.
- Results contain no raw value samples. Explicit field (1024), depth (32), per-row node (100,000) and field-name UTF-8 byte (1024) budgets bound discovery metadata. Truncation/unsupported values produce a partial schema with diagnostics; these limits are not source-size restrictions or hard process resource guarantees.
- `discover_source_schema` reuses the existing SourceAdapterRegistry and includes the receipt status and fingerprint. `propose_schema_contracts` compares exact physical names/types against existing registry profiles, exposes missing and unmatched fields and type-review needs, and emits unselected existing-contract candidates or a new-contract proposal. No registration, write, relationship, semantic mapping or authorization is conferred.
- Authenticated Data Gateway file/API paths profile the existing replayable spool and expose the same structural proposal to the UI without a second source download or file copy. PDF schema describes extracted template records, not arbitrary document content. Existing fixed inference remains a compatibility gate until later reviewed semantic/dynamic registry changes; new proposals never change approval or publication decisions.

## Verification

On a scratch source-only copy of the published baseline:

```
PYTHONPATH=/tmp/nexusops-di3-source:/tmp/nexusops-di2-source python -m unittest discover -s tests -p test_di3_schema_discovery.py -v
python -m py_compile tools/source_discovery.py tools/source_compatibility.py tools/persian_ui/data_gateway.py tools/persian_ui/app.py tests/test_persian_data_gateway.py
node --check tools/persian_ui/static/app.js
```

8 tests passed. They cover nested path collisions, arrays, type conflicts, null/missing counts, late fields, bounded discovery, 20,000 streamed records, three subject domains, known/unseen/partial candidates with controlled profiles, and actual file-adapter receipt integrity. No live network or Elasticsearch was used. The additional authenticated gateway integration test asserts unseen nested schema discovery and no Elasticsearch access/publication. Full project pytest/ASGI and real registry integration cannot run here because the scratch environment lacks the full checkout and client/test dependencies. No separate service or environment was introduced. No model call is part of DI.3.

Next: after scope verification, DI.4 integrates reviewed semantic mapping and deterministic normalization through the approved shared model gateway. DI.5–DI.9 retain their obligations; no new data has been published to Elasticsearch.

## Scoped project-environment acceptance evidence — 2026-12-13

The owner imported the exact commit `15f617388a48ad86d67ea04ff2ff9365977eb7b8` using a verified Git bundle and fast-forward. The operator reported 107 passed, 0 failed, 0 skipped across DI.3 schema discovery, historical source discovery/compatibility, acquisition and Data Gateway tests (15.57 seconds); 2 passed, 0 failed Node frontend tests including authenticated ASGI upload. These are project-worktree results, not an exact clean-tree CI run. DI.3 scoped application verification passes; DI.4 development begins. Operational publication and full release obligations remain open.
