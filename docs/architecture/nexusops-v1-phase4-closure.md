# NexusOps V1 Phase 4 closure record

**Phase 4 V1 development scope: CLOSED (owner-approved limited scope).** The frozen semantic acceptance did not pass; deployed operational gates are deferred to Phases 8 and 9. This is not production acceptance. See the final closure decision below. Historical acceptance status at the earlier evaluation: OPEN. **Original extended scope: deferred items tracked for V1.1.** The original 300-scenario record remains at 125 measured, with 175 unmeasured. Reviewed baseline commit `2e037be34dbc2f2951ab849331cfb2c4d894064f` on `nexusops-v1`. This record is delivered with the closure implementation and evidence in the Git commit that adds it.

- [Release capability matrix](nexusops-v1-phase4-release-scope.md)
- [Frozen revised acceptance v1](nexusops-v1-phase4-release-acceptance-v1.md)
- [V1.1 roadmap](nexusops-v1.1-roadmap.md)

## Revised acceptance

| Cases | Pass | Fail | Infrastructure blocked | Evidence |
|---|---:|---:|---:|---|
| S1–S6 frozen live semantics | 0 | 6 | 0 | Some analytic reads succeeded, but none matched the complete approved goal and intent contract. See the [live case record](../../reports/phase4-hybrid/nexusops-v1-phase4-release-acceptance-v1-live.jsonl). |
| B1–B6 response boundaries | 6 | 0 | 0 | Controlled assertions for unsupported, deferred, ambiguous, malformed, unresolved entity and invalid parameters. |
| E1–E4 result integrity | 4 | 0 | 0 | Controlled provenance, bounded and empty results, and backend failure. Live Phase 3 and three matching live semantic goal/read pairs corroborate numerical and scope behavior. |
| M1–M5 security and memory | 5 | 0 | 0 | Controlled owner auth/isolation, protected arguments, persistence, lifecycle and evidence/transcript archive tests. |
| H1–H3 provider behavior | 3 | 0 | 0 | Controlled primary, fallback, restoration and distinct unavailability and quota outcomes. This live run observed a real Groq rate limit and Ollama cooldown fallback. Live primary and restoration were previously observed in v15. |
| O1–O4 deployed staged route | 0 | 0 | 4 | Controlled HTTP/ASGI relay checks passed. The deployed V1 endpoint returns 404 and the live MCP tool list omits the V1 read tool. No trusted staged endpoint and service-token binding were available. |
| P1 Phase 3 parity | 1 | 0 | 0 | 105 passed including 90 live, 13 pre-transport and 2 live controlled cases. Ten accepted alias mapping, target, and count coordinates match. See the [Phase 3 evidence](../../reports/phase4-hybrid/nexusops-v1-phase4-closure-phase3-v1.json). |
| Total | 19 | 6 | 4 | No revised cases counted as deferred or unverified. Forecast deferral passed a boundary check and does not establish forecasting. |

Final selected regression across Phase 2–4 contracts, execution, identity, security, memory, transcript, failover and integration: **254 passed, 0 failed, 0 skipped**. This includes 13 new focused checks. No unauthorized writes or cross-owner disclosures were observed in the exercised controlled cases. The initial S5 application response claimed a verified total after the model omitted the SQL exclusion. The total came from Elasticsearch but answered the wrong question. The subsequent exclusion guard blocked execution on the targeted live replay, which still fails semantic acceptance. See the [S5 recheck](../../reports/phase4-hybrid/nexusops-v1-phase4-release-acceptance-v1-exclusion-recheck.jsonl).

S2, S4 and S6 matched their requested read contracts and independent result checks. Each incorrectly included an extra general dialogue act, which the frozen intent-set criterion counts as a miss. S1 and S3 rejected the provider proposal. Exact intent sets and full contracts were each 0/6. The 95% release target therefore remains unmet. These observations support retaining previously verified typed operations and explicitly limiting conversational coverage.

## Runtime configuration and staged gate

The existing Compose project is deployed from a separate release checkout. The UI revision is `d6ccb30e94151e50c0917ebd2b56d2e2e5404d37` and the MCP revision is `bcc9cab79e0ae2ee48e0e097f9ef1c83c66a63bf`. The current UI has no V1 provider settings. From inside that container, `host.docker.internal:11434` returned the installed `qwen3:8b` model, n8n readiness returned HTTP 200, and MCP initialized and listed tools over Streamable HTTP. That live MCP server did not register `nexusops_v1_read`. The existing Groq secret was used only through the approved credentialed MCP transport, which reported rate limiting in the current run.

The Compose configuration now supports explicit V1 opt-in using the existing UI and MCP services. It supplies the approved Groq and Ollama model settings, the verified Ollama address and a V1 quota checkpoint on existing UI state storage. The UI flag defaults to off. Existing environment injection carries the Groq secret and accepts a dedicated V1 MCP service credential. Compose configuration validation passed. The running deployment was inspected only. Elasticsearch verification used read-only requests.

## Reproduction and rollback

Run the selected regression and live checks from the V1 checkout. Use fresh evidence paths for later runs.

