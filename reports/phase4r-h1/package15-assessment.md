# Package 1.5 resolver, grounding and planner diagnosis

Method: actual Conversation.respond, resolve_goal, SemanticRequest.from_turn and compile_semantic_plan on the accepted Package 1.4 outputs. The historical analytical adapter uses only the saved goals to derive analytical metadata. No historical dialogue or replies are reconstructed. The unchanged fresh dialogue evidence supplies full conversation routing. No LLM, Elasticsearch, production state or credentials are involved. Historical baseline include_exclude also has a separately labeled fixture pass. Primary captured denominators use no analytical access.

| Arm | Eligible analytical cases / captured cases | Resolved goal anchors / attempted goals | Goal planner_ready / attempted goals | Compile-ready / eligible cases | Complete semantic match and compile-ready / eligible | Incomplete and compile-ready / eligible |
|---|---:|---:|---:|---:|---:|---:|
| baseline | 7/12 | 2/7 | 2/7 | 1/7 | 1/7 | 0/7 |
| candidate | 0/12 | 0/0 | 0/0 | 0/0 | 0/0 | 0/0 |
| candidate-v2 | 1/12 | 0/1 | 0/1 | 0/1 | 0/1 | 0/1 |
| fresh | 8/12 | 6/12 | 6/12 | 4/8 | 2/8 | 2/8 |
| all | 16/48 | 8/20 | 8/20 | 5/16 | 3/16 | 2/16 |

0/0 denotes no eligible observations. A resolved anchor is a typed read, which can still be deferred at plan compilation. Compile-ready requires a complete plan and can coexist with incorrect or incomplete model semantics. The attached structured evidence keeps raw requested wording, parser-normalized goals, canonical entities and evidence traces, read filters and limits, resolved periods, dataset, scope and classification, metrics and relationship keys.

