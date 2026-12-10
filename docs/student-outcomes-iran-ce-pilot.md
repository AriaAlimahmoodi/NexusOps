# Iran CE synthetic student outcomes pilot

This is a local, proposed dataset called `student_outcomes_synthetic_iran_ce`. Its proposed physical index is `student_outcomes_synthetic_iran_ce__v1`. The strict mapping is in `configs/mappings/student-outcomes-iran-ce-v1-mapping.json`. The generated UTF-8 JSONL contains one full source document per line. A future indexer should use each `record_id` as its Elasticsearch `_id`. One person can have many documents.

Reproduce from the repository root with:

```powershell
python -B -m scripts.generate_student_outcomes_iran_ce 'D:\Downloads\NexusOps-Iran-CE-Student-Outcomes-Synthetic-Pilot-v1.jsonl'
```

Choose a fresh output filename if a file already exists. The generator also writes a summary with the digest, counts, and local query answers. The versioned configuration pins the seed, quotas, window, national reference pairs, document digests, and V2 market vocabulary. It makes no Elasticsearch calls.

## Record grain and time

- `student_profile`: one record per synthetic person, observed at the first day in scope for that person. Self-reported skill IDs describe a synthetic profile and do not establish national syllabus evidence.
- `student_status`: one observation per person on the opening boundary, successive six-calendar-month term anchors, and the terminal or window-close date where applicable. These are synthetic anchors, not official academic term calendars. For status as of a date, filter by the date first, take the latest observation per person, and then group by degree and status.
- `course_feedback`: one score on a 1–5 scale per person and selected exact national program-course pair. Gregorian H1/H2 labels group the responses. Report the respondent count alongside an average.
- `graduate_outcome`: one graduation record at horizon zero, then one scheduled row per eligible 6- and 12-month horizon. A horizon is eligible when its due date is on or before December 31, 2025. A missing follow-up retains the scheduled date and has no follow-up observation, employment status or time-to-job. An observed follow-up distinguishes no job observed from a dated first job. Employment in the pilot assumes that a job persists from the first observed job through later horizons.

Dates use the proleptic Gregorian calendar. Calendar-month addition preserves day of month and clamps to the last day when needed. Durations in days are end date minus start date. Earlier enrollment is allowed, and all record observation dates are within 2020-01-01 through 2025-12-31, inclusive. Horizon zero identifies the graduation record and is never a substitute for missing timing.

The 72 bachelor, 36 master’s and 12 doctoral people, enrollment durations, timing and frequency of follow-up, employment transitions, scores and careers are synthetic assumptions. Graduate and course-graduate train datasets were not used. Doctoral plans are research-area based and advisor reviewed. Doctoral graduates record at least four required courses from the matching MSc specialization across the MSc/PhD period as a synthetic aggregate. No doctoral course feedback is generated because the reviewed doctoral source does not supply a fixed course catalog or an exact doctoral course key. The national rule is sourced to grad-cse.pdf, pp. 12–13.

## Publication and explicit chat

Validate the exact pilot without opening an Elasticsearch connection:

```powershell
python -B -m scripts.publish_student_outcomes_iran_ce 'D:\Downloads\NexusOps-Iran-CE-Student-Outcomes-Synthetic-Pilot-v1.jsonl'
```

The publisher verifies the fixed digest, creates only a dedicated versioned backing index, uses create-only bulk batches, and compares every stored document ID and body plus the strict mapping before adding the read-only alias. An already active identical pilot is verified and reused. An unexpected destination or leftover staging index blocks publication. The live execution flag is `--publish`, reserved for separately approved publication. Before running it, verify scoped writer permissions and reader access for the Persian UI.

In the Persian UI, explicitly enter `student_outcomes_synthetic_iran_ce` as the dataset ID. The three supported analyses use the latest status eligible on the requested date, the latest response per person for the exact national BSc/CSE-112 pair, and separate eligible, observed, employed, no-job-observed and missing counts at each requested cohort's 6- and 12-month horizon. Ties in observation dates use record ID as a deterministic secondary ordering. These analyses do not change defaults.

## Main 12,000-person scenario

Generate and validate the main file and its summary locally:

```powershell
python -B -m scripts.audit_student_outcomes_main 'D:\Downloads\NexusOps-Iran-CE-Student-Outcomes-Synthetic-Main-v1.jsonl'
```

The versioned [main scenario](../configs/mappings/student-outcomes-iran-ce-main-v1.json) references the existing national and V2 vocabularies, but has its own seed, IDs, batch, quotas, timing ranges and distributions. Its generator independently samples timelines, excludes any coincident pilot timeline by rotating the enrollment day within the same month, and leaves the original pilot bytes reproducible. It samples career outcomes independently of posting frequencies. The job-field label and self-reported skills are consistent with the V2 vocabulary. Self-reported skills are still profile data, separate from syllabus evidence.

Scheduled horizons outside the observation window have no outcome row. The summary derives their not-yet-eligible counts from the graduation cohort minus scheduled rows. Eligible missing follow-ups, observed follow-ups with no job, and observed jobs remain separate. The employment report retains the synthetic first-job persistence assumption.

The local audit reads the generated JSONL back through the strict validator, independently computes reference answers with SQLite, and compares all three selected-dataset Persian chat handlers against those answers. The main file uses a separate exact-input contract. Validate it without any Elasticsearch connection:

```powershell
python -B -m scripts.publish_student_outcomes_iran_ce 'D:\Downloads\NexusOps-Iran-CE-Student-Outcomes-Synthetic-Main-v1.jsonl' --main
```

The main contract pins the input digest, generation revision, batch, population and record counts. It validates one person at a time from a private SQLite spool. With separate live approval, `--main --publish` verifies the exact current pilot, creates one strict versioned index using create-only bulk batches, and verifies all staged IDs and bodies using bounded multi-get batches plus the total count. It then rechecks the pilot before atomically moving the read-only alias. An already active identical main version is verified and reused. An unexpected destination or leftover staging index blocks promotion until reviewed. The original pilot index remains available.

Selected chat resolves an exact national program and course before counting feedback. A course with no registered response returns a null mean and zero respondents. Follow-up summaries distinguish not yet eligible from eligible but missing. Employment rates use observed follow-ups as the denominator and are unavailable when there are no observed follow-ups.
