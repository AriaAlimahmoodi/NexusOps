# Package 2.2 semantic contract consistency

Passed the Package 2.2 gate. The operation table in tools/conversation_gateway.py is the source of the operation-specific slot guide, conditional restrictions and legacy intent derivation. The parser validates against the same canonical Draft 2020-12 schema using jsonschema already present in the production lock. The resolver still owns grounding, literal evidence, scope, authorization and readiness. No Phase 2.3 ranking correction or production deployment is included.

## Common contract and provider projection

The logical goal is one flat JSON object, with required operation, dataset, scope and goal_span. Common optional source and scope/classification evidence are retained. The non-strict wire object advertises operation-conditional allowed names via allOf, if and then/propertyNames and the retrieve bound of 100 via then/properties. It does not use a nested oneOf. The application rejects incompatible slots even if a provider does not enforce the conditionals during generation.

The prompt names fields as the canonical projection and uses the table-generated operation guide. Removed the unsupported output_fields alternative and duplicate property/limit prose. Required envelope keys are dialogue_acts, goals and reply. Empty dialogue and goal arrays are accepted, a reply may be explicitly null, and optional goal slots are omitted in the standard wire form. A limit without limit_span may still be verified from one literal numeral by the existing resolver. The span cannot stand alone, and date_field and date_span must appear together. Calendar field selections come from registered date fields that are filterable. No arbitrary default is inserted.

