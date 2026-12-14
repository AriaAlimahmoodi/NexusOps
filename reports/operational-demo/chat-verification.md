# Verified n8n demonstration

Open workflow 4LrG7V023b4xNeHH and select Open chat. The saved workflow uses private editor chat and the direct bearer-authenticated V1 backend. Bind the existing encrypted Header Auth credential when installing the sanitized export.

## Natural-language question bank

| Question | Execution | Model | Answer | Independent Elasticsearch |
| --- | --- | --- | --- | --- |
| Count all synthetic job postings. | 870 | Groq qwen/qwen3.8-27b | 100,000 documents | 100,000 |

Execution 870 ran Workflow Chat, Question, Authenticated V1 Backend, and Answer and Evidence. The response appeared in the editor chat and the node output.

## Remaining checks

- Java chat execution 872 returned infrastructure_failure and no count. The backend returned HTTP 200 with “The language service is unavailable.” Model attribution was absent. The independent count is 1,180. Earlier CLI execution 868 matched that count.
- Historical CLI executions 867 and 869 returned semantic_failure, no evidence, and no model attribution for Python and 2024 respectively. The independent counts are 22,029 and 18,500. Their saved results omit raw proposals and stage diagnostics, so they do not establish which semantic check failed.
- Select, group, rank, registered metrics and relationships, retrieval, analysis, and memory have no verified chat examples in this question bank. The workflow submits each question without a backend session ID.
- The deployed conversation HTTP route accepts question text. The existing typed MCP reader requires its dedicated service credential and server registration. This demo runtime uses local typed reads inside the V1 backend. There is no verified structured-input entry in this workflow.

## Structured branch readiness

The final chat node retains output, status, request ID, source request ID, model attribution and generation model metadata. The encrypted HTTP credential remains bound in n8n. The export excludes the binding. Execution 870 remains the verified chat example from before this metadata update.

Execution 872 stored infrastructure_failure with no provider error or model identity. The configured Groq endpoint is https://api.groq.com/openai/v1 using qwen/qwen3.8-27b. At the follow-up check, Ollama /v1/models returned HTTP 200 and listed qwen3:8b. The shared checkpoint reported zero remaining delay and zero consecutive limits. These current checks do not establish which provider or failure caused execution 872.

The service-only nexusops_v1_read tool accepts a serialized ReadRequest, remaining request budget and deadline. It validates source contracts and excludes protected identity fields. Its client requires HTTPS for non-loopback transport. The existing MCP Docker listener is HTTP on another container and no trusted HTTPS endpoint for this instance was identified. A structured workflow branch and authenticated tool executions remain blocked on that endpoint and dedicated service activation.

Phase 5 metrics and registered relationships use backend controllers above the typed reader. The typed tool does not expose those controllers as operations. Retrieval and analysis can return results through the conversation response when invoked by a supported question. History uses separate bearer-authenticated routes, and follow-ups require the backend-issued owner-bound session ID. No additional controller, structured or memory demonstrations were verified in this update.

## Structured HTTPS demonstrations

Use the Structured Demo manual trigger. Edit the ReadRequest in Structured Analytical Input to choose the dataset, operation and filters. For operational scope, classification is null in the request because the registry fixes it from the dataset. The response exposes effective filters, classification, source, status, trace ID and evidence.

The opt-in Compose overlay uses nginx on the existing Docker network at https://mcp-tls:8443/mcp with no published host port. Use a protected directory containing server.crt, server.key and ca.crt, with the certificate SAN mcp-tls. Set NEXUSOPS_MCP_TLS_DIR and supply the dedicated NEXUSOPS_V1_MCP_SERVICE_TOKEN through the protected deployment environment. Use the current MCP source image with typed reader registration and attach the matching encrypted Header Auth credential to the three HTTPS request nodes. n8n trusts the dedicated CA through NODE_EXTRA_CA_CERTS. The legacy HTTP listener remains on its original port. The live certificate was issued with 90 days of validity.

| Typed case | Execution | Verified result |
| --- | ---: | --- |
| All synthetic postings | 879 | 100,000 |
| Python | 880 | 22,029 |
| Java | 881 | 1,180 |
| Published in 2024 | 882 | 18,500 |
| Group by job field | 883 | 12 matching buckets covering 100,000 documents |
| National curriculum projection | 885 | CSE-101, CSE-102, CSE-103 in the national computer engineering BSc. Total 336, next offset 3. |

Each result matched an independent Elasticsearch query. Curriculum execution 884 reached the authorized reader but the original workflow validator rejected pagination. Execution 885 exposes the page with complete=false. These executions used the saved Manual Trigger via n8n CLI and did not invoke a model.
