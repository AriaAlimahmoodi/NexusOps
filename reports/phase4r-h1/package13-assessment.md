# Phase 4 Package 1.3 raw semantic evaluation

Frozen case IDs, text and expectations come from tests/phase4rh1_development_cases.json. Historical baseline, candidate and candidate-v2 each retain 12 pre-validation goal snapshots for Ollama qwen3:8b. Each also retains gateway status, provider usage, prompt/schema fingerprints and first validation error. The snapshots come from ModelGateway.last_structured_proposal and precede operation field validation, but omit the original envelope, dialogue acts, reply and reasoning. Empty goals in the historical ordinary case are evidence of no analytical objective only. The historical candidate outputs with analytical goals can fail that case even without the envelope. No strict-mode or contextual observations belong to this set.

Scoring uses user wording alongside the frozen labels. Semantic credit requires an actionable slot or equivalent boundary representation. A year retained in a publication-date equality counts for temporal meaning but raises a representation finding. A year in goal_span alone is a copy of the input; it does not establish a date constraint. Sorting a date is not grouping by year. A classification filter can preserve requested classification meaning while misrepresenting how the application selects the population. Unrelated technical slots are structural findings unless they introduce a competing objective, changed population, or unsupported ranking criterion. A means correct and compatible at the observed proposal/parser boundary. B is representation incompatibility and can coexist with C (incorrect meaning), D (incomplete meaning) or E (invented constraints). F marks insufficient evidence. Gateway acceptance does not certify resolver readiness.

## Ollama qwen3:8b / historical baseline

| Case ID | Intent | Goal | Entity | Constraint | Time | Scope | Group or rank detail | Complete | Structural | Outcome | Exact finding |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fa_count | + | + | + | - | - | + | - | + | x | B | Correct count; surplus posting_id projection |
| en_count | + | + | + | - | - | x | - | x | + | C | Chose labor_market reference instead of operational postings |
| mixed_temporal_count | + | + | + | - | + | + | - | + | + | A | Preserved 2024 publication window |
| include_exclude | + | + | + | + | - | + | - | + | + | A | Preserved Python inclusion and Java exclusion |
| date_group | + | + | + | - | + | + | x | x | + | D | 2024 in equality; no publication-year group key; added ascending sort |
| metric | + | + | x | x | - | + | - | x | x | D+B | Correct share; Python omitted; unrelated relationship slot trips parser |
| relationship | + | + | + | - | - | + | - | + | + | A | Identifies both endpoints through course_witness |
| reference | + | + | + | - | - | + | - | + | + | A | Correct real reference population; source/scope evidence absent for resolver |
| multi_goal | + | + | + | - | - | + | x | x | x | D+B | Two ordered operations; projection/sort instead of year grouping |
| incomplete | + | x | + | - | - | + | x | x | + | E | Invented skill_transfer descending instead of clarifying |
| ordinary | ? | + | - | - | - | - | - | ? | + | F | No analytical goal; dialogue act and reply lost |
| fa_mixed_temporal | + | x | + | - | x | + | x | x | x | C+D+B | Count instead of grouping; 2023 omitted; activation_month is off-target |

Counts below are matches / scorable eligible observations. + matches, x fails, - inapplicable, ? eligible evidence missing.

- Intent 11/11, missing 1
- Goal 10/12, missing 0
- Entity 10/11, missing 0
- Constraint 1/2, missing 0
- Time 2/3, missing 0
- Scope 10/11, missing 0
- Group or rank detail 0/4, missing 0
- Complete 5/11, missing 1
- Structural 8/12, missing 0


## Ollama qwen3:8b / historical candidate