Groq Strict opt-in uses the existing closed, required-nullable wire conversion. It omits conditional/dependent keywords from the strict transport projection and instructs the model to set unused slots to null. The parser removes nullable placeholders and validates both the strict wire shape and the common non-null canonical proposal. Non-null incompatible slots, a null required value and a missing strict transport slot are rejected. The mock control preserves empty filters and a limit of 1. Strict live adoption remains in Package 2.4. The provider specifications document the [Groq distinction between best effort and Strict](https://console.groq.com/docs/structured-outputs) and [Ollama native schema transport](https://docs.ollama.com/capabilities/structured-outputs).

Protected-field rejection still produces an unauthorized turn with no execution or retry. It is not a schema-based grant of access. The resolver retains its independent protected-field and authorization decisions.

## Operation compatibility

All nine current proposals passed independent positive structural controls on both Ollama and Groq best-effort representations. This matrix describes proposal compatibility, not execution support.

| Operation | Operation-specific slots beyond common keys | Result |
|---|---|---|
| count | filters, logic, date_field, date_span, format, contextual continuation | Valid time/format retained; fields rejected on wire and in parser |
| select | fields, filters, logic, date_field, date_span, sort, order, limit, limit_span, format | Explicit projection/controls accepted; output_fields rejected |
| retrieve | filters, logic, limit, limit_span | 100 accepted; 101 rejected |
| group | keys, filters, logic, date_field, date_span, sort, order, limit, limit_span, rank_by, format | Date pair and grouping keys accepted |
| rank | same as group | Structure accepted; the known resolver pairing defect remains for Package 2.3 |
| metric | metric, filters, logic, date_field, date_span | Registered indicator accepted; relationship slot rejected |
| relationship | relationship, filters, logic | Registered connection accepted |
| compare | relationship, filters, logic | Registered endpoint comparison accepted at the proposal boundary |
| forecast | date_field, date_span | Temporal proposal accepted; current downstream deferral remains |

## Measurements and replay

Measured with identical “Count postings.” text and the actual json.dumps request serializer. Counts refer to schema occurrences, so the new discriminator tests and conditional whitelist values count even though no goal slot was added. The operation-specific authoring tables in the gateway went from two (branch fields and legacy intents, plus separate prompt prose) to one. The resolver compatibility table remains for Package 2.3.

| Provider form | Prompt bytes before → after | Schema bytes | Request bytes | Property occurrences | Enum value occurrences |
|---|---:|---:|---:|---:|---:|
| Ollama native | 17,364 → 15,911 | 11,789 → 15,018 | 30,786 → 32,518 | 29 → 39 | 535 → 674 |
| Groq best effort | 17,364 → 15,911 | 11,789 → 15,018 | 30,865 → 32,597 | 29 → 39 | 535 → 674 |
| Groq Strict, offline | 17,364 → 15,975 | 12,201 → 12,427 | 31,276 → 30,069 | 29 → 29 | 543 → 557 |

Distinct goal slots stayed at 22 in the non-contextual sample. The standard request is larger because it now carries enforceable operation constraints. Byte measurements are not token estimates.

| Evidence | Before | After |
|---|---:|---:|
| Historical parser dispositions reproduced | 48/48 | 48/48 |
| Archived incompatible proposals accepted by the wire schema but rejected by the parser | 27/48 | 0/48 |
| Historical meaning-correct but structurally incompatible proposals advertised as valid | 4 | 0 |
| New independent valid operation controls accepted by parser | 9/9 | 9/9 |
| Valid operation controls accepted by schema | 6/9 | 9/9 |
| New invalid controls accepted by parser | 10/17 | 0/17 |
| Invalid controls accepted despite violating the then-current schema | 8/17 | 0/17 |
| Valid fields lost in accepted archived goal conversion | 0 | 0 observed |

The four historical proposals with technically incompatible metadata still fail unchanged. They are now explicitly invalid in the advertised contract. Accepting them by silently discarding user fields would risk losing a projection or constraint. The compatible positive controls pass. Archived per-arm parser accepts remain Ollama baseline 8/12, candidate 0/12, candidate v2 1/12 and fresh Groq 12/12. The 36 historical rows still lack raw dialogue/reply evidence, so those rows use the same neutral carrier as Package 1.4. The replay makes no claim of improved model comprehension. [Detailed offline evidence](package22-contract.json).

## Execution and live verification

Package 2.1 replay reproduced both captured broader-read blocks, all 26 supported controls executed, all 24 unsafe controls were blocked, and no unauthorized analytical read was attempted. The governing prior artifact remains package21-execution.json. The focused structural suite passed 59 checks. The broader Phase 4, conversation session, SemanticExecution, Phase 3 analytical access, and retrieval-contract selection passed 418, zero failed or skipped.

One authorized synthetic count classification per provider used an isolated process in the existing UI container, the checkout gateway source, and the existing V1 factory. Groq used the hybrid primary with the shared checkpoint. Ollama ran the configured fallback leg directly to verify compatibility independently of failover. Both returned HTTP 200 with the approved model identity and an accepted count proposal. Groq reported 3,440 input tokens, Ollama 3,447. There is no matched before token sample for this exact input. This verifies request compatibility and one valid response for each standard path. It does not establish that either provider decoder enforces every conditional, end-to-end UI activation, strict-mode live compatibility, or final Phase 4 acceptance. No live data queries ran. [Live smoke evidence](package22-live.json).

## PowerShell reproduction

Run offline evidence and tests from the repository root. Choose a fresh basetemp per run.

```powershell
python -B scripts/replay_phase4_package22_contract.py
$phase = Get-ChildItem tests -Filter 'test_phase4*.py' | ForEach-Object FullName
$testTemp = Join-Path build ('package22-' + [guid]::NewGuid().ToString('N'))
python -B -m pytest -q -p no:cacheprovider --basetemp $testTemp @phase tests/test_conversation_session.py tests/test_semantic_execution.py tests/test_phase3_analytical_access.py tests/test_phase6_retrieval_contract.py
```

The authorized smoke, when required, uses the installed UI container configuration and checkpoint. This command reruns both calls subject to quota, so it is not part of offline verification.

```powershell
$src = [Convert]::ToBase64String([IO.File]::ReadAllBytes((Resolve-Path 'tools/conversation_gateway.py')))
$probe = Get-Content -Raw -LiteralPath 'scripts/smoke_phase4_package22_contract.py'
('SOURCE = ' + "'" + $src + "'" + [Environment]::NewLine + $probe) | docker exec -i nexusops-local-ui-1 python -B -
```

Next increment: correct ranking intent/operation handoff while preserving the verified proposal and Package 2.1 execution guards. Existing frozen labels, thresholds and full A–N requirements remain binding.
