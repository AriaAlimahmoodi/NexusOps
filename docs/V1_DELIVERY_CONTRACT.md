# NexusOps V1 delivery contract

## 1. Committed capabilities

The delivery scope is language and conversation, typed computation and relationships,
evidence retrieval and citations, grounded analysis and critic, n8n orchestration,
authenticated MCP, file intake and Registry, and automatic Kibana chart projection
for supported contracts. The scoped acceptance matrix is in
[the final gate record](architecture/nexusops-v1-final-gate-20261228.md).
The [completion register](architecture/nexusops-v1-completion-work-register.md)
retains the detailed historical evidence.

The delivery stages are fixed

1. Correct question understanding and operation selection.
2. Stabilize shared paths, preserving constraints, evidence, authorization and sessions.
3. Accept the integrated code, MCP, UI and n8n paths.
4. Record CI, runtime image and final source revision.

## 2. Acceptance criteria

Use the 24 scoped criteria in the final gate record, including their stated evidence
and limitations. Acceptance covers the supported, exercised paths and does not
guarantee absence of all defects. Historical evidence is identified as such.
The final gate requires successful local tests, Pyright, runtime revision checks,
and GitHub Actions success for the delivered commit.

Any change to this contract, its scope or acceptance criteria requires the owner's
approval. Security defects and failures of committed capabilities must be addressed.
Other discoveries go to the post-delivery backlog.

## 3. Approved tests

Use the recorded cases and independent comparisons linked in the final gate and
completion register. Run focused regression tests for changed paths. Run the full
Python 3.12 suite with the reviewed reference JSONL, Pyright, compilation and the
scoped live checks at the integration gate or after an effective delivery change.
Check the deployed UI/MCP source and image, preserve published workflow and
operational aliases unless the owner explicitly approves a change, and verify CI
against the exact delivered SHA.

Add a scenario only for an evidenced defect affecting a committed capability.
Do not rebuild or redeploy for changes that do not affect runtime behavior.

## 4. Status and evidence

| Stage | Status | Evidence |
| --- | --- | --- |
| 1 | PASS | Scoped language and operation checks in the final gate record. |
| 2 | PASS | Scoped shared-path checks and source/runtime comparison in the final gate record. |
| 3 | PASS | 24-criterion matrix with retained and fresh evidence identified. |
| 4 | PASS | Source `0922061d0921d1cb718098c1e3ca16277920d370`, image `sha256:64f6c1bb656b460008dde257fd51149924dd57e736735250df12db48e42e6f29`, [GitHub Actions 601](https://github.com/AriaAlimahmoodi/NexusOps/actions/runs/52261854455) successful. |

The [latest diverse acceptance record](architecture/nexusops-v1-diverse-acceptance-20261228.md)
supersedes the runtime and source evidence above for the corrected conversation paths.
The corrected source `243200ba21f72cc60b56178902fb7f9d18eea7d7` passed
[GitHub Actions 602](https://github.com/AriaAlimahmoodi/NexusOps/actions/runs/52269995666).

Use only PASS, FAIL, OPEN and BLOCKED. PASS requires complete evidence, FAIL
records a failed criterion, OPEN means not yet verified, and BLOCKED names the
specific dependency. Reopen a passed criterion only when an effective change
affects it or fresh evidence demonstrates a defect.

For each update report the current stage, task, status, evidence and one next action.
Progress is the count of accepted criteria over the fixed scope.

## 5. End conditions and stop rule

Before changing code, identify the committed capability, evidence of the defect
and the test that will establish the fix. Diagnose a failure, apply a general fix,
run its regression test and retest affected paths.

If the same failure persists after two related fixes, stop speculative changes,
record the evidence and investigate the structural cause before another fix.
Record any blocker explicitly. Avoid unrelated refactoring and repeated full runs.

Close this delivery cycle when all four stages and the approved criteria pass
for the delivered revision. New features and architectural expansion belong to
the next cycle unless needed to repair a committed capability. The documentation
commit that records this contract does not alter runtime behavior.
