# V1 delivery stabilization gate — 2026-12-28

## Scope and revision

Source at start of verification: `bc2cbfc67805c8a89db7625fe067c59c15483c7b` on `nexusops-v1`.
UI and MCP are healthy on image `sha256:64f6c1bb656b460008dde257fd51149924dd57e736735250df12db48e42e6f29`.
The deployed copies of `tools/conversation_constraint_evidence.py` and
`tools/agent/v1_mcp_access.py` match HEAD after line-ending normalization in both containers.
The image is the previously recorded composition, with base revision
`014287bb39df9c8589491cf5858d9a2cf1788610` and patch digest
`da074dc9cd97495cee3e362f2c77d53f54161679f7424505f0f0a9374ebdf9d8`.
The working tree contains unrelated local files. They were not included in this verification record.

## Acceptance evidence

The scoped delivery register contains the accepted historical evidence. The following
matrix distinguishes retained evidence from checks repeated against the current runtime.

| Criterion | Evidence |
| --- | --- |
| 1 Persian understanding | Retained diverse live acceptance, Persian Python count. |
| 2 English understanding | Retained SQL count and follow-up in diverse live acceptance. |
| 3 Follow-up constraints | Retained Python/year acceptance and focused regression tests in the full suite. |
| 4 Clarification | Retained live ambiguous question, no evidence returned. |
| 5 Session isolation | Retained scoped delivery and owner/session evidence in the completion register. |
| 6 Owner isolation | Retained other-owner HTTP 404 in diverse live acceptance. |
| 7 Memory | Retained live Phase 4 acceptance in the completion register. |
| 8 Personalization | Retained live Phase 4 acceptance in the completion register. |
| 9 Typed count | Retained n8n 1136, complete single synthetic record. |
| 10 Registered metric | Retained n8n 1149, 22,029 / 100,000 = 22.029%. |
| 11 Ranking | Fresh read-only skill-ranking verifier passed against independent Elasticsearch aggregation. |
| 12 Registered relationship | Fresh semantic relationship verifier passed, trace 815794a462744a129f46a8c750aeec3c. |
| 13 Retrieval | Fresh semantic execution verifier passed, trace f3d0c6aa786e4e06ae155442a490ed70. |
| 14 Citations | Retained n8n 1076 and fresh bounded source lookup in the stabilization record. |
| 15 Empty result | Retained n8n 1074 and independent zero-count evidence. |
| 16 Incomplete evidence | Retained four controlled rejection cases in the completion register. |
| 17 Persian analysis | Retained n8n 1026. |
| 18 English analysis | Retained n8n 1098. |
| 19 Critic | Retained actual controlled rejection, n8n 1247. |
| 20 Safe MCP error | Retained n8n 1155. |
| 21 Chat orchestration | Retained n8n 993, 1129 and 1002, and published execution 1161. |
| 22 File review/publication | Retained n8n 1153 and 1154, with receipt. |
| 23 Registry and readback | Retained active 1.0.0, MCP trace a0021db901684ea49aba6db0dc556194 and n8n 1156. |
| 24 Automatic chart projection | Fresh UI chat request 85dd7b070d22444280ac159c7be0b016 wrote ten chart rows. Scoped chart-reader and independent source aggregation matched labels, counts, order and synthetic filter. Both had zero failed shards and no timeout. Browser rendering was not inspected in this gate. |

Fresh controller verification passed all cases in `scripts/verify_nexusops_v1_phase5_controller.py`.
The fresh relationship check matched CSE-122 witness keys and Python counts of 13 courses
and 22,029 postings. The fresh retrieval check matched 336 real curriculum records and
85,148 synthetic market records for its configured queries.

## Final tasks

- 3.1 — Scoped acceptance evidence accounted for above. Historical n8n and model evidence
  was reused as agreed; it was not rerun as a new n8n execution.
- 4.1 — PASS. Python 3.12 full suite with reviewed reference JSONL, 2,138 passed,
  one pytest warning, no skips. Local CI compile step passed.
- 4.2 — PASS. Pyright zero errors and zero warnings.
- 4.3 — PASS for healthy UI/MCP and normalized source comparison of the two corrected files.
- 4.4 — Scoped documentation record. No unrelated working-tree changes included.
- 4.5 — Local CI equivalent passed. GitHub push run 600 succeeded for remote
  `014287bb39df9c8589491cf5858d9a2cf1788610`. Remote branch still points to that SHA.
  GitHub reported no push workflow runs for `bc2cbfc67805c8a89db7625fe067c59c15483c7b`.
  Remote CI for the new source remains pending until an authorized push.

No published workflow or operational alias was changed. Chart projection writes were
restricted to the dedicated chart-results index. The earlier failed verification attempt
used the UI's create-only identity for a read and received 403. The successful comparison
used the existing scoped chart-reader key. No privileges were expanded.

See [the completion register](nexusops-v1-completion-work-register.md) and
[the previous stabilization record](nexusops-v1-stabilization-20261228.md).
