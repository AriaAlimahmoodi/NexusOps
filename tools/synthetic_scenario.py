"""Deterministic, explicitly synthetic fixtures for the main analytics demo."""

from __future__ import annotations

from collections import Counter, defaultdict


GENERATOR = "tools.synthetic_scenario.build_synthetic_scenario"
GENERATION_VERSION = "2.0.0"
COLLECTION_BATCH = "nexusops-synthetic-market-curriculum-gap-v2"
POSTINGS_PER_FIELD = 100

# These are illustrative scenario templates, not observations or estimates of
# the Iranian labor market. They deliberately reuse only the v2 curriculum's
# synthetic skill vocabulary.
POSTING_TEMPLATES = (
    ("Software Engineer", "software_engineering", 6,
     ("software-engineering", "algorithms", "databases")),
    ("Data Analyst", "data_analytics", 5,
     ("data-analysis", "databases", "algorithms")),
    ("Platform Engineer", "platform_engineering", 4,
     ("software-engineering", "operating-systems", "distributed-systems")),
    ("Network Engineer", "network_engineering", 4,
     ("networking", "distributed-systems", "cybersecurity")),
    ("Security Engineer", "cybersecurity", 3,
     ("cybersecurity", "networking", "operating-systems")),
    ("Research Assistant", "applied_research", 2,
     ("research-methods", "data-analysis", "algorithms")),
)


def build_synthetic_scenario(courses, skill_mappings, *, source_sha256):
    """Return synthetic job postings and derived metrics for existing mappings.

    No course, graduate, or course/graduate link rows are created here. The
    v2 package remains their sole source. Existing skill/course mapping rows
    are copied and enriched in memory in a new immutable publication snapshot;
    the source archive and any previous Elasticsearch backing indices remain
    untouched.
    """
    if not isinstance(source_sha256, str) or len(source_sha256) != 64:
        raise ValueError("source_sha256 must be a 64-character SHA-256 hex digest")

    course_rows = [dict(row) for row in courses]
    mapping_rows = [dict(row) for row in skill_mappings]
    if not course_rows or not mapping_rows:
        raise ValueError("The v2 course and skill-mapping datasets must be non-empty")

    course_skills = {
        skill
        for course in course_rows
        for skill in course.get("skills", [])
        if isinstance(skill, str) and skill.strip()
    }
    mapped_skills = {
        row.get("skill_id") or row.get("skill")
        for row in mapping_rows
    }
    selected_skills = {
        skill
        for _, _, _, skills in POSTING_TEMPLATES
        for skill in skills
    }
    if not selected_skills <= course_skills or not selected_skills <= mapped_skills:
        missing = sorted(selected_skills - (course_skills & mapped_skills))
        raise ValueError(f"Scenario skills lack v2 curriculum/mapping support: {missing}")

    postings = []
    sequence = 1
    for title, job_field, repeat, skills in POSTING_TEMPLATES:
        for local_number in range(1, repeat + 1):
            posting_id = f"NS-SYN-POST-{sequence:03d}"
            scenario_period = f"scenario-{((sequence - 1) % 6) + 1:02d}"
            postings.append({
                "posting_id": posting_id,
                "posting_title": f"[SYNTHETIC SCENARIO] {title} {local_number:02d}",
                "job_field": job_field,
                "activation_month": scenario_period,
                "skills": list(skills),
                "raw_skill_labels": list(skills),
                "skill_count": len(skills),
                "country": "IR",
                "data_classification": "synthetic",
                "collection_batch": COLLECTION_BATCH,
                "generation_version": GENERATION_VERSION,
                "generator": GENERATOR,
                "source": (
                    "Synthetic scenario only; generated from the synthetic v2 "
                    f"skill vocabulary (source SHA-256={source_sha256}); not a real posting"
                ),
                "time_granularity": "synthetic_scenario_sequence",
            })
            sequence += 1
    for title, job_field, repeat, skills in POSTING_TEMPLATES:
        for local_number in range(repeat + 1, POSTINGS_PER_FIELD + 1):
            posting_id = f"NS-SYN-POST-{sequence:03d}"
            scenario_period = f"scenario-{((sequence - 1) % 6) + 1:02d}"
            postings.append({
                "posting_id": posting_id,
                "posting_title": f"[SYNTHETIC SCENARIO] {title} {local_number:02d}",
                "job_field": job_field,
                "activation_month": scenario_period,
                "skills": list(skills),
                "raw_skill_labels": list(skills),
                "skill_count": len(skills),
                "country": "IR",
                "data_classification": "synthetic",
                "collection_batch": COLLECTION_BATCH,
                "generation_version": GENERATION_VERSION,
                "generator": GENERATOR,
                "source": (
                    "Synthetic scenario only; generated from the synthetic v2 "
                    f"skill vocabulary (source SHA-256={source_sha256}); not a real posting"
                ),
                "time_granularity": "synthetic_scenario_sequence",
            })
            sequence += 1

    postings_by_skill = Counter(
        skill for posting in postings for skill in posting["skills"]
    )
    max_postings = max(postings_by_skill.values())
    courses_by_program = defaultdict(list)
    for course in course_rows:
        courses_by_program[course["program_id"]].append(course)

    enriched_mappings = []
    seen_pairs = set()
    for row in mapping_rows:
        course = next(
            (item for item in course_rows if item["course_id"] == row["course_id"]),
            None,
        )
        if course is None:
            raise ValueError(f"Mapping references an unknown course: {row.get('course_id')}")
        if course["program_id"] != row["program_id"]:
            raise ValueError(f"Mapping program differs from its course: {row.get('mapping_id')}")
        skill = row.get("skill_id") or row.get("skill")
        if skill not in course.get("skills", []):
            raise ValueError(f"Mapping skill is absent from the referenced course: {row.get('mapping_id')}")
        pair = (row["program_id"], skill, row["course_id"])
        if pair in seen_pairs:
            raise ValueError(f"Duplicate source skill/course mapping: {pair!r}")
        seen_pairs.add(pair)

        program_courses = courses_by_program[row["program_id"]]
        covered_courses = sum(
            skill in item.get("skills", []) for item in program_courses
        )
        coverage = round(5.0 * covered_courses / len(program_courses), 2)
        demand = round(5.0 * postings_by_skill.get(skill, 0) / max_postings, 2)
        enriched = dict(row)
        enriched.update({
            "course_coverage": coverage,
            "market_demand": demand,
            "market_gap": round(demand - coverage, 2),
            "generation_version": GENERATION_VERSION,
            "generator": GENERATOR,
            "source": (
                "Synthetic derived metric; course coverage from the v2 synthetic "
                "course skill lists and market demand from this synthetic posting "
                f"scenario (source SHA-256={source_sha256})"
            ),
        })
        enriched_mappings.append(enriched)

    return {
        "job_postings": postings,
        "skill_mapping": enriched_mappings,
        "metadata": {
            "data_classification": "synthetic",
            "collection_batch": COLLECTION_BATCH,
            "generation_version": GENERATION_VERSION,
            "generator": GENERATOR,
            "market_scope": "illustrative scenario; not an estimate of Iran",
            "source_sha256": source_sha256,
            "counts": {
                "job_postings": len(postings),
                "job_postings_by_field": {
                    field: sum(row["job_field"] == field for row in postings)
                    for _, field, _, _ in POSTING_TEMPLATES
                },
                "reused_and_enriched_skill_mappings": len(enriched_mappings),
                "new_courses": 0,
                "new_graduates": 0,
                "new_course_graduate_links": 0,
            },
        },
    }
