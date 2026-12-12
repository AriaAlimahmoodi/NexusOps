# NexusOps v1 — Architecture and development baseline

Status: approved target architecture; implementation begins on `nexusops-v1`.
Base commit: `40e5b3f80f5244214af10b9aa1fdbaadcb786e2c`.

## Development rules

- `nexusops-v1` is the only branch for all further v1 development. Use one existing checkout; no additional branch, PR branch, worktree, virtual environment, staging stack, temporary service, or parallel development environment.
- Create exactly one new v1 chat workflow in the existing NexusOps n8n instance. Preserve the previous production workflow for rollback. Do not route production chat to the new workflow until delivery is accepted. Use the new workflow for all v1 workflow development.
- Preserve the existing Docker project, services, ports, networks, volumes, Elasticsearch cluster, credentials, and operational aliases. Do not use destructive cleanup or force-push.
- Preserve unrelated local changes. Commit focused changes and publish by fast-forward on the v1 branch. Distinguish source publication from runtime deployment.
- Version 1 is the final planned development release; do not declare v1.0.0 released until its acceptance criteria are satisfied.

## Architecture decisions

NexusOps is a modular Python-backed, automated intelligent data analytics and decision support system for university education and the labor market. The existing runtime is retained; logical modules are not new services.

Two user entry points:
1. Chat: UI -> one v1 n8n workflow -> one standard MCP gateway -> shared application services -> Elasticsearch -> one chat response.
2. File/API intake: UI ingestion gateway -> extract/profile -> discover contract -> semantic mapping -> normalize -> validate -> review/approval -> authorized atomic publication -> independent readback/receipt. This is independent of the chat processing path.

Chat analytical access is read-only. Intake publication uses authorized dedicated identities only. A user request must never cause a write through a chat tool.

### Logical architecture

- Language and dialogue: normalization, Persian/English understanding, intent, entity extraction, contextual dialogue, clarification, and response generation.
- One central planner and controlled executor: typed plans, dependency ordering, bounded replanning and time/resource budgets. n8n orchestrates requests and automation; it must not duplicate Python domain rules, dataset definitions or formulas.
- Shared services: retrieval and grounded generation (RAG), computational metrics, statistical analysis, intelligent evidence-based analysis, statistical forecasting, decision support.
- Shared semantic data layer: source/dataset scope, fields, record grain, relationships, canonical entities, metric/version registry, provenance, evidence and quality checks.
- Shared data access: Elasticsearch adapter, bounded read and aggregation operations, explicit validated cross-index joins in Python where needed. No new indices or mapping changes for analytical features.
- Shared model gateway: existing configured model providers, controlled credentials, timeouts and structured output. Conversation state is isolated per session and reused across follow-ups.
- Output: one response per request with structured status, trace ID, data sources/classification, evidence, calculations and limitations. Numeric results are produced by deterministic analytics, not fabricated by an LLM.

### Data scope

Default analytical scope uses only these five existing operational aliases:
- `curriculum_catalog_national_real`
- `curriculum_program_rules_national_real`
- `course_skill_evidence_real`
- `job_postings_synthetic_iran_ce`
- `student_outcomes_synthetic_iran_ce`

Other datasets remain stored and are excluded from default operational analysis; explicit reference-data selection is a separate scope. Preserve all current data, field mappings and source provenance. Treat missing/unknown, reviewed absence and numeric zero distinctly.

### MCP and n8n

One server entry point and one authoritative tool registry, discovered using the supported MCP protocol. Proposed tool groups: capability description, request planning, retrieval, general analytics, registered metric computation, forecasting, evidence analysis. Final names and schemas are versioned with the implementation. Use one shared tool transport and a common structured result contract. Terminal unsupported/retired/invalid requests must not fall through to unrelated queries.

The new n8n chat workflow is the sole v1 chat workflow and handles one request/response path. Internal automation triggers may reuse shared services for authorized event-driven or scheduled read-only reports; do not create additional workflows or deploy extra runtimes without explicit approval. No schedule or external notification is activated merely by defining this architecture.

### Forecasting and evidence

Start with historical series supported by existing fields and compare statistical baseline models using time-ordered evaluation. Forecasts from synthetic market data are scenario forecasts, not validated real-world predictions. Recommendations must distinguish observed data, inference, forecast and uncertainty; correlation is not causation. RAG begins with existing text and structured fields; vector indexing is not part of this migration.

## Migration sequence

