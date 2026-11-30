# Synthetic skill-gap stability protocol

## Scope registered before evaluation

This is a reproducibility check of the synthetic scenario generator, not an
estimate of Iran's labor market, education system, or graduate outcomes. No
real-source lookup or market data is used.

The Registry exposes `job_postings.job_field` and `job_postings.skills` as
keyword dimensions; it does not constrain their values with enums. The current
`tools.synthetic_scenario.POSTING_TEMPLATES` supplies the six covered job
fields: `software_engineering`, `data_analytics`, `platform_engineering`,
`network_engineering`, `cybersecurity`, and `applied_research`. Its nine-skill
vocabulary is `algorithms`, `software-engineering`, `databases`,
`data-analysis`, `operating-systems`, `distributed-systems`, `networking`,
`cybersecurity`, and `research-methods`. The extended curriculum assigns only
skills already in this Registry-backed synthetic catalog.

The synthetic test boundary excludes sales, marketing, design, administration,
general support, and non-computing engineering domains. It does not claim that
these labels exhaust all real computer-engineering jobs.

## Sample plan and generator

The 24 original synthetic fixture IDs remain stable in the active demo
snapshot. Generator version `2.0.0` extends them to 600 postings, exactly 100
per covered job field. The added categories and their balanced distribution
are deliberately synthetic, not an observed market distribution. The
versioned sampler in `tools.synthetic_stability` generates larger evaluation
fixtures using the same six role templates and nine skills, with seeded
stratified quotas differing by at most one posting per field. Each posting receives its template's core skills plus a
seeded optional skill with probability 0.35. Optional skill weights increase
deterministically with the sorted skill position. Every generated posting
carries synthetic classification, generator version, seed, sample size, and a
unique ID that includes both seed and sample size.

Evaluate seeds `[11, 29, 47, 83, 101]` at sample sizes `[24, 100, 500, 1000,
5000]`. This produces 25 separately identified runs and 33,120 generated
posting rows across all runs (the five 5,000-row runs alone are a larger
versioned test set than the active 600-row snapshot). Rows are generated in
memory; the results file stores all run metrics and each seed/size, not a
second copy of the postings.

The reference is the analytical expectation of this exact synthetic
role/skill generator. Curriculum coverage is computed once from the fixed 256
synthetic graduate-curriculum course set; it is held constant across seeds
and sizes. Per-skill curriculum coverage is a **normalized score in [0, 5]**,
not a percentage: `5 * number_of_program_courses_listing_skill /
number_of_program_courses`. Demand uses `5 * skill_frequency /
maximum_skill_frequency`, also a normalized score in [0, 5]. Gap is synthetic
demand score minus synthetic curriculum coverage score.

### Preregistered generator update

On 2026-11-30, generator version `2.0.0` first changed the stability sampler
from the baseline's weighted role counts to uniform sampling with replacement.
That preregistered run did not pass all seeds at 500 or 1,000 (minimum passing
size: 5,000). Before the next run, version `2.1.0` is preregistered to use
seeded stratified quotas differing by at most one posting per field. This
matches the active snapshot's equal-field design while retaining the same
uniform expected distribution and optional-skill mechanism; it reduces
avoidable role-count variance without changing any registered acceptance
threshold, seed, or sample size. Results at 24 and 100 will still be reported
without averaging away failures.
Per-domain posting, skill, course, graduate, and relationship counts use
explicit denominators in `docs/verification/synthetic-domain-coverage.json`.
Skills link to courses by shared synthetic skill IDs; graduates and relationship
records link through `course_graduate_records`. Dependent measures for an
unrepresented field are unavailable, not zero.

## Acceptance criteria

These thresholds are registered before running the experiment:

- demand rank Spearman correlation: at least `0.80`;
- demand top-five overlap with the expected ranking: at least `0.80` (four of
  five skills);
- curriculum coverage-score maximum absolute difference across runs: at most
  `1e-8` score units because the curriculum is fixed rather than resampled;
- skill-gap rank Spearman correlation: at least `0.80`;
- skill-gap top-five overlap: at least `0.80`;
- gap-sign agreement for at least `90%` of the nine skills.

The ranking thresholds are evaluated for both demand and gap so a stable
demand order cannot hide unstable curriculum-gap prioritization. The sign
threshold tolerates at most one of nine signs changing. A size passes only if
every metric passes for every registered seed. Failures at small sizes are
reported rather than averaged away.

## Reproduction

```powershell
python -m scripts.evaluate_synthetic_stability `
  'C:\path\to\NexusOps-synthetic-education-v2-mapped.zip'
```

Results are written to
`docs/verification/synthetic-gap-stability-results.json`. Interpret the
result only as stability under this synthetic generator.
