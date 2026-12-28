# V1 acceptance

- Base commit: `7375750500dd98e70d01a047df705090bb113966`.
- Local correction: `tools/conversation.py` and `tests/test_phase4_release_boundaries.py`. Bare count questions without a bound population now request clarification before model or data access.
- Patch SHA-256 (sorted file paths followed by file contents): `1a394339d04a7a4b02d4c26008fdaaccffe3e88280f3d946fa5d32a750cee466`.
- Python 3.12.16, reference JSONL `NexusOps-Iran-CE-Student-Outcomes-Synthetic-Main-v1.jsonl`: 2,121 passed in one run. The original clean commit passed 2,115 tests before the six added cases.
- Pyright: 0 errors, 0 warnings, 0 informations.
- UI and MCP: healthy, same image `sha256:3b51c92269ff3314c8a4f831e51ad5154a2732460c1068c43545cf27d544df2c`. Image includes the local patch and is not an unmodified build of the base commit.

## Live acceptance

| Case | Result | Request | MCP trace |
|---|---|---|---|
| Python count | 22,029, verified | `38b011e57cb44a4ab106a52851460660` | `b62175ec4b284c01aa8d72f1cd84eb72` |
| Same session, 2024 | 4,399, verified | `3f9f9adc3956477c8423e5c7b4801c09` | `660f4b8cd8064e98b07058731bd1a3d3` |
| Unbound count | clarification, no evidence | `3e8b016277b64414b30b6029317018cf` | none |
| Other owner, same session | HTTP 404 | none | none |

Both counts independently matched Elasticsearch queries on synthetic records with `skills=python`. The follow-up additionally restricted the publication date to 2024. Both searches reported exact totals, zero failed shards and no timeout. A preceding Persian count returned 22,029 with trace `2e7d9ae72d2a4eca9f42022826eac3fb` on the base image.

The published workflow and operational aliases were unchanged. No push was performed. Live acceptance covers the listed cases, not a proof of absence of all defects.

Read-only live verification also passed for semantic execution, registered relationships, the Phase 5 controller and Phase 3 operational acceptance using the existing MCP reader.
