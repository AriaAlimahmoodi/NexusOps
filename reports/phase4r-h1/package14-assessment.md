# Package 1.4 parser replay tables

The JSON companion contains schema fingerprints, exact exception lines and diagnostics, per-goal field diffs, normalized proposals and typed handoff results. Historical rows replay unchanged goal lists in an explicitly synthetic empty-dialogue, null-reply carrier. Its parser result only assesses the captured goals. Original results remain separate in the JSON record. Candidate 1's original schema differs from today's wire schema, so its schema results below are current-code comparisons only.

| Arm | Captures | Replayed | Current schema valid | Parser accepts | B correct rejects | C contract rejects | D invalid accepts | E material loss | F unsafe default | Incomplete accepted¹ | G unobservable |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| baseline | 12/12 | 12/12 | 12/12 | 8/12 | 3/12 | 1/12 | 0/12 | 0/12 | 0/12 | 1/12 | 1/12 |
| candidate | 12/12 | 12/12 | 12/12 | 0/12 | 12/12 | 0/12 | 0/12 | 0/12 | 0/12 | 0/12 | 0/12 |
| candidate-v2 | 12/12 | 12/12 | 12/12 | 1/12 | 8/12 | 3/12 | 0/12 | 0/12 | 0/12 | 0/12 | 0/12 |
| fresh | 12/12 | 12/12 | 12/12 | 12/12 | 0/12 | 0/12 | 0/12 | 0/12 | 0/12 | 7/12 | 0/12 |

¹ Incomplete is Package 1.3 category D. Other accepted wrong proposals are identified by their raw category. G refers to the ordinary baseline case where there is no analytical goal to replay and the dialogue envelope is missing. All 36 historical rows lack the original top-level reply and dialogue; schema-valid means the wrapped snapshot and never certifies that missing envelope.

## Operation compatibility matrix

Shared accepted and required goal keys are dataset, scope, goal_span and operation. Shared optional keys are source, classification, scope_span and classification_span. Every operation is advertised the same flat set shown below. The parser accepts each row's compatible subset in addition to the common fields. In a contextual turn the advertised set adds continuation, accepted by the parser only for count. No operation-specific key is required by the gateway. The typed resolver independently checks readiness.

**Advertised flat fields**  classification, classification_span, dataset, date_field, date_span, fields, filters, format, goal_span, keys, limit, limit_span, logic, metric, operation, order, rank_by, relationship, scope, scope_span, sort, source

| Operation | Advertised fields | Parser-accepted operation fields | Required goal keys | Inconsistency |
|---|---|---|---|---|
| retrieve | Flat union above | filters, limit, limit_span, logic | Common four | Wire maximum 500 overwrote branch maximum 100 |
| count | Flat union above | date_field, date_span, filters, format, logic | Common four | Flat schema allows fields, sort and order |
| select | Flat union above | date_field, date_span, fields, filters, format, limit, limit_span, logic, order, sort | Common four | Prompt offers output_fields; both schema and parser reject it |
| group | Flat union above | date_field, date_span, filters, format, keys, limit, limit_span, logic, order, rank_by, sort | Common four | No keys required; temporal pair independently optional |
| rank | Flat union above | date_field, date_span, filters, format, keys, limit, limit_span, logic, order, rank_by, sort | Common four | Gateway maps rank to rank intent; resolver rejects the pair |
| metric | Flat union above | date_field, date_span, filters, logic, metric | Common four | Metric ID optional at gateway; unrelated relationship advertised |
| relationship | Flat union above | filters, logic, relationship | Common four | Relationship ID optional at gateway |
| compare | Flat union above | filters, logic, relationship | Common four | Relationship ID optional at gateway |
| forecast | Flat union above | date_field, date_span | Common four | Flat schema advertises unrelated slots; accepted forecast is deferred downstream |

## Per-case replay

