# Iran source intake audit

Audit date: 2026-11-30

Branch: `nexusops-development`
Inputs: external `NexusOps-Iran-Computer-Engineering-Data-Sources-extracted` folder. The source XLSX and PDFs were not copied into this checkout.

## Job advertisements

The reviewed mapping in `configs/mappings/iran-itjobs-2021.json` accounts for all 13 workbook columns and the XLSX adapter's source-row locator. It preserves the source row as a stable posting ID, validates `Ad date` against the source manifest's August 2019–January 2021 scope, converts valid dates to `YYYY-MM`, and splits `Keywords` on `|` before applying the shared skill alias table. Columns outside the `job_postings` contract are explicitly omitted with a reason.

All 1,300 titles have a retained classification decision: 950 relevant, 109 unrelated, and 241 needing review. The 949 relevant, in-scope rows passed read-only canonical preflight. The other relevant title is source row 832, quarantined with its unchanged date `2911-12-22`; no century or corrected date was inferred. Three other rows (369–371) are also quarantined because their dates precede the manifest's stated start. The report contains those rows and every title decision, including items excluded by the unrelated-role rules.

Preflight result: **949 valid, 0 invalid, `preflight_passed`**. It performed no Elasticsearch write and changed no alias. The source repository does not state a clear license; public redistribution remains unverified.

## Bachelor curriculum PDF

The page-aware table extractor identifies 80 unique coded rows across pages 14–19. The page counts match visual review: 8, 24, 14, 25, 6 and 3. It stores the page, continuous bachelor Computer Engineering scope, course type, code, credits, and raw title-cell text. It does not reverse or promote the damaged Persian text layer into canonical titles. All 80 titles remain in review, so there are **0 canonical-ready curriculum records**.

Two additional named rows on page 18 have no course code and remain in the review report. Two selection-rule rows on that page are not counted as courses. The practical-hour cell for CSE-402 remains unknown; the raw marker and page are retained. The structure and code counts are validated, but the curriculum mapping is not.

## Graduate curriculum PDF

The layout scan found 256 repeated syllabus-form candidates, each with a page locator, English title candidate, raw table cells and a unit candidate. The document combines master's and specialized doctoral scope. The forms do not supply a stable course code or a reliably assignable track/degree at page level, and the 256 forms cannot be reconciled to a source course inventory. Structural and canonical extraction are therefore **not declared valid**; all candidates remain in review.

## Student and outcome scope

No synthetic student/course/outcome records were changed, no student-level records were created, and no new outcome calculations were performed. The bundle's aggregate student count remains context only and was not converted into individual records.

## Machine-readable report and rerun

The full row, quarantine, preflight, PDF-candidate and ambiguity details are in [iran-data-intake-report.json](iran-data-intake-report.json). The report also records source hashes, page counts, title decisions, raw review cells, and explicit no-write status.

Rerun from the repository root with:

```powershell
python scripts/intake_iran_data.py --source-dir 'C:\Users\DearUser\Desktop\پروژه کارشناسی\DataSets\NexusOps-Iran-Computer-Engineering-Data-Sources-extracted'
```

The runner only reads source files, writes the JSON audit report in the checkout, and invokes the existing read-only canonical preflight. It has no Elasticsearch client or publication path.