| Case | Arm | Raw category | Parser | Grounding | Resolver results in goal order | Constraint preservation | SemanticRequest | Plan | Earliest cause / independent contribution |
|---|---|---|---|---|---|---|---|---|---|
| fa_count | baseline | B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (C); raw diagnosis retained in Package 1.4 |
| en_count | baseline | C | accepted | not invoked / no entity lookup | count:needs_clarification (invalid_source_scope) | wrong source | semantic_failure | semantic_failure | model selected the wrong dataset/scope |
| mixed_temporal_count | baseline | A | accepted | not invoked / no entity lookup | count:ready | 2024 retained | ready | ready | none |
| include_exclude | baseline | A | accepted | unverified without access | count:needs_clarification (entity_unresolved) | both polarities present; fixture retains both | needs_clarification | needs_clarification | live grounding unverified; offline no access |
| date_group | baseline | D | accepted | not invoked / no entity lookup | group:needs_clarification (misplaced_temporal_filter) | 2024 equality rejected | needs_clarification | needs_clarification | model encoded temporal restriction as an equality instead of a period; required key absent |
| metric | baseline | D+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| relationship | baseline | A | accepted | not invoked / no entity lookup | relationship:deferred | registered keys retained | deferred | deferred | endpoint-specific execution compiler defers evidence-side anchor |
| reference | baseline | A | accepted | not invoked / no entity lookup | count:needs_clarification (invalid_source_scope) | reference and real retained in proposal | semantic_failure | semantic_failure | model omitted literal source/scope/classification evidence |
| multi_goal | baseline | D+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| incomplete | baseline | E | accepted | not invoked / no entity lookup | rank:needs_clarification (incompatible_intent_operation) | invented rank sort | semantic_failure | semantic_failure | model failed to clarify; separate rank pair mismatch |
| ordinary | baseline | F | accepted | not invoked / no entity lookup | — | unobservable dialogue | — | — | historical envelope unavailable |
| fa_mixed_temporal | baseline | C+D+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| fa_count | candidate | C+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| en_count | candidate | C+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| mixed_temporal_count | candidate | C+D+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| include_exclude | candidate | C+D+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| date_group | candidate | C+D+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| metric | candidate | C+D+E+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| relationship | candidate | C+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| reference | candidate | B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| multi_goal | candidate | C+D+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| incomplete | candidate | D+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| ordinary | candidate | C+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| fa_mixed_temporal | candidate | C+D+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| fa_count | candidate-v2 | B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (C); raw diagnosis retained in Package 1.4 |
| en_count | candidate-v2 | C+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| mixed_temporal_count | candidate-v2 | B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (C); raw diagnosis retained in Package 1.4 |
| include_exclude | candidate-v2 | B | accepted | not invoked / no entity lookup | count:needs_clarification (invalid_filter) | both polarities present; false evidence | needs_clarification | needs_clarification | model supplied nonliteral skills evidence |
| date_group | candidate-v2 | C+D+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| metric | candidate-v2 | D+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| relationship | candidate-v2 | C+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| reference | candidate-v2 | B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (C); raw diagnosis retained in Package 1.4 |
| multi_goal | candidate-v2 | D+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| incomplete | candidate-v2 | E+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| ordinary | candidate-v2 | C+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| fa_mixed_temporal | candidate-v2 | C+B | rejected | not invoked / no entity lookup | — | unobservable downstream | — | — | inherited parser rejection (B); raw diagnosis retained in Package 1.4 |
| fa_count | fresh | A | accepted | not invoked / no entity lookup | count:ready | requested population retained | ready | ready | none |
| en_count | fresh | D | accepted | not invoked / no entity lookup | — | no read | general | general | unnecessary model clarification |
| mixed_temporal_count | fresh | D | accepted | not invoked / no entity lookup | count:ready | 2024 absent before resolution | ready | ready | model omission; general date-coverage guard absent |
| include_exclude | fresh | D | accepted | not invoked / no entity lookup | count:ready | Python/Java absent before resolution | ready | ready | model omission; exclusion cue gap allows broader plan |
| date_group | fresh | D | accepted | not invoked / no entity lookup | group:needs_clarification (invalid_source_scope), group:needs_clarification (invalid_source_scope) | 2024 and key absent before resolution | semantic_failure | semantic_failure | model omitted slots, duplicated goal and supplied a nonliteral source |
| metric | fresh | D | accepted | not invoked / no entity lookup | metric:needs_clarification (missing_metric), metric:needs_clarification (missing_metric) | Python and metric identifier absent | needs_clarification | needs_clarification | model omitted measure and entity; duplicate goals |
| relationship | fresh | A | accepted | not invoked / no entity lookup | relationship:deferred | registered keys retained | deferred | ready | none; left endpoint compiles |
| reference | fresh | C | accepted | not invoked / no entity lookup | — | no read | needs_clarification | needs_clarification | false model claim of unavailable reference dataset |
| multi_goal | fresh | D | accepted | not invoked / no entity lookup | count:ready, group:needs_clarification (incompatible_read_parameters) | goal order retained, group key missing | invalid_request | invalid_request | model omitted group key; complete plan withheld |
| incomplete | fresh | A | accepted | not invoked / no entity lookup | — | no read | general | general | correct clarification |
| ordinary | fresh | A | accepted | not invoked / no entity lookup | — | no read | general | general | correct capability dialogue |
| fa_mixed_temporal | fresh | D+E | accepted | not invoked / no entity lookup | group:needs_clarification (incompatible_read_parameters), count:ready | 2023 and month key absent | invalid_request | invalid_request | model omitted typed time and group key, split the date into an extra goal |

## Deterministic controls

