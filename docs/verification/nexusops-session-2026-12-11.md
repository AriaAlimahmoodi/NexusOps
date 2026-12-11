# NexusOps session delivery and acceptance record

This record summarizes operator-reported results from December 2026. Runtime counts describe
the recorded acceptance runs. Code references below identify local revisions reported by the
operator and require the original Git objects for publication.

| Workstream | Recorded result | Reported local code anchors |
| --- | --- | --- |
| Source retention | Removed 19,356 approved documents across 15 physical indexes. Preserved Tehran, national and independent market records. Rehearsed scoped rollback and added ingestion, recovery and serving guards. | `9050a63e`, `f55bc7cc`, `2581d5eb`, `9bc64d4d` |
| Workflow acceptance | Initial isolated suite passed R01–R04. Reconciled cleanup candidate removed the Purdue shortcut and tightened retained university scope. Isolated execution of that candidate was blocked. | `ea65655d`, `b05e732c` |
| Market field audit and intake | Audited real, legacy and synthetic sources. Retained keyword, title and text evidence separately in IranITJobs analytics. Added reviewed streaming publication, a one-worker UI launch path and the dedicated market alias. | `223cd047`, `c86c8e17`, `39a06c6d`, `a2ae9437` |
| Market production dataset | Published V2 with 100,000 synthetic postings, 18 fields and 12 job fields, covering 2020–2025. All five live chat checks passed. The V2 scenario became the unscoped market default. | `39a09ce2`, `ed6e68a9` |
| National education | Audited catalog, rules and witnesses. Published the SCI-107 oscilloscope witness and corrected the CSE-331 Unity citation. Final evidence was 854 rows covering 318 of 336 national program-course pairs. Four live checks passed for the national default and related routing. | `b3799d44`, `7b4ad6f7` |
| Student outcomes | Published the synthetic pilot and then a main dataset with 136,055 records for 12,000 people. Five live checks passed on the main dataset. Added default Persian student-outcome routing and the user confirmed a correct response. | `1ea9d3ed`, `113bcc05`, `8dcae63a`, `c3ee78da`, `beffde48` |
| Curriculum to market matching | Reviewed equivalences across national and market IDs, including Persian variants and IDs such as Power BI and Apache Spark. The user confirmed the join test. | `3474439a` |
| Three-node Elasticsearch | Verified a snapshot and restore rehearsal, deployed HTTPS multi-host support, prepared TLS and a recovery account, then migrated the operating stack. | `b7d164cc`, `7a1d8d8a`, `1754b581` |

## Three-node acceptance

Final snapshot `ha-cutover-20261211-005127`. The destination reached three nodes and green
health. The five operational alias counts were 336 (national catalog), 2 (national rules),
854 (course-skill evidence), 100,000 (synthetic market) and 136,055 (synthetic student outcomes).
One replica was enabled for 22 previously unreplicated application indexes. The original
Elasticsearch container was retained stopped with its data volume.

The UI read all five aliases. MCP read the three education aliases and returned the same
source-side 403 for both the market and student-outcome aliases. These results and live UI
queries were verified before node loss, with one node stopped, and after the node rejoined.
The three nodes share one physical host.

## Source history reconciliation

The GitHub development branch checked at `d30251c97f2094c22e0598d9ca70dd2018291fac`
predates the reported local UI, ingestion and publisher revisions. The reviewed UI patches
depend on source files absent from that GitHub revision. The multi-host patch also differs
from its base. Import the original local commits and inspect their diff and ancestry before
merging these changes. Private rollback files, raw data exports and credential material
belong outside the public repository.