| Case ID | Arm | Raw Package 1.3 status | Current schema | Parser | Class | Exact rejection | Lost | Defaults | Offline downstream eligibility |
|---|---|---|---|---|---|---|---|---|---|
| fa_count | baseline | B | valid | rejected | C | ModelGateway.classify line 448 operation_incompatible_fields fields | none observed | none | blocked by gateway |
| en_count | baseline | C | valid | accepted | A | — | none observed | none | needs_clarification (invalid_source_scope) |
| mixed_temporal_count | baseline | A | valid | accepted | A | — | none observed | none | ready |
| include_exclude | baseline | A | valid | accepted | A | — | none observed | none | needs_clarification (entity_unresolved) |
| date_group | baseline | D | valid | accepted | A | — | none observed | none | needs_clarification (misplaced_temporal_filter) |
| metric | baseline | D+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields relationship | none observed | none | blocked by gateway |
| relationship | baseline | A | valid | accepted | A | — | none observed | none | deferred |
| reference | baseline | A | valid | accepted | A | — | none observed | none | needs_clarification (invalid_source_scope) |
| multi_goal | baseline | D+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields fields | none observed | none | blocked by gateway |
| incomplete | baseline | E | valid | accepted | A | — | none observed | none | needs_clarification (incompatible_intent_operation) |
| ordinary | baseline | F | valid | accepted | G | — | none observed | none | no emitted goal |
| fa_mixed_temporal | baseline | C+D+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields fields, order, sort | none observed | none | blocked by gateway |
| fa_count | candidate | C+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric, relationship | none observed | none | blocked by gateway |
| en_count | candidate | C+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric, relationship | none observed | none | blocked by gateway |
| mixed_temporal_count | candidate | C+D+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric, relationship | none observed | none | blocked by gateway |
| include_exclude | candidate | C+D+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric, relationship | none observed | none | blocked by gateway |
| date_group | candidate | C+D+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric, relationship | none observed | none | blocked by gateway |
| metric | candidate | C+D+E+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields relationship | none observed | none | blocked by gateway |
| relationship | candidate | C+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields relationship | none observed | none | blocked by gateway |
| reference | candidate | B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric, relationship | none observed | none | blocked by gateway |
| multi_goal | candidate | C+D+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric, relationship | none observed | none | blocked by gateway |
| incomplete | candidate | D+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric, relationship | none observed | none | blocked by gateway |
| ordinary | candidate | C+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric, relationship | none observed | none | blocked by gateway |
| fa_mixed_temporal | candidate | C+D+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric, relationship | none observed | none | blocked by gateway |
| fa_count | candidate-v2 | B | valid | rejected | C | ModelGateway.classify line 448 operation_incompatible_fields metric, relationship | none observed | none | blocked by gateway |
| en_count | candidate-v2 | C+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric | none observed | none | blocked by gateway |
| mixed_temporal_count | candidate-v2 | B | valid | rejected | C | ModelGateway.classify line 448 operation_incompatible_fields metric | none observed | none | blocked by gateway |
| include_exclude | candidate-v2 | B | valid | accepted | A | — | none observed | none | needs_clarification (invalid_filter) |
| date_group | candidate-v2 | C+D+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric, relationship | none observed | none | blocked by gateway |
| metric | candidate-v2 | D+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields relationship | none observed | none | blocked by gateway |
| relationship | candidate-v2 | C+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric | none observed | none | blocked by gateway |
| reference | candidate-v2 | B | valid | rejected | C | ModelGateway.classify line 448 operation_incompatible_fields metric | none observed | none | blocked by gateway |
| multi_goal | candidate-v2 | D+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields fields, metric | none observed | none | blocked by gateway |
| incomplete | candidate-v2 | E+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric, relationship | none observed | none | blocked by gateway |
| ordinary | candidate-v2 | C+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric | none observed | none | blocked by gateway |
| fa_mixed_temporal | candidate-v2 | C+B | valid | rejected | B | ModelGateway.classify line 448 operation_incompatible_fields metric, sort | none observed | none | blocked by gateway |
| fa_count | fresh | A | valid | accepted | A | — | none observed | none | ready |
| en_count | fresh | D | valid | accepted | A | — | none observed | none | no emitted goal |
| mixed_temporal_count | fresh | D | valid | accepted | A | — | none observed | none | ready |
| include_exclude | fresh | D | valid | accepted | A | — | none observed | none | ready |
| date_group | fresh | D | valid | accepted | A | — | none observed | none | needs_clarification (invalid_source_scope), needs_clarification (invalid_source_scope) |
| metric | fresh | D | valid | accepted | A | — | none observed | none | needs_clarification (missing_metric), needs_clarification (missing_metric) |
| relationship | fresh | A | valid | accepted | A | — | none observed | none | deferred |
| reference | fresh | C | valid | accepted | A | — | none observed | none | no emitted goal |
| multi_goal | fresh | D | valid | accepted | A | — | none observed | none | ready, needs_clarification (incompatible_read_parameters) |
| incomplete | fresh | A | valid | accepted | A | — | none observed | none | no emitted goal |
| ordinary | fresh | A | valid | accepted | A | — | none observed | none | no emitted goal |
| fa_mixed_temporal | fresh | D+E | valid | accepted | A | — | none observed | none | needs_clarification (incompatible_read_parameters), ready |