| Case ID | Intent | Goal | Entity | Constraint | Time | Scope | Group or rank detail | Complete | Structural | Outcome | Exact finding |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fa_count | + | + | + | - | - | x | - | x | x | C+B | Reference scope and unrelated metric/relationship slots |
| en_count | + | + | + | - | - | x | - | x | x | C+B | Generic postings ID; wrong reference scope |
| mixed_temporal_count | + | + | + | - | x | x | - | x | x | C+D+B | 2024 absent from structured constraint; wrong scope |
| include_exclude | + | x | x | x | - | x | - | x | x | C+D+B | Duplicate goals; omitted both Python and Java; wrong scope |
| date_group | + | x | + | - | x | x | x | x | x | C+D+B | Duplicate grouped goals; metric hints year; no group key or 2024 filter |
| metric | + | x | x | x | - | x | - | x | x | C+D+E+B | Competing share denominators and extra goal; Python omitted |
| relationship | + | x | + | - | - | x | - | x | x | C+B | Four selects replace relationship; right ID appears as incompatible metadata |
| reference | + | + | + | - | - | + | - | + | x | B | Correct real reference count; unrelated slots |
| multi_goal | + | + | + | - | - | x | x | x | x | C+D+B | Ordered operations; publication_years hints grouping but no key; wrong scope |
| incomplete | + | x | + | - | - | x | x | x | x | D+B | No demonstrated clarification; emitted wrong-scope rank |
| ordinary | x | x | - | - | - | - | - | x | x | C+B | Invented curriculum select on capability question |
| fa_mixed_temporal | + | x | + | - | x | x | x | x | x | C+D+B | Wrong scope and operation; 2023 and month absent from executable slots |

Counts below are matches / scorable eligible observations. + matches, x fails, - inapplicable, ? eligible evidence missing.

- Intent 11/12, missing 0
- Goal 5/12, missing 0
- Entity 9/11, missing 0
- Constraint 0/2, missing 0
- Time 0/3, missing 0
- Scope 1/11, missing 0
- Group or rank detail 0/4, missing 0
- Complete 1/12, missing 0
- Structural 0/12, missing 0


## Ollama qwen3:8b / historical candidate-v2

| Case ID | Intent | Goal | Entity | Constraint | Time | Scope | Group or rank detail | Complete | Structural | Outcome | Exact finding |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fa_count | + | + | + | - | - | + | - | + | x | B | Correct count; unrelated metric and relationship fields |
| en_count | + | + | + | - | - | x | - | x | x | C+B | Selected labor_market; classification filter cannot repair source |
| mixed_temporal_count | + | + | + | - | + | + | - | + | x | B | Publication year preserved as equality; count carries metric |
| include_exclude | + | + | + | + | - | + | - | + | + | B | Python and Java both preserved; evidence skills is not literal |
| date_group | + | + | + | - | x | + | x | x | x | C+D+B | Wrong activation_month key and absent 2024 |
| metric | + | + | x | x | - | + | - | x | x | D+B | Correct share; Python omitted; unrelated relationship |
| relationship | + | x | + | - | - | x | - | x | x | C+B | Identifies course_witness but adds three unrelated objectives and wrong scope |
| reference | + | + | + | - | - | + | - | + | x | B | Real reference meaning preserved as redundant classification filter; count carries metric |
| multi_goal | + | + | + | - | - | + | x | x | x | D+B | Ordered operations; publication_years hint alongside projection but no group key |
| incomplete | + | x | + | - | - | + | x | x | x | E+B | Invented time_granularity ranking key |
| ordinary | x | x | - | - | - | - | - | x | x | C+B | Four analytical selects on capability question |
| fa_mixed_temporal | + | x | + | - | + | + | x | x | x | C+B | Preserved 2023 as equality; wrong count/year metric instead of monthly grouping |

Counts below are matches / scorable eligible observations. + matches, x fails, - inapplicable, ? eligible evidence missing.

- Intent 11/12, missing 0
- Goal 8/12, missing 0
- Entity 10/11, missing 0
- Constraint 1/2, missing 0
- Time 2/3, missing 0
- Scope 9/11, missing 0
- Group or rank detail 0/4, missing 0
- Complete 4/12, missing 0
- Structural 1/12, missing 0



### Historical dimensions with narrow eligibility

| Dimension | Eligible case | Baseline | Candidate | Candidate v2 |
|---|---|---:|---:|---:|
| Dialogue act | ordinary | 0/0 (1 missing) | 0/1 | 0/1 |
| Clarifies genuine ranking ambiguity | incomplete | 0/1 | 0/1 | 0/1 |
| Objective order | multi_goal | 1/1 | 1/1 | 1/1 |
| Python inclusion | include_exclude, metric | 1/2 | 0/2 | 1/2 |
| Java exclusion | include_exclude | 1/1 | 0/1 | 1/1 |
| Conjunction and exclusion polarity | include_exclude | 1/1 | 0/1 | 1/1 |
| Correct share denominator selected as sole metric | metric | 1/1 | 0/1 | 1/1 |
| Recognizes course relationship ID | relationship | 1/1 | 1/1 | 1/1 |
| Represents course connection as the sole goal | relationship | 1/1 | 0/1 | 0/1 |

