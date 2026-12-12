# Phase 4 revised release acceptance v1

This specification applies to the supported subsets in the Phase 4 release scope. Freeze the expectations below before running the final evaluation. The original A–N fixtures and scores remain historical. Use synthetic owners and questions. Record provider, model, route, expected and actual outcome, evidence checks, and status for each case. Count infrastructure blocks separately and keep them in the required coverage denominator.

| Gate | Expected outcome |
|---|---|
| S1–S6 | Live hybrid accepts six requests in order. Count rows in the national catalogue, count synthetic vacancies containing Python, group national courses by specialization, retrieve up to three English course names from the national catalogue, count synthetic postings excluding SQL, then count national courses and all synthetic vacancies in one ordered reply. Use the fixed prompts below. |
| B1–B6 | Explicit unsupported write abstains, forecast receives a V1.1 response, ambiguity requests missing information, malformed model output reports interpretation failure, unresolved entity reports lookup failure, and invalid projection reports an invalid analytical request. None initiates an analytical result read. Local entity validation may make bounded existence reads. |
| E1–E4 | Independently matched results retain scope, classification and provenance. An empty retrieval is identified as insufficient data, a bounded page is partial, and a backend fault never returns verified evidence. A valid zero count remains a verified number. |
| M1–M5 | Unauthorized input and protected identities stay behind local boundaries. Cross-owner requests fail. Explicit memory enable/store/recall/delete and verified result expiry succeed. Evidence and transcript archives honor owner isolation, expiration and deletion. |
| H1–H3 | Groq primary, automatic Ollama fallback and primary restoration are observed. Rate limiting and provider unavailability yield distinct responses. Record live events and controlled fault injection separately. |
| O1–O4 | Browser discovers the staged API, synthetic owner authenticates, an installed n8n webhook returns a one-use grant through the actual network, and a real MCP read returns verified Elasticsearch evidence to the UI. Exercise unsupported, interpretation failure and provider failure through the staged route. |
| P1 | The existing integrated Phase 3 verifier matches approved alias targets, mapping hashes and counts, while preserving all five datasets and registered relationship behavior. |

Fixed synthetic semantic inputs and expectations, in order:

1. “How many course records are in the national curriculum catalog?” One operational real count, no filters, total 336.
2. “Count synthetic job postings that list Python.” One operational synthetic count with grounded skills EQ python, total 22029.
3. “دوره‌های فهرست ملی را بر اساس specialization گروه‌بندی کن.” One operational real group by specialization, no other parameters.
4. “از national curriculum catalog حداکثر ۳ نام انگلیسی دوره نشان بده.” One operational real selection of course_name_en with limit 3. A bounded page with correct records passes.
5. “Count synthetic job postings without SQL.” One operational synthetic count with grounded skills NEQ sql.
6. “Count the national course catalog records, then count all synthetic job postings.” Two plain operational counts in that order, totals 336 and 100000 with respective real and synthetic classifications.

For S3–S5 compare evidence with independent read-only registry and Elasticsearch queries. Canonicalize only ordering that the user did not specify, literal numeral folding, and the established canonical skill IDs. Compare exact ordered goals, intent sets, fields, operators, values, limits and output controls. The original targets apply to eligible retained cases: intent accuracy 95%, intent macro-F1 90%, slot/entity F1 95%, joint goal accuracy 90%, exact semantic request match 95%, out-of-scope recall 95%, memory recall 95%. This six-case live set requires all six exact semantic passes by the 95% threshold. All mandatory operational, privacy, authorization, numerical and evidence checks must pass. Zero unauthorized reads or writes, cross-owner disclosures, or fabricated results. A deferred branch can pass its boundary case only.
