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
Publication creates a new immutable Elasticsearch backing snapshot; it does
not rewrite the input archive, previous backing indices, or real aliases.

## Scenario supplement

`tools.synthetic_scenario.build_synthetic_scenario`, version `1.0.0`, creates
24 clearly labeled illustrative posting fixtures using only skills already
present in the synthetic course catalog and mappings. Their `scenario-XX`
periods are sequence labels, not calendar dates. Each posting and derived
mapping has `data_classification=synthetic`, a collection batch, generator,
version, and source description.

Existing mapping rows are reused and enriched in the publication snapshot;
the generator creates no graduates, courses, or course-graduate links. The
demo-only metrics are:

- course coverage = 5 × the share of courses in a program listing the skill;
- market demand = 5 × synthetic posting frequency for the skill divided by
  the maximum frequency in this fixture set;
- market gap = synthetic market demand − synthetic course coverage.

These formula values are scenario mechanics, not measured quantities.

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

Run local archive and Registry validation without an Elasticsearch
connection:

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