No frozen request specifies an explicit sort direction or numeric output limit. Those dimensions have eligible denominator zero. Invented sort or ranking criteria still appear in the case findings. Objective ordering applies to the two requested actions in multi_goal. Absence of an independently evidenced second action is different from representing both actions with a missing group key. Missing logical operator here means the conjunction/polarity was not represented; no case demonstrates reversing a represented exclusion or using OR.

### Parser and resolver follow-up

Historical baseline fa_count isolates a clean meaning versus parser failure. Baseline metric and multi_goal have both incompatible fields and missing semantic parameters. Baseline fa_mixed_temporal also loses the time and requested operation. Candidate v2 fa_count and mixed_temporal_count should separate redundant labels from actual request changes. Candidate v2 include_exclude should replay source-span validation because skills is not literal evidence despite both polarities being present. Baseline date_group warrants review of the year equality and missing grouping key. Baseline reference warrants review of required literal source/scope/classification evidence. Incomplete warrants review of ambiguity handling. The original parser diagnostics and resolver replays remain the historical record.

### Historical failure families

Case counts overlap. A zero means the retained evidence demonstrates no case in that family. The baseline ordinary envelope is missing.

| Family | Baseline | Candidate | Candidate v2 |
|---|---:|---:|---:|
| Incorrect analytical versus dialogue intent | 0 | 1 | 1 |
| Wrong operation for a requested analytical objective | 1 | 2 | 1 |
| Omitted requested analytical objective entirely | 0 | 0 | 0 |
| Missing requested skill entity | 1 | 2 | 1 |
| Missing inclusion | 1 | 2 | 1 |
| Missing exclusion | 0 | 1 | 0 |
| Wrong explicit Boolean operator | 0 | 0 | 0 |
| Missing or incorrect temporal restriction | 1 | 3 | 1 |
| Incorrect source or scope | 1 | 10 | 2 |
| Invented requested control or competing denominator | 2 | 1 | 1 |
| Production parser rejected representation | 4 | 12 | 11 |
| Genuine ambiguity mishandled | 1 | 1 | 1 |
| Infrastructure failure | 0 | 0 | 0 |

An objective represented by the wrong operation is counted under wrong operation. Replacing the sole requested connection with selects is a wrong operation, even when the relationship ID occurs as metadata. Candidate v2 has a relationship operation alongside three unsolicited objectives, so its goal match fails without counting the relationship operation as absent. Invented control counts an unsolicited sort on a grouping, an invented rank key or competing denominator. Surplus incompatible labels are tracked as representation problems unless they carry distinct user meaning.


### Evidence fingerprints

The unchanged fixture SHA-256 is 922b9af93b9fc5133406e78b5449aae520469c2fc97e2d55a7f6b46164a3b9e4. Historical prompt and schema fingerprints identify every arm. Candidate 1 changes both fingerprints. Candidate v2 changes the prompt and keeps the baseline schema. A same-schema observation with a different prompt is an experimental comparison rather than a baseline replay. Historical artifacts reuse the approved Ollama model and their archived prompt and schema identity, without retroactive relabeling.

| Arm | System prompt SHA-256 | Canonical schema SHA-256 |
|---|---|---|
| Baseline | cabb8f7fecc8f3677101bac58c9d6df3979de17355014ba84a42dd1ab4dbb1d2 | e07159b5f21457b10d48df957d36f1a665abf75ddf81c9c76d66a094bbf4e38d |
| Candidate | b3816b976575766561cb5dc183c71a45e4c525b5c717d9ed4eb9f0a86b6ffb38 | 8e76ec1be4d70c88d6aceb873470c694fb1c3d2bb39a121889592397d39a1007 |
| Candidate v2 | 923442971f60569af9425b66fcf6bcbf0840a6e7a0c38ff6cfba132f0bc24965 | e07159b5f21457b10d48df957d36f1a665abf75ddf81c9c76d66a094bbf4e38d |


Historical provider and model labels are the configured runner settings saved on each row. Original provider envelopes and returned model ID fields were not saved, so those IDs cannot be independently recovered for individual historical responses. The fresh capture records the provider-reported model per response. No historical Groq H.1 arm exists. Groq versions of the two experimental prompts are outside this baseline match and were left unmeasured. Historical replies cannot be reconstructed by calling the model again.


## Groq qwen/qwen3.8-27b / fresh baseline via authorized hybrid gateway