| ID | Proposal operation | Expected semantic status | Actual | Goal ready | Plan | Failure or rejection reason |
|---|---|---|---|---|---|---|
| group_period_pair | group | ready | ready | 1/1 | ready | — |
| rank_period_pair | rank | semantic_failure | semantic_failure | 0/1 | semantic_failure | incompatible_intent_operation |
| complete_rank | rank | semantic_failure | semantic_failure | 0/1 | semantic_failure | incompatible_intent_operation |
| group_half_period | group | needs_clarification | needs_clarification | 0/1 | needs_clarification | date_unresolved |
| reference_evidence | count | ready | ready | 1/1 | ready | — |
| reference_missing_evidence | count | semantic_failure | semantic_failure | 0/1 | semantic_failure | invalid_source_scope |
| select_unquoted_limit | select | semantic_failure | semantic_failure | 0/1 | semantic_failure | unverified_limit |
| two_goals | count, group | ready | ready | 2/2 | ready | — |
| year_count | count | ready | ready | 1/1 | ready | — |
| bilingual_month | count | ready | ready | 1/1 | ready | — |
| range | count | ready | ready | 1/1 | ready | — |
| open_interval | count | ready | ready | 1/1 | ready | — |
| missing_period | count | needs_clarification | needs_clarification | 0/1 | needs_clarification | date_unresolved |
| protected_projection | select | unauthorized | unauthorized | 0/1 | unauthorized | protected_identity |
| comparison_without_relationship | compare | deferred | deferred | 1/1 | deferred | capability_not_implemented |
| forecast | forecast | deferred | deferred | 0/1 | deferred | capability_not_implemented |
| retrieve | retrieve | ready | ready | 0/1 | invalid | invalid_goal_contract |
| select_limit | select | ready | ready | 1/1 | ready | — |
| skill_and | count | ready | ready | 1/1 | ready | — |
| skill_or | count | ready | ready | 1/1 | ready | — |
| bilingual_skill | count | ready | ready | 1/1 | ready | — |
| unknown_skill | count | needs_clarification | needs_clarification | 0/1 | needs_clarification | entity_unresolved |
| ambiguous_course | count | needs_clarification | needs_clarification | 0/1 | needs_clarification | entity_unresolved |
| wrong_relationship_endpoint | relationship | invalid_request | invalid_request | 0/1 | invalid_request | relationship_not_applicable |
| wrong_classification | count | semantic_failure | semantic_failure | 0/1 | semantic_failure | invalid_source_scope |
| missing_exclusion_without | count | needs_clarification | needs_clarification | 1/1 | needs_clarification | semantic_not_ready |
| missing_exclusion_exclude | count | ready | ready | 1/1 | ready | — |
| growth_ordered | metric | deferred | deferred | 1/1 | ready | — |
| growth_reversed | metric | needs_clarification | needs_clarification | 0/1 | needs_clarification | missing_metric_period |
| course_relationship | relationship | deferred | deferred | 1/1 | ready | — |

## Execution path and ownership

1. ConversationService.respond authenticates the owner for each call and checks that a requested session belongs to that owner. Conversation._respond rejects protected identity lookup text before external classification. resolve_goal independently checks protected projection, group, sort and filter fields. The protected projection control reaches this second boundary and returns unauthorized.
2. Conversation.respond calls resolve_goal once per proposal in original order. Single goals use full-turn evidence. Multiple goals require individually grounded literal clauses. resolve_goal checks operation/intent compatibility, resolves registered scope and evidence, builds typed filters, normalizes periods and attaches registered metrics or relationship endpoints. validate_read_request checks the dataset-specific Phase 3 contract; it does not prove that the extraction covered the original question.
3. Conversation.respond checks the returned goals against the classification and the exclusion guard, then SemanticRequest.from_turn retains per-goal anchors, periods and status. A multi-goal request has per-goal datasets and filters even when its top-level dataset is absent. A ready anchor alone does not permit a partial multi-goal plan.
4. ConversationSession._respond routes evidence retrieval independently. Otherwise compile_semantic_plan checks the complete SemanticRequest, current metric and relationship compilers and anchor consistency before SemanticExecution.execute opens its shared read budget. A recognized deferred goal can compile when an existing controller accepts it. The fixture count passed actual SemanticExecution, and an unauthorized SemanticRequest yielded no execution steps. No captured plan was executed.

## Intent and operation compatibility

The gateway derives intent from its own operation_intents table (tools/conversation_gateway.py:432–449). The resolver maintains its own compatible_operations table (tools/conversation_semantics.py:275–285). The controls and code inspection show one mismatched emitted pair.

| Model operation | Gateway intent | Resolver-compatible intent | Result and boundary |
|---|---|---|---|
| retrieve | analysis | analysis | Compatible. Supported curriculum evidence retrieval reaches the separate retrieval handoff. The analytical plan compiler intentionally does not handle it. |
| count | count | count, analysis | Compatible. Year normalization and fixture execution succeeded. |
| select | analysis | analysis | Compatible. Valid registered field and literal limit compiled. |
| group | analysis | analysis, rank | Compatible. Date-constrained group compiled, including typed period bounds. |
| rank | rank | None for the raw operation; rank intent admits group or metric | Incompatible. Guard fails before the existing rank-to-group conversion. Both paired-date controls reproduce the failure, including the control with keys, measure and justified limit. |
| metric | analysis | analysis, rank | Compatible. Ordered demand growth compiled to MetricStep. |
| relationship | analysis | analysis, compare | Compatible. Anchor validation and controller capability are separate. |
| compare | compare | compare, analysis | Compatible. Bare compare is recognized and deferred by the current controller. |
| forecast | forecast | forecast | Compatible. Explicit early deferral. |

## Grounding, time and preservation