1. Establish v1 source branch, inventory current deployed revisions and official workflow, and freeze the architecture and contracts.
2. Reconcile the semantic registry with the five live mappings. Inventory rows, grain and exact keys without modifying data.
3. Consolidate data access, relationship services, retrieval, and 19 retained numerical measures; remove legacy parallel formulas and source routes.
4. Consolidate language/dialogue, planner, execution controller, model gateway and intelligent analysis.
5. Consolidate MCP entry point, typed tool and result contracts; remove retired capability routes and verify retained dependencies.
6. Build exactly one new v1 n8n workflow in the existing instance; use the canonical contracts and one transport path. Preserve the previous workflow and its revision.
7. Integrate and accept using the existing operational services and live read-only data. Cut over the UI only after acceptance of the new workflow.
8. Extend forecasting, decision support and new indicators based only on available operational fields; validate scientific and operational suitability first.

## Release acceptance

- Verified branch and service revisions, no parallel development stack.
- Existing five aliases, backing data and mappings preserved.
- All 19 retained measures have one authoritative implementation and produce independently checked results through the v1 chat route.
- Retired indicators and obsolete tool contracts are unreachable from v1.
- Persian/English requests, follow-ups, ambiguous requests, multi-source analysis, errors, and unsupported requests have correct outcomes.
- One n8n chat response, one MCP entry point and traceable evidence for data-backed claims.
- No implicit scope mixing, duplicate counts, or unsupported causal/real-world forecast claims.
- File/API ingestion remains separate, with the existing authorization, review and readback requirements.
- Record actual deployed revision, workflow ID, rollback pointer and any bounded limitation. Do not claim acceptance before it is observed.

## Engineering quality gates (mandatory for every v1 phase)

Methodological reference: Roger S. Pressman, *Software Engineering: A Practitioner's Approach*, fifth edition (2001), supplied project reference. Apply Chapter 8 (SQA and technical reviews, §8.5), Chapter 9 (configuration baselines and change control), Chapter 14 (architectural design), Chapter 17 (testing techniques), and Chapter 18 (testing strategies, especially §§18.1.1, 18.3–18.6). Adapt the principles to the existing NexusOps runtime and constraints; no certification or new test environment is implied.

### Phase completion procedure
1. Define the requirement, affected component and observable acceptance criteria before implementing it. Link each relevant check to the requirement and preserve the approved architecture.
2. Review the design, contracts, dependencies, data grain, failure modes and expected results before coding.
3. Implement the smallest coherent change; run focused unit and boundary/negative checks on the affected components, using the existing checkout and installed runtime. Small in-process input cases and existing test fixtures are acceptable for code-level verification. Never publish test records or construct a separate environment.
4. Integrate incrementally and verify the real interface contracts between components. Run relevant regression checks for retained behavior after changes or fixes. Run targeted smoke checks when applicable.
5. Validate against user requirements through the existing v1 workflow and authorized read-only operational data as soon as the affected path is available. Compare numerical claims against independently computed expectations; HTTP success alone is insufficient. For NLP, assess varied Persian/English phrasing, ambiguity, context and follow-up behavior. For analysis and forecasting, check evidence, scope, unsupported interpretations and applicable statistical methodology.
6. Record actual commands, expected/observed results, pass/fail counts, defect cause and correction, source commit/revision and live trace when applicable. Re-run failed checks after fixing defects. Do not mark a phase complete with unresolved acceptance failures; explicitly record checks that are not yet applicable or blocked.
7. Commit only relevant verified changes on nexusops-v1. Keep the Git baseline and runtime revisions traceable. Never treat a code commit as proof of deployment or live acceptance.

### System-level quality coverage
- Functional: valid, boundary, empty, missing, malformed, ambiguous, unsupported and retired requests.
- Integration: registry, exact relationships, Elasticsearch access, metric contracts, MCP schema, n8n and UI round trips; distinguish read-only analysis from authorized ingestion.
- Reliability: bounded retry, timeouts, partial/unavailable results, error handling, one response, session isolation and recovery without fabricated results.
- Security: authorization boundaries, no write through chat, no leaked credentials, validated parameters and untrusted evidence handling.
- Performance: measure latency, bounded resource usage and token consumption with small controlled workloads; do not run disruptive stress/fault injection against the serving instance. Record deferred destructive or high-load verification rather than claiming it passed.
- Release: revalidate all 19 retained indicators and relevant end-to-end capabilities, with exact evidence and independent expected values, before v1.0.0 acceptance.

All development and verification remain on the one v1 branch, existing checkout and existing infrastructure. No additional test branch, worktree, workflow, container, virtual environment or Elasticsearch index. The single v1 workflow is the integration target; the old workflow remains the serving/rollback path until cutover. Use only targeted tests during individual phases and an appropriate consolidated release suite at the final acceptance gate.