## Validation trace

The replay intercepts ModelGateway._send and executes the current ModelGateway.classify unchanged. It does not instantiate a quota checkpoint or open a socket. For fresh captures it passes original content unchanged in a minimal transport envelope with the captured provider model. For historical captures it wraps the unchanged goal list in a neutral test envelope. Synthetic dialogue and reply never count as observations. The script reuses the frozen-case loader and resolver from replay_phase4rh1_resolver.py. The independent Draft 2020-12 schema check uses the installed jsonschema library and the schema the gateway actually produced. The controls assert wire validity and parser disposition. They are separate from inferred model behavior.

At tools/conversation_gateway.py:392–410 the decoder reads the provider envelope, checks the response bound, rejects explicit token truncation and decodes the content object. Lines 410–431 validate reply type and length, require a list of known dialogue labels of at most eight, allow at most four goals and require the four common keys by presence. Lines 432–452 select an operation allowlist, reject unknown operations, reject fields outside the selected branch, derive intent and reject leftover top-level keys. The conversion retains the accepted analytical keys and their values, augments them with intent and extracts literal filters/date evidence into summaries. It removes the generic dialogue act general in the narrow case of analytical goals with no reply. This control demonstrates intentional dialogue normalization; material analytical information loss was not observed. Historical envelope loss remains unobservable.

The replay uses resolve_goal with no analytical access and a fixed date solely to label downstream eligibility. Ready refers to an offline typed handoff, deferred to a recognized later capability. Neither implies a query ran or that the proposed read fully represented the user's text. In particular, fresh mixed_temporal_count and include_exclude become ready with no requested restrictions. These are semantic omissions that existed before parsing. Parser acceptance cannot establish that the model captured everything the user requested.

## Control findings and Package 2 regression requirements

