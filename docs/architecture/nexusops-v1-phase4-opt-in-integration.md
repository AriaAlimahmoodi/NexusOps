# Opt-in Phase 4 operational integration

The published route remains POST /api/chat. The optional V1 app now advertises POST /api/v1/chat to the browser. The browser asks for an enrolled owner token only in opt-in mode, keeps it in the password field, and clears the displayed transcript and session ID when the token or route changes. V1 and legacy session IDs remain separate. The browser never falls back to the legacy workflow after a V1 error.

## Staging configuration

Use the existing application state and Phase 4 owner enrollment with synthetic staging owners. The V1 app factory is tools.persian_ui.app:create_v1_app. It needs NEXUSOPS_UI_STATE_FILE, NEXUSOPS_V1_QUOTA_CHECKPOINT and the existing explicit V1 understanding model settings.

The existing MCP server registers nexusops_v1_read only when NEXUSOPS_V1_MCP_SERVICE_TOKEN is supplied. Configure the V1 app with the same dedicated service credential and NEXUSOPS_V1_MCP_URL. The MCP client attaches the service credential as an HTTP header. It never gives that credential to a model or includes it in an MCP tool argument. Configure HTTPS for non-loopback connections. Both sides validate a typed Phase 3 read request. The server denies protected identity fields in projections, filters, facets, group keys, calendar fields, metrics and sorts. The client preserves the shared backend read budget and checks returned coordinates, classification and registered source. Transport failures consume the remaining budget to avoid silently retrying an ambiguous read. Public relationship lookups continue to use the current V1 relationship implementation and its shared read budget.

The optional NEXUSOPS_V1_N8N_RENDEZVOUS_URL is a separate staged webhook, distinct from the existing /chat webhook. The app allows it only when V1 MCP is configured. The staging workflow's contract has three steps.

1. Accept a POST body containing exactly one opaque grant.
2. POST the same JSON object to the V1 app's fixed /api/v1/chat/relay endpoint. The workflow waits for its 204 response.
3. Return a 204 to the initiating V1 app request after the callback completes.

The workflow can map the body with an n8n JSON expression equivalent to {{ { grant: $json.body.grant } }}. Configure its HTTP Request target as a fixed staging URL. Disable saving execution payloads on the staged workflow. The app authenticates the owner before contacting n8n and again before interpreting the question. n8n receives neither the owner token nor the question, session ID, answer or analytical evidence. A grant can be redeemed once within 15 seconds and is stored in memory. The initiating and redeeming requests therefore need the same V1 app process. The relay is capped at eight outstanding requests. An expired, reused or missing grant cannot initiate a conversation or read.

## Verification and rollback

Run python -m pytest -q tests/test_phase4_opt_in_integration.py tests/test_phase4_completion.py. Four opt-in integration checks and ten completion regressions passed. The integration checks exercised feature discovery, unauthenticated denial before downstream activity, protected field rejection, MCP Streamable HTTP over ASGI, shared budget exhaustion, the n8n rendezvous contract through a fixture, constraint retention, grant reuse denial, and verified response delivery.

A separate read-only smoke used the same staged chain with an in-process n8n fixture, a controlled model gateway, real MCP Streamable HTTP over ASGI, and the existing Elasticsearch reader. Operational catalogue and synthetic postings returned independently established totals 336 and 100000. The grant returned 204 on first use and 404 on repeat. This did not invoke the installed n8n webhook or the deployed MCP app's network endpoint.

The configured V1 app can omit NEXUSOPS_V1_N8N_RENDEZVOUS_URL to use direct V1 HTTP. Omitting NEXUSOPS_V1_MCP_URL uses the locally composed Phase 3 access. The legacy app factory exposes no V1 discovery or relay. No workflow was activated or modified and the live route was preserved. The remaining operator task is to configure the approved existing draft as a dedicated staged webhook, select its trusted endpoint and service credential, and authorize a non-production network verification with synthetic owners. Production activation and complete live Phase 4 acceptance remain separate gates.
