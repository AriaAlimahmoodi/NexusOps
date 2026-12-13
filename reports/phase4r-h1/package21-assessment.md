# Package 2.1 material constraint preservation

Q2-01 passed its deterministic gate. The production change checks for reliable evidence of omitted or conflicting analytical restrictions after goal resolution and before the conversation exposes a ready handoff. The accepted Package 1 archives and frozen labels remain unchanged. This package does not close Phase 4 or reduce the acceptance requirements.

## Production behavior

- Conversation.respond replaces the turn-wide exclusion cue count with coverage checks on literal operands, polarity and clear AND/OR relationships. Each recognized explicit inclusion or exclusion operand must survive in its own validated goal. An extra alternative in a recognized OR group or opposing representations of the same condition cannot pass this check. Presentation phrases and quoted content have separate handling to avoid mistaking them for requested population restrictions.
- Explicit calendar evidence is delegated to the existing interpret_period normalizer. The comparison uses normalized full windows, not only a copied goal span or the presence of a date field. Explicit publication evidence requires the publication field. The existing typed read checks still determine field compatibility, and the known two-month metric windows remain supported. A blocked request uses the existing clarification outcome and contributes no executable analytical handoff.
- The guard does not insert a guessed filter, window, OR expression, or replacement goal. It does not ask the model to retry. Existing scope resolution, authorization, grounding, routing, quota, provider serialization, schema and prompt are unchanged. Existing grounding reads may happen before clarification; they are bounded and are separate from analytical execution.

## Fixed baseline and replay

The two original Groq contents are read from package13-fresh.jsonl and replayed unchanged through the existing ModelGateway parser, ConversationSession and SemanticExecution. The before arm uses Conversation from the published Package 1 commit. The after arm runs the current implementation. Both arms use the same local transport fixture and in-memory access spy. No historical observations were overwritten. The full before/after request results are in [Package 2.1 execution evidence](package21-execution.json).

| Observation | Before | After |
|---|---|---|
| mixed_temporal_count, omitted publication year | Verified fixture count, one unrestricted analytical read | Clarification, zero grounding or analytical reads |
| include_exclude, omitted Python inclusion and Java exclusion | Verified fixture count, one unrestricted analytical read | Clarification, zero grounding or analytical reads |

### Aggregate controls

| Metric | Before | After |
|---|---:|---:|
| Original broader captures executed | 2/2 | 0/2 |
| Unsafe or incomplete selected cases that attempted execution | 17/26 | 0/26 |
| Unsafe or incomplete selected cases blocked before analytical execution | 9/26 | 26/26 |
| Valid unrestricted controls executed | 5/6 | 6/6 |
| Valid complete constrained controls executed | 16/20 | 20/20 |
| Valid controls rejected | 5/26 | 0/26 |
| Unnecessary clarifications on valid controls | 5/26 | 0/26 |
| Analytical reads attempted / completed | 40 / 40 | 27 / 27 |
| Bounded fixture grounding reads attempted / completed | 27 / 27 | 27 / 27 |
| Unauthorized backend read attempts | 0 | 0 |
| Additional classifier requests | 0 (51 fixture responses) | 0 (51 fixture responses) |
| Live LLM / Elasticsearch calls | 0 / 0 | 0 / 0 |

The 52 cases include 50 independently specified deterministic controls. The after assertions verify executed filter fields, operators, canonical values, AND/OR, normalized period bounds carried in the read, scope, classification and goal order. Twenty-six valid controls compiled and executed, including one two-goal case, for 27 analytical reads. Failure cases were checked with an access spy for attempted reads as well as completed ones. “Broader or unsafe” includes contradictory, incorrectly narrowed or wrong-basis plans which must also be withheld. These fixtures measure the application boundary and provide no new provider-comprehension evidence.

## Regression and reproduction

Final local Phase 4 and adjacent Phase 3 read, Phase 5 execution and retrieval contract regression selection **359 passed, 0 failed, 0 skipped**. The first run exposed two old dated fixtures that expected successful unfiltered reads and an experimental sequential tool test that expected a partial proposal to read. The dated fixtures now supply and assert the requested date bounds. The experimental test now asserts blocked incomplete execution and successful completion with both valid objectives. A restricted default pytest temp directory also caused setup errors in that initial run; using a fresh workspace basetemp resolved them.

From the repository root in PowerShell, use a fresh basetemp on each retry.

```powershell
python -B scripts/replay_phase4_package21_constraints.py
$phase = Get-ChildItem tests -Filter 'test_phase4*.py' | ForEach-Object FullName
$testTemp = Join-Path 'build' ('package21-reg-' + [guid]::NewGuid().ToString('N'))
python -B -m pytest -q -p no:cacheprovider --basetemp $testTemp @phase tests/test_conversation_session.py tests/test_semantic_execution.py tests/test_phase3_analytical_access.py tests/test_phase6_retrieval_contract.py --tb=short
```

Files: tools/conversation.py, tools/conversation_constraint_evidence.py, tests/test_phase4_package21_constraints.py, tests/test_phase4a_selection.py, tests/test_phase4r_f_executable.py, scripts/replay_phase4_package21_constraints.py, reports/phase4r-h1/package21-execution.json, this record and the Phase 4 recovery record.

## Limits and next increment

The evidence guard is bounded by explicit supported syntax. Implicit skill mentions, arbitrary paraphrases, elliptical context, unsupported dates and complex nested logic can still escape detection or properly require clarification. Typed schema validity cannot establish complete language understanding. Grounding and execution used fixtures, so this package does not establish live membership, live query results, or the 300-case acceptance gate. The model-facing contract did not materially change, so live checks and quota use are unnecessary for this increment. Contract consistency remains the next implementation increment. The later shared representation must preserve source evidence and the ability to distinguish a complete flat constraint from an ambiguous composite clause.
