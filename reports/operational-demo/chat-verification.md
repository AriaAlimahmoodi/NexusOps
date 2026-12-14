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

## Phase 5 controller demonstrations

Run Controller Demo after editing Controller Input. The payload contains the operation, registered ID and version, typed ReadRequest anchor and up to two half-open date periods. Use canonical skill and exact program/course identifiers in the filters. An operational anchor leaves classification null so the registry determines it. Inspect Controller Result for the original controller status, metric version, evidence, limitations and traces. Use the existing encrypted MCP Header Auth binding on the controller branch HTTP nodes after importing the sanitized workflow.

The existing authenticated HTTPS endpoint exposes a service-only adapter registered under the same token gate as the typed reader. It calls SemanticExecution with the existing default shared budget and the registered metric and relationship implementations. Reference scopes have no demo adapter access. The operational execution compiler is authoritative for unsupported combinations. The running demo image uses a local container overlay of the adapter annotation and evidence-serialization fixes. For a reproducible restart or replacement build the MCP image from this committed source.

| Contract or example | Execution | Workflow output | Independent Elasticsearch reference |
| --- | ---: | --- | --- |
| Python demand count | 886 | 22,029 | 22,029 |
| Python demand share | 887 | 22.029% | 22,029 / 100,000 |
| Python market frequency share | 888 | 6.9419846847% | 22,029 / 317,330 |
| Python documented market-curriculum gap | 889 | 3.0729370657 percentage points | 100 × (22,029 / 317,330 − 13 / 336) |
| Python documented course coverage | 890 | Rejected before execution | 13 documented memberships out of 336 |
| Peak publication year, 2020–2025 | 891 | 2023 | 20,000 postings in the largest year bucket |
| Top skill pair | 892 | git and rest api, 8,187 | Same pair and count |
| CSE-112 mean satisfaction | 894 | 3.4281 | 3.4281 from deduplicated feedback |
| Course to skill evidence | 896 | One CSE-112 membership, circuit_simulation and digital_design | Same membership and two approved skill witnesses |
| Skill evidence to market | 897 | Python, 13 documented course keys, 22,029 matching postings | 13 distinct approved course keys and 22,029 matching postings |
| Distinct people as of 2024-12-31 | 898 | 13,222 | 13,222 from latest eligible synthetic status records |
| Observed employment rate, 2025 cohort | 899 | 44.3% at six months, unavailable at twelve months | Same observed denominators and results |

The standalone coverage controller expects a skill_id filter on its catalog anchor. The authoritative catalog read contract rejects that field. The independent 13/336 result and the coverage component of the gap do not constitute a standalone workflow pass. Initial outcome executions 893 and 895 failed JSON serialization of tuple-keyed evidence. The adapter now returns those entries as key/value records. No bearer returned forbidden during live verification. All other operational metrics lack demonstrated workflow cases in this update. Other registered relationships remain outside the compiler's public controller allowlist.

The six original structured reads passed again in 900–905. The curriculum page retained next offset 3 and the original bounded result semantics. Chat execution 906 reached the original Chat Trigger and backend, but returned a semantic clarification with no model attribution or count. The successful chat example remains execution 870. Structured results provide no natural-language acceptance.

## Unified Persian form

Open http://localhost:15678/form/nexusops-v1-demo and sign in with an n8n account that can execute workflow 4LrG7V023b4xNeHH. Use localhost because it is the configured n8n authentication origin. Select a numbered preset and submit, or select تنظیم دستی and enter the execution mode and its applicable fields. End dates are exclusive. The date for distinct people is the exclusive observation cutoff. Existing chat and manual triggers remain available in the editor.

The form routes to the existing HTTPS reader, authenticated controller, or V1 chat endpoint and renders their results through Form Ending. Presets encode inputs only. The sanitized export omits credentials and imports inactive. Before publishing a fresh import, bind the existing UI bearer and MCP bearer to the relevant HTTP nodes and keep n8n user authentication and execute-permission enforcement enabled.

Anonymous GET redirected to n8n authorization. All 18 preset mappings were checked locally. The browser reached the localhost n8n sign-in screen, so no signed-in form submission has been accepted or compared to Elasticsearch in this update. Earlier verified execution IDs apply to the original branches.

### Published form acceptance

All presets were submitted through the signed-in published form. The 17 structured results and the custom input result matched independent Elasticsearch queries or calculations. The natural-language preset rendered a safe clarification, so it remains a failed numerical acceptance case.

| Preset | Execution | Displayed result |
| --- | ---: | --- |
| 01 Chat count | 925 | Semantic failure, clarification. Expected 100,000. |
| 02 All postings | 922 | 100,000 |
| 03 Python postings | 908 | 22,029 |
| 04 Java postings | 923 | 1,180 |
| 05 Postings in 2024 | 909 | 18,500 |
| 06 Job-field grouping | 910 | All 12 bucket counts matched |
| 07 Curriculum fields | 911 | Three matching rows, total 336, next offset 3, incomplete page |
| 08 Python demand count | 912 | 22,029 |
| 09 Python demand share | 913 | 22.029% |
| 10 Python market frequency share | 914 | 6.9419846847% |
| 11 Python market-curriculum gap | 915 | 3.0729370657 percentage points |
| 12 Peak year | 916 | 2023 |
| 13 Top skill pair | 917 | git and rest api, 8,187 postings |
| 14 Distinct people | 924 | 13,222 |
| 15 CSE-112 mean satisfaction | 918 | 3.4281 |
| 16 Observed employment rate | 919 | 44.3% at six months, unavailable at twelve |
| 17 Course to skill evidence | 920 | CSE-112 and two matching approved skill witnesses |
| 18 Skill evidence to market | 921 | 13 Python course keys and 22,029 postings out of 100,000 |
| Custom read, count, git | 926 | 15,090 synthetic postings, with the exact git filter visible |

The independent job-field check compared every bucket key and count. The curriculum check compared all three projected program/course pairs and the total. The relationship checks compared the approved witness skill IDs, the full set of documented Python course keys, and posting counts. Numeric metric checks used the independent existing verifier queries or direct Elasticsearch counts. No workflow or Elasticsearch data changes were needed for this verification.