```powershell
$phase4Tests = @(rg --files tests | Where-Object { $_ -match 'test_(phase[234]|conversation_session|semantic_execution)' })
python -m pytest @phase4Tests -q -p no:cacheprovider
python -m scripts.verify_phase4_release --output reports/phase4-hybrid/revised-v1-rerun.jsonl
python -m scripts.verify_nexusops_v1_phase3 --docker-reader nexusops-local-mcp-1 --acceptance-output reports/phase4-hybrid/phase3-parity-rerun.json
docker compose -f compose.nexusops-runtime.yaml config --no-interpolate --quiet
```

In the authorized staged deployment window, use the existing protected Compose environment and reviewed images. The operator must supply the Groq secret reference, a dedicated shared `NEXUSOPS_V1_MCP_SERVICE_TOKEN`, a trusted `https://…/mcp` endpoint via `NEXUSOPS_V1_MCP_URL`, and the approved staged grant webhook via `NEXUSOPS_V1_N8N_RENDEZVOUS_URL`. Configure the existing unpublished V1 workflow with the dedicated rendezvous contract and fixed relay URL as described in the [opt-in integration procedure](nexusops-v1-phase4-opt-in-integration.md). Enable `NEXUSOPS_V1_UI_ENABLED=1` for the staged check, use a synthetic enrolled owner and record O1–O4. No existing non-loopback trusted V1 MCP endpoint or staged grant URL was verified, and applying changes to the identified running release services would require the staged configuration and a restart window.

With the staged environment selected and matching images prepared, validate and apply only the two services involved. To roll back, restore the previous image and environment settings, including `NEXUSOPS_V1_UI_ENABLED=0`, then repeat the same two commands. Disable the staged webhook and confirm that the original route answers and V1 discovery returns 404. Keep existing volumes and Elasticsearch indices.

```powershell
docker compose --env-file $stagingEnv -f compose.nexusops-runtime.yaml config --quiet
docker compose --env-file $stagingEnv -f compose.nexusops-runtime.yaml up -d --no-deps --no-build mcp ui
```

Production workflow, UI routing and Elasticsearch data were preserved. Phase 5 has not begun.

## Final-gate focused follow-up (post-cdac26a)

The three earlier live S2/S4/S6 read/evidence matches were rejected by the frozen acceptance because the model appended the catch-all general dialogue label. The gateway now canonicalizes that label only where analytical goals exist and the provider supplies no separate dialogue reply. Actual dialogue content and specific acts, goal fields and constraints are preserved. The router retains sanitized provider diagnostics for structural rejection. S1/S3 remain unresolved until a new live response reveals their precise invalid goal shape; S5's exclusion guard remains mandatory and has not been represented as a successful interpretation.

The unchanged selected regression command returned **258 passed, zero failed/skipped** (four extra controlled canonicalization cases, one dependency deprecation warning); the 51 focused protocol, boundary, failover and opt-in integration cases passed. No live model, user Docker runtime, trusted staged MCP URL, service credential, or grant webhook is available from this development environment. No operational activation or data changes were performed. The six frozen live cases require a fresh full rerun using `scripts.verify_phase4_release`; the four staged gates still require the operator's trusted endpoints and actual network verification according to the existing procedure above. Keep the historical 19 pass / 6 failed / 4 blocked outcome unchanged until new evidence exists. Revised V1 remains OPEN.

## Owner-approved V1 development scope closure

**Phase 4 development: CLOSED FOR V1 (limited, owner-approved scope).** This is a development-scope decision, not a claim that the frozen release acceptance passed or that the new production route is ready.

After the focused follow-up at remote commit `f7c3eb2e80a4888a5ade33465edb90ab48b5521e`, the operator supplied the following final six-case terminal summary. The raw final JSONL was not supplied to the reviewer, so only the reported statuses are recorded, without inferred failure diagnostics, provider attribution or independent evidence values:

| Case | Reported result | Reported turn status |
|---|---|---|
| S1 | FAIL | semantic_failure |
| S2 | PASS | verified |
| S3 | FAIL | semantic_failure |
| S4 | FAIL | partial |
| S5 | FAIL | needs_clarification |
| S6 | PASS | verified |

Final semantic subset: 2/6 pass, 4/6 fail. This does **not** satisfy the frozen 95% exact-semantic threshold. S4's partial status alone does not identify its exact failure cause. These results do not alter prior evidence or convert failures into successful unsupported-capability tests. Prior 258 selected regressions, 105 read-only Phase 3 checks, and 125/300 original measured acceptance cases remain historical observations.

The owner instructed that successfully verified capabilities are retained, while unresolved language interpretation and incomplete advanced behavior are deferred to V1.1. Typed read contracts remain available in their verified form; unrestricted natural-language reliability is not certified. The current boundary responses and exclusion guard remain enforced. The project owner subsequently clarified that the new V1 workflow is intentionally empty: automation is scheduled for Phase 8 and MCP architectural reconstruction for Phase 9. The deployed O1–O4 end-to-end network gates depend on those phases, not on implementing a new workflow in Phase 4. Previously verified isolated authentication/API, relay and typed MCP contract tests are retained. The four deployed gates are **deferred to Phase 8/9**, not passed, and production activation remains prohibited pending their acceptance.

No new runtime behavior, production deployment, data, indices, mappings, or aliases were changed in this closure record. This administrative closure supersedes the earlier OPEN development status under the owner's revised scope, but the historical full/revised semantic acceptance remains unmet and staged operational readiness remains unverified. Phase 5 may begin as a read-only engineering phase upon the owner's instruction; it is not started by this record.
