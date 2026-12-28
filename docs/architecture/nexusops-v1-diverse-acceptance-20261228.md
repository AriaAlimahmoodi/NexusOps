# V1 bounded diverse acceptance — 2026-12-28

## Scope and revision

The fixed [delivery contract](../V1_DELIVERY_CONTRACT.md) and the 24 criteria in
the [previous gate](nexusops-v1-final-gate-20261228.md) define acceptance.
No operational aliases or published workflow definitions were changed.
Temporary test owners and their own stored state were removed after the UI checks.
The chart projection used the dedicated chart index.

Source base `80c5bf54cae782b1ec07a24f37a9ace4148442e6` plus the three
conversation files in this change. UI and MCP were healthy on
`nexusops-app:v1-diverse-f0eb153bb8ad`, image
`sha256:e03d14edf97284c0065e0d8f4812a572345985c92b39e514d4830d6a657615b6`.
The source patch digest was
`f0eb153bb8ad7561d677a32241b5824178f5de0ce80c21ed37cf1c9769a97367`.
SHA-256 of each of `tools/conversation.py`, `tools/conversation_constraint_evidence.py`
and `tools/conversation_semantics.py` matched the local source byte-for-byte in both
containers. The image is a local layered build, not an image built from the later
commit containing the acceptance records.

## Fresh live evidence

The [diverse UI run](../../reports/v1-diverse-final-gate-20261228.json) passed
8/8 cases. It checks the authenticated UI API, not browser rendering. Independent
Elasticsearch queries checked exact counts, classification, time windows, ranking
order and shard completeness. Full request, session and trace IDs are in the JSON.

| Case | Independent result | Verdict |
| --- | --- | --- |
| Persian Git count | 15,090 | PASS |
| English Java count | 1,180 | PASS |
| Persian SQL count | 14,852 | PASS |
| Persian SQL 2023 follow-up | 2,911 | PASS |
| English Java 2022 follow-up | 273 | PASS |
| Unbound Persian count | clarification, no evidence | PASS |
| Other owner accessing a session | HTTP 404, no evidence | PASS |
| Persian top ten skills | exact ordered buckets, chart present | PASS |

The [memory run](../../reports/v1-diverse-memory-20261228.json) passed saved-style
application and second-owner isolation. The [n8n run](../../reports/v1-diverse-n8n-chat-20261228.json)
passed execution 1232 on workflow `NE75N5tmkwbWNOsk`, active revision
`1058fac6-a4ba-4e2d-ae7b-431cda86b437`. Chat Trigger and HTTP Request were
present in the execution history, and backend request `2ec66eb67c7542b5a41428b7ce44a257`
returned 1,180, matching the independent Java count. MCP trace
`ad5ef0e5cd6c4b60978d4c83fe63ee5b`.

Read-only checks on the final MCP runtime passed for
[typed reads](../../reports/v1-diverse-stable-semantic_execution-20261228.json),
[relationships](../../reports/v1-diverse-stable-semantic_relationships-20261228.json),
[controller](../../reports/v1-diverse-stable-phase5_controller-20261228.json), and
[skill ranking](../../reports/v1-diverse-stable-phase5_skill_ranking-20261228.json).
The earlier gate and [completion register](nexusops-v1-completion-work-register.md)
retain the accepted retrieval, citation, empty/partial evidence, bilingual analysis,
critic, workflow error and file/registry publication evidence. These historical
executions were not rerun. Browser rendering and a fresh file publication were not
tested in this gate.

## Corrections and code gate

Live failures exposed lost literal skill filters, unbound pronouns treated as new
counts, missing year refinements and a Persian number word rejected as a ranking
limit. The fixes retain explicit constraints, clarify unbound requests and validate
literal ranking limits. Focused tests passed. Full Python 3.12 suite with the
reviewed reference JSONL passed **2,150** tests without skips. Compilation passed.
Pyright 1.1.414 reported **0 errors, 0 warnings**. The CI workflow now also runs
the pinned Pyright check. [GitHub Actions 602](https://github.com/AriaAlimahmoodi/NexusOps/actions/runs/52269995666)
completed successfully for source `243200ba21f72cc60b56178902fb7f9d18eea7d7`.

## Decision

All four stages pass within the fixed scope using the fresh checks and retained
evidence identified above. The source commit and CI run are recorded above.
No claim of absence of all defects is made.
