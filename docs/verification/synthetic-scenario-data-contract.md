# Synthetic scenario data contract

## Purpose and limits

This package supports product demonstrations of skill demand, curriculum
coverage, skill gaps, curriculum recommendations, and synthetic graduate
outcomes. It is not a sample of the Iranian labor market, a forecast, or an
estimate of Iranian education or employment. Do not use its values for policy,
planning, or population-level conclusions.

No real-source search was used to construct this scenario. Local source
archives remain outside Git.

## Education basis

The publication reuses the explicitly synthetic `NexusOps synthetic education
v2` package (batch `nexusops-iran-synthetic-cohorts-v2`): 1,000 graduates, 111
courses, 8,000 course-graduate links, and 121 skill mappings. The validated
normalized local derivative used for contract validation had SHA-256
`82f9db9fea80ceed4ab9b193b9733ae0acc999b638054119d3b738c49bbcc8f2`.
The separate graduate-candidate generator uses the audit report's count of 256
ambiguous candidates and its digest only. It ignores all candidate text, title,
code, track, type, and credit values. It makes 256 synthetic courses, 256
fictional relationship-only graduates, 256 links, and 512 skill mappings.
Course titles, program, study level, type, credits, and skill assignments are
generated placeholders; no PDF course has been validated. Generated
`graduation_year` values are synthetic integers in the bounded range 2015–2024
and are not claims about real people. No employment outcomes are generated.
The raw candidate audit remains in
`iran-data-intake-report.json`, separate from generated records. Details are in
[`synthetic-graduate-candidate-supplement.json`](synthetic-graduate-candidate-supplement.json).

After this supplement, the locally validated publication totals are 1,256
graduates, 367 courses, 8,256 course-graduate links, 633 skill mappings, and
600 synthetic postings. The posting snapshot has exactly 100 synthetic
postings in each of `software_engineering`, `data_analytics`,
`platform_engineering`, `network_engineering`, `cybersecurity`, and
`applied_research`. This distribution is a product-test design, not an
estimate of actual job prevalence. Publication creates a new immutable Elasticsearch
backing snapshot; it does not rewrite the input archive, previous backing
indices, or real aliases. These totals are projected until a fresh read-only
preflight and publish complete.

## Scenario supplement

`tools.synthetic_scenario.build_synthetic_scenario`, version `2.0.0`, preserves
the 24 original posting IDs and extends the snapshot to 600 clearly labeled
illustrative postings, evenly balanced at 100 per registered job field. The
categories and their distribution are synthetic design choices. Postings use
only skills already present in the synthetic course catalog and mappings.
Their `scenario-XX` periods are sequence labels, not calendar dates. Each
posting and derived mapping has `data_classification=synthetic`, a collection
batch, generator, version, and source description.

Existing mapping rows are reused and enriched in the publication snapshot;
the market-scenario generator creates no graduates, courses, or
course-graduate links. The separate graduate-candidate supplement is described
above. The demo-only metrics are:

- normalized curriculum coverage score = 5 × the share of courses in a
  program listing the skill, with range [0, 5]; this is a score, not a
  percentage;
- market demand = 5 × synthetic posting frequency for the skill divided by
  the maximum frequency in this fixture set, with range [0, 5];
- market gap = synthetic market demand − synthetic course coverage.

These formula values are scenario mechanics, not measured quantities.
The stability report's per-skill values use the same normalized 0–5
curriculum coverage score. In the registered stability experiment, each
seed/size is sampled uniformly across the six synthetic job fields; acceptance
thresholds are unchanged and results describe only synthetic-scenario
stability. See [`synthetic-domain-coverage.json`](synthetic-domain-coverage.json)
for the per-domain counts, denominators, and percentages.

`graduation_year` is an integer dimension that supports filtering, grouping,
and sorting, not an Elasticsearch date field. The analytics engine does not
use a date histogram for this field. The legacy 9999 value is rejected in
synthetic graduation-year filters and is not generated or published; time-like
`activation_month` values remain synthetic sequence labels. Employment and
career-outcome fields for the new fictional graduates remain absent.

## Isolated publication aliases

The publisher targets only the following synthetic aliases:

- `university_graduates_synthetic`
- `university_courses_synthetic`
- `course_graduate_records_synthetic`
- `skill_mapping_synthetic`
- `job_postings_synthetic`

It stages versioned backing indices, checks that any current target contains
synthetic-only documents, and changes the aliases atomically. The old backing
indices are retained. Real aliases are outside the publication action list.

## Validation and operation

Run local archive and Registry validation and write the synthetic domain
coverage report without an Elasticsearch connection:

```powershell
python -m scripts.publish_synthetic_education validate <path-to-v2-archive.zip>
```

With the project's normal local Elasticsearch configuration, inspect cluster
health, current targets, legacy counts, and synthetic-only alias targets before
any write:

```powershell
python -m scripts.publish_synthetic_education preflight <path-to-v2-archive.zip>
```

Only after reviewing a successful preflight, publish the immutable synthetic
snapshot:

```powershell
python -m scripts.publish_synthetic_education publish <path-to-v2-archive.zip>
```

The publisher then audits counts and classification and runs the analytics
scenarios. The skill-trend analysis remains limited when no genuine dated
series exists; it must not infer a trend from sequence labels.
