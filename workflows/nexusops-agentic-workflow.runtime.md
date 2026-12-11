# NexusOps production chat workflow

The source template reproduces the published 55-node workflow for
NexusOps-Agentic-Workflow. The accepted source version was
34aaa76a-a6c2-4e3e-ac3c-73f2551a857a.

The operational topology is Persian UI -> n8n production chat trigger ->
MCP at mcp:8001 -> Elasticsearch. When redeploying the existing instance,
retain the n8n data volume and the existing NEXUSOPS_N8N_CHAT_URL value.
The existing published workflow remains available from that volume.

For a fresh instance, import the template as a draft. Bind an existing
Groq API credential to Groq Planner Model, Groq Chat Model, and Groq
Analysis Critic Model. Publish the workflow and set NEXUSOPS_N8N_CHAT_URL
to the production URL from the deployed chat trigger, using the internal
n8n hostname and port when called from the UI container. Verify a chat
request reaches the operational MCP tool and returns a trace ID.

The template omits deployment-specific credential references and the
live chat trigger identifier. Keep runtime URLs and API keys in the
deployment environment.