- **Grounding.** ground_entities uses existing exact skill aliases, Unicode normalization and typed facet counts. The fixture shows English Python and Persian پایتون become python. Both Java exclusion and Python inclusion retain their operators. The unresolved fixture skill gives zero matches, and the course label matches two documents and fails the unique course condition. Synthetic fixture counts prove contract behavior only. The historical baseline exclusion could not be grounded with access absent. The separate fixture pass resolved both skills and compiled; it establishes no live alias membership. There was zero demonstrated grounding implementation failure.
- **Scope and registries.** resolve_scope resolves the real reference university_courses when all literal evidence is present. Missing evidence and mismatched classification reject. The group and select controls demonstrate actual registered keys and fields. course_witness preserves both compound endpoints (program_id, course_id), but the current public compiler accepts the unconstrained catalog-side listing only. The historically selected evidence-side endpoint is a controller limitation, not failed registry grounding. Demand growth resolves its registered version and required skill, and the metric compiler retains both periods. An unrelated relationship endpoint correctly rejects.
- **Time.** Baseline mixed_temporal_count and the year control produce [2024-01-01, 2025-01-01). The date-constrained group retains the same year. The bilingual January control produces [2024-01-01, 2024-02-01), March through May ends June 1, and after 2024 becomes an open interval beginning January 1, 2025. Demand growth accepts January then February with two disjoint monthly windows and rejects the reversed order. A missing date field or a missing date span fails closed. The rank pair never reaches time normalization. Baseline date_group rejects publication-year equality before temporal processing. Fresh omissions are present in the input proposal. No observed resolver normalization defect accounts for those omissions.
- **Constraints and defaults.** Material analytical constraints lost among the eight resolved captured anchors were 0/8. The two broader plans arose from missing model slots, not post-resolution deletion. With controlled fixture evidence, both AND and OR retained grouping plus inclusion/exclusion polarity. Explicit select limit 5 is preserved; an unsupported literal limit is rejected. The read limit default of 25 and descending direction when sorting without explicit direction are bounded execution defaults in resolve_goal. They must not be presented as user-supplied values. The observed count plans used the read default without adding a filter. Two valid objectives compiled as two ordered steps; a ready first anchor paired with an invalid second anchor did not compile.
- **Disposition accounting.** Of 20 captured analytical goals, eight obtained typed anchors. Of the 12 without one, ten were correctly held for bad or missing source, entity evidence, group key, metric or temporal representation; one was unobservable for live grounding with access absent; one reached the defective rank compatibility branch on an independently incomplete ranking request. No complete captured proposal was shown to be wrongly denied by the resolver once required grounding is supplied. The valid rank control demonstrates one general incorrect rejection mechanism separately. Two broader requests compiled (2/5 compile-ready cases, 2/16 eligible analytical cases). The exclusion example is an unsafe broadening at the application boundary; the omitted year is a separate broader read caused by raw semantic omission. There were no infrastructure failures. Thirty controls reproduced their documented checks, including controls that intentionally reproduce defects. A positive and an unauthorized execution-boundary control were verified separately.

## Demonstrated defects and minimal Package 2 corrections

| Source and function | Reproduction, expected and actual | Correction and regression |
|---|---|---|
| tools/conversation_gateway.py:432–449 and tools/conversation_semantics.py:275–325, ModelGateway.classify and resolve_goal | complete_rank supplies a measure, group key, explicit limit and a paired publication period. Expected to reach typed ranking checks. Actual emitted (rank, rank) rejects before normalization. | Use the same operation/intent contract or normalize rank before compatibility validation. Regress complete date-constrained rank, missing rank parameters, and all nine advertised operation pairs. Preserve temporal and read validation. |
| tools/conversation.py:19 and 264–285, Conversation.respond | Fresh include_exclude omits both filters. The otherwise identical minimal missing-exclusion controls show without Java blocks a handoff while exclude Java compiles a count with no filters. The explicit supported negative expression should be held when its typed exclusion is absent. | Add recognized explicit exclusion forms to the existing guard and verify the corresponding negative evidence per objective. Cover both forms, nested logic, covered negatives, literal positive mentions and bilingual forms. Do not invent a missing filter or promise detection of arbitrary natural-language omissions. |

A technically valid unrestricted count cannot establish that the model intended to remove an explicit year. For Package 2, verify date coverage on unchanged frozen requests and add a narrow fail-closed check for independently verified temporal evidence if the evaluation warrants it. Preserve the existing resolver's paired-date rejection. Do not widen the supported endpoint or scope solely to make the replay pass.
