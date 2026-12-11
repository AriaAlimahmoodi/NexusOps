# Elasticsearch HA cutover

This directory records the three-node Compose topology and the Windows operator cutover.
Use a maintenance window and pause jobs that write directly to Elasticsearch until acceptance.
The cutover assumes an existing healthy `nexusops-local` stack, the registered source snapshot
repository `nexusops_local_rehearsal`, and the separately provisioned HA TLS and recovery
files under the operator's local NexusOps directory. Never commit those files or credentials.

The UI and MCP images must already support the verified HTTPS `ELASTICSEARCH_HOSTS` setting.
The UI must run with one worker. Copy the two HA Compose YAML files into the existing
Compose project directory. Keep both that directory and the snapshot repository paths available.

```powershell
.\cutover.ps1 -ComposeRoot $ComposeRoot -SnapshotDirectory $SnapshotDirectory -WhatIf
.\cutover.ps1 -ComposeRoot $ComposeRoot -SnapshotDirectory $SnapshotDirectory
```

The script takes a final snapshot, verifies document-count and alias parity, compares authenticated
UI and MCP reads against the source, then tests live UI questions with one node stopped and again
after it rejoins. Acceptance requires `PASS: CUTOVER COMPLETE` with three nodes and green health.
Retain the generated Compose overrides and the stopped original data volume. All three nodes
share the same Docker host. The test covers loss of one Elasticsearch node.

The accepted operator script was v5. This copy parameterizes the Compose and snapshot paths
for repository use. That packaging change has not been rerun on Windows.
