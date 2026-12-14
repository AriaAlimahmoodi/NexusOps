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