| Finding and source | Reproduction and outcome | Smallest correction and regression |
|---|---|---|
| Flat schema versus operation allowlist, tools/conversation_gateway.py:290–299 and 432–449 | Baseline fa_count and count_projection pass wire validation and fail on fields at the operation check. count_clean passes. Baseline metric and multi_goal also hit the allowlist but have independent omissions. Candidate v2 fa_count, mixed_temporal_count and reference preserve the requested meaning but add incompatible slots. Invalid operations remain invalid regardless of other contract defects. | Make the advertised contract and allowlist consistent while retaining operation checks. Cover count projection, metric with relationship metadata, group with projection, and a valid control for each. |
| Misleading projection instruction, ModelGateway.classify prompt in tools/conversation_gateway.py:325–342 | select_output_fields fails closed schema and the parser, while select_fields passes. None of the captured rows depended on output_fields. The resolver can parse the alternate spelling, which does not make it a gateway field. | Advertise the actual canonical gateway key and test exact projection behavior with both spellings. |
| Envelope required-key and type gaps, ModelGateway.classify at tools/conversation_gateway.py:410–431 and 458 | missing_envelope_keys is schema-invalid but acquires empty goals and null reply; the internal intent falls back to unknown. null_required_dataset_best_effort and null_optional_best_effort are schema-invalid but accepted by presence-based checks. invalid_filter_operator similarly violates the wire enum but reaches the resolver, which rejects it. A genuinely absent goal key rejects. No capture triggered these erroneous acceptances or added unsafe analytical defaults. | Enforce envelope presence and known types before deriving summaries. Test missing and null required fields, unknown enum values, wrong nested types, and legitimate empty goals with an explicit reply. |
| Strict null versus omitted, groq_strict_schema and normalize_strict_goal_nulls at tools/conversation_gateway.py:106–163, classify at 342 and 419–424 | Offline strict_null_optional accepts and removes null optional slots. strict_omitted_optional is wire-invalid but parser accepts it. strict_null_required rejects after null removal leaves a required key absent. The shared prompt still tells the model to omit unused slots. No strict capture exists in this package. | Align strict instructions and envelope validation with the required nullable representation. Regress required null, optional null, omitted optional, and preservation of valid non-null falsey values. |
| Date and limit branch constraints, ModelGateway.classify at tools/conversation_gateway.py:263–297 and resolve_goal at tools/conversation_semantics.py:400–467 | Flattening weakens the earlier date field enum and retrieve's maximum. Unknown date field and retrieve limit 101 pass the gateway but fail the typed boundary. The gateway also accepts a schema-invalid unquoted limit; offline resolver rejects it as unverified. A limit 25 may be introduced during downstream read construction, never as proposal evidence. Temporal pair half present passes the gateway but the resolver returns date_unresolved. | Keep per-operation bounds visible and validate constraints where authoritative. Regress range limits, limit provenance, and paired dates. Preserve resolver fail-closed behavior and existing bounded execution defaults. |
| Rank operation dispatch, classify at tools/conversation_gateway.py:432–449 and resolve_goal at tools/conversation_semantics.py:275–285, 328–330 | rank_period_pair passes wire and parser, retains both temporal values and then fails incompatible_intent_operation before rank-to-group normalization. group_period_pair keeps the same date pair and resolves one period. The historical incomplete rank hits the same boundary, independently of its invented criterion. | Align intent/operation mapping and resolver normalization with one contract. Regress rank with and without explicit date window, required keys, and ambiguous rank requests. |
| Reference and contextual gating, classify at tools/conversation_gateway.py:293–297 and 436–447, resolve_goal at tools/conversation_semantics.py:288–325 and 510–516 | Reference scope without literal evidence passed the gateway in baseline reference and failed the semantic handoff; reference_evidence is ready. Context exposes continuation to all operations in the wire schema but context_non_count_continuation rejects correctly under the intended count-only rule. | Keep literal evidence and authorization. Align the advertised operation-specific continuation rule and add positive/negative reference and context tests. |
| Goal count and exclusion behavior, classify at tools/conversation_gateway.py:414–449 | two_goals retains both goals and their order; five_goals rejects. Replay and positive_and_exclusion both preserve eq/neq unchanged. Baseline exclusion reaches entity_unresolved with offline access; candidate v2's false literal evidence reaches invalid_filter. These are downstream checks. | Preserve count bounds, individual goal order, filter polarity and literal validation. Cover mixed valid/invalid goals and demonstrate the current rejection of the whole envelope when any goal has incompatible fields. |

## Publication dates and Package 1.5 follow-up

Historical baseline mixed_temporal_count carries 2024 in the date pair, the parser retains it, and the offline resolver normalizes one period. Baseline date_group retains a 2024 equality filter through the parser but the typed resolver rejects it as misplaced_temporal_filter. Candidate v2 mixed_temporal_count preserves a 2024 equality in its raw proposal, but the gateway rejects an unrelated metric first. Baseline fa_mixed_temporal lacks the date span and fails the operation field check. Fresh mixed_temporal_count, date_group and fa_mixed_temporal omit the actionable period before parsing. The last turns the Persian date phrase into a separate count. No accepted captured proposal lost a valid date during parser conversion. The rank control isolates a handoff failure before period resolution, and the incomplete date-pair control isolates the expected fail-closed resolver result.

Package 1.5 investigation candidates are baseline reference, en_count, date_group and include_exclude; candidate v2 include_exclude; and fresh mixed_temporal_count, include_exclude, date_group, metric, multi_goal and fa_mixed_temporal. Distinguish invalid source or filter evidence, offline grounding limits, missing keys and a typed plan that is ready despite an upstream omission. Investigate rank via the paired controls. Fresh reference emitted a false unavailability assertion and no plan; that begins in the model response rather than in source resolution. Baseline relationship and fresh relationship produce deferred handoffs, which are excluded from executable acceptance.
