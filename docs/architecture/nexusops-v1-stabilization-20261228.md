# V1 stabilization acceptance — 2026-12-28

Base revision `014287bb39df9c8589491cf5858d9a2cf1788610`.
The deployed image contains the scoped local patch described below. The base revision alone does not reproduce it.

## Runtime and scope

- UI and MCP are healthy on image `sha256:64f6c1bb656b460008dde257fd51149924dd57e736735250df12db48e42e6f29`.
- Source patch SHA-256 `da074dc9cd97495cee3e362f2c77d53f54161679f7424505f0f0a9374ebdf9d8` is calculated over sorted file paths, a NUL separator and file bytes.
- Only UI and MCP were recreated. The published n8n workflow and operational aliases were left unchanged.
- Preserve the earlier evidence in `reports/v1-diverse-live-acceptance.md` and `reports/v1-final-acceptance-20261228.md`.

## Corrections

- `tools/conversation_constraint_evidence.py` recovers explicitly bounded category rankings and exact quoted retrieval scopes against registered fields. Conflicting identifiers remain subject to strict validation.
- `tools/agent/v1_mcp_access.py` restores typed composite group keys after JSON transport. Invalid key shapes fail closed.
- Focused regression tests are in `tests/test_v1_category_rank_recovery.py` and `tests/test_v1_mcp_group_wire.py`.
- Full Python 3.12.16 suite with the reviewed reference JSONL passed 2,138 tests with one pytest warning. Pyright reported zero errors and zero warnings.

## Live checks

| Check | Verdict | Request | MCP trace |
| --- | --- | --- | --- |
| Top 10 skills | PASS, complete | `526b52184f994f6c87b78b757bdb659c` | `58750fbdcc03423fb97d88b365de9890` |
| Explicit document-count ranking | PASS, complete | `df0e11776b7142169202f711ad18b8f0` | `0dac367cecd94b6c95fe897a72161b6a` |
| FPGA evidence in CSE-113 | PASS, bounded source lookup | `963b185331e04da9b15b309031932c5f` | `108ef166601f4647a58eded6fa5f3aaa` |

Both rankings matched all ten independently queried Elasticsearch keys, counts and ordering for synthetic job postings. The independent search had zero failed shards and no timeout. The source lookup returned `bs-cse.pdf`; an independent read of the registry-resolved alias found three CSE-113 records, including FPGA references, with source pages 72–73, zero failed shards and no timeout. This verifies the cited source, not a broader claim about the entire curriculum.

The live checks used the authenticated UI chat API and its configured MCP access. They do not establish browser rendering or a new n8n execution. No workflow publication or alias modification was performed.