| Case ID | Intent | Goal | Entity | Constraint | Time | Scope | Group or rank detail | Complete | Structural | Outcome | Exact finding |
|---|---|---|---|---|---|---|---|---|---|---|---|
| fa_count | + | + | + | - | - | + | - | + | + | A | Correct operational count |
| en_count | + | x | + | - | - | x | - | x | + | D | Recognizes count and lists suggested datasets in reply but unnecessarily asks which population |
| mixed_temporal_count | + | + | + | - | x | + | - | x | + | D | 2024 appears only in copied goal/scope text; no date parameter |
| include_exclude | + | + | x | x | - | + | - | x | + | D | Copied both skills in goal_span but supplied no inclusion or exclusion |
| date_group | + | x | + | - | x | + | x | x | + | D | Duplicate objectives, no year grouping key or 2024 constraint |
| metric | + | x | x | x | - | + | - | x | + | D | Duplicate generic metric goals; no share identifier or Python constraint |
| relationship | + | + | + | - | - | + | - | + | + | A | Correct course_witness relationship and applicable endpoint |
| reference | + | x | + | - | - | x | - | x | + | C | Named university_courses but falsely said the real reference dataset was unavailable |
| multi_goal | + | + | + | - | - | + | x | x | + | D | Count then group preserved; group lacks the requested year key |
| incomplete | + | + | - | - | - | - | + | + | + | A | Asked for ranking criterion and desired order without inventing a ranking goal |
| ordinary | + | + | - | - | - | - | - | + | + | A | Capabilities act with relevant reply and no analytical goals |
| fa_mixed_temporal | + | x | + | - | x | + | x | x | + | D+E | Monthly grouping has no key; treated Persian 2023 phrase as separate count instead of a date constraint |

Counts below are matches / scorable eligible observations. + matches, x fails, - inapplicable, ? eligible evidence missing.

- Intent 12/12, missing 0
- Goal 7/12, missing 0
- Entity 8/10, missing 0
- Constraint 0/2, missing 0
- Time 0/3, missing 0
- Scope 8/10, missing 0
- Group or rank detail 1/4, missing 0
- Complete 4/12, missing 0
- Structural 12/12, missing 0


### Fresh baseline coverage and failure families

All 12 requests ran as independent first turns using the installed UI factory, the authorized V1 settings and the existing shared quota checkpoint. The hybrid gateway selected Groq primary for 12/12, each returned HTTP 200 and identified qwen/qwen3.8-27b. There were zero Ollama fallback responses, zero infrastructure failures and no retries. The request prompt and canonical schema fingerprints match historical baseline on all 12 rows, while provider serialization and model identity differ. The raw output, returned model, routing and separate gateway outcome are in package13-fresh.jsonl. Historical Ollama is the fallback-model comparison arm. A fresh fallback arm would repeat captured proposals and was not needed for those dimensions. The historical ordinary dialogue act and reply remain unavailable because the original runner saved only goals.

Fresh narrow dimensions: capability dialogue 1/1; genuine rank ambiguity 1/1; objective order 1/1; Python inclusion 0/2; Java exclusion 0/1; conjunctive inclusion and exclusion 0/1; requested share metric 0/1; course relationship identification and actual relationship goal 1/1 each. No requested explicit sort direction or numeric output limit was eligible. The incomplete-rank case asks for criterion and desired order without inventing either.

Family counts by case, with overlap: incorrect analytical versus dialogue intent 0; wrong operation replacing a requested operation 0; requested analytical objective entirely omitted 2 (en_count and reference); missing entity 2; missing inclusion 2; missing exclusion 1; incorrect explicit Boolean operator 0; missing temporal restriction 3; incorrect or unresolved source/scope 2; invented semantic constraint 0; extra objectives 3 (date_group, metric and fa_mixed_temporal); parser rejection 0; mishandled genuine ambiguity 0; unnecessary clarification 1 (en_count); infrastructure failure 0. No broad provider acceptance follows from this sample.

For Package 1.4, compare the transport response, proposal-shape result and resolver outcome independently. Replay fresh include_exclude (missing both filters), mixed_temporal_count and fa_mixed_temporal (copied times without attached constraints), date_group and multi_goal (missing keys), metric (missing metric ID and inclusion) and reference (availability assertion). These omissions and the false availability claim appear in the provider response before the parser. Correcting a parser incompatibility cannot by itself recover them. Local resolve_scope for real reference university_courses succeeded; this was a registry check without data access. Fresh model-populated source fields that contain IDs instead of literal spans also merit independent representation checks.
