"""Create synthetic records from ambiguous graduate-curriculum candidates.

Candidate text, title candidates, codes, tracks, course types, and credits are
intentionally ignored. The only input derived from the audit report is its
candidate count and digest, which make the supplement reproducible and
traceable without treating unverified PDF extraction as evidence.
"""

from __future__ import annotations

from collections import Counter


GENERATOR = "tools.synthetic_candidate_records.build_synthetic_candidate_records"
GENERATION_VERSION = "1.0.0"
COLLECTION_BATCH = "nexusops-synthetic-graduate-candidates-v1"
PROGRAM_ID = "SYN-PROG-COMPUTER-ENGINEERING-POSTGRADUATE"
STUDY_LEVEL = "synthetic_postgraduate_unspecified"
GRADUATION_YEAR_MIN = 2015
GRADUATION_YEAR_MAX = 2024


def build_synthetic_candidate_records(candidate_count, skills, job_postings, *, audit_sha256):
    """Generate schema-shaped course, graduate, link, and skill-map records."""
    if isinstance(candidate_count, bool) or not isinstance(candidate_count, int) or candidate_count <= 0:
        raise ValueError("candidate_count must be a positive integer")
    if not isinstance(audit_sha256, str) or len(audit_sha256) != 64:
        raise ValueError("audit_sha256 must be a 64-character SHA-256 digest")

    vocabulary = sorted({skill for skill in skills if isinstance(skill, str) and skill.strip()})
    if len(vocabulary) < 2:
        raise ValueError("At least two curriculum skills are required")
    posting_frequency = Counter(
        skill for posting in job_postings for skill in posting.get("skills", [])
    )
    max_frequency = max(posting_frequency.values(), default=1)

    courses = []
    graduates = []
    links = []
    mappings = []
    course_skill_counts = Counter()

    for ordinal in range(1, candidate_count + 1):
        first = (ordinal - 1) % len(vocabulary)
        second = (first + 3) % len(vocabulary)
        assigned_skills = [vocabulary[first], vocabulary[second]]
        course_id = f"SYN-GRAD-COURSE-{ordinal:04d}"
        graduate_id = f"SYN-GRAD-GRADUATE-{ordinal:04d}"
        course_name = f"[SYNTHETIC] Graduate Systems Course {ordinal:04d}"
        course_category = "synthetic_postgraduate_curriculum"
        course_type = "synthetic_elective"

        courses.append({
            "course_id": course_id,
            "course_name": course_name,
            "course_category": course_category,
            "course_type": course_type,
            "study_level": STUDY_LEVEL,
            "credits": 3,
            "skills": assigned_skills,
            "program_id": PROGRAM_ID,
            "country": "IR",
            "data_classification": "synthetic",
            "collection_batch": COLLECTION_BATCH,
            "generation_version": GENERATION_VERSION,
            "generator": GENERATOR,
            "source": (
                "Synthetic course generated from candidate count only; no PDF title, code, "
                "track, type, credit, or raw text was accepted as evidence; "
                f"audit report SHA-256={audit_sha256}"
            ),
        })

        graduates.append({
            "graduate_id": graduate_id,
            "major": "Synthetic Computer Engineering",
            "graduation_year": (
                GRADUATION_YEAR_MIN
                + (ordinal - 1) % (GRADUATION_YEAR_MAX - GRADUATION_YEAR_MIN + 1)
            ),
            "study_level": STUDY_LEVEL,
            "institution": "Synthetic Institution",
            "program_id": PROGRAM_ID,
            "year_calendar": "synthetic_scenario",
            "country": "IR",
            "employment_status": "synthetic_not_applicable",
            "additional_skills": assigned_skills,
            "data_classification": "synthetic",
            "collection_batch": COLLECTION_BATCH,
            "generation_version": GENERATION_VERSION,
            "generator": GENERATOR,
            "source": (
                "Fictional relationship endpoint generated for the synthetic course demo; "
                f"not a real person or outcome; audit report SHA-256={audit_sha256}"
            ),
        })

        links.append({
            "record_id": f"SYN-GRAD-LINK-{ordinal:04d}",
            "course_id": course_id,
            "course_name": course_name,
            "graduate_id": graduate_id,
            "program_id": PROGRAM_ID,
            "country": "IR",
            "related_skills": assigned_skills,
            "data_classification": "synthetic",
            "collection_batch": COLLECTION_BATCH,
            "generation_version": GENERATION_VERSION,
            "generator": GENERATOR,
            "source": "Synthetic course-graduate relationship; no individual source data",
        })

        for skill_number, skill in enumerate(assigned_skills, start=1):
            course_skill_counts[skill] += 1
            mappings.append({
                "mapping_id": f"SYN-GRAD-MAP-{ordinal:04d}-{skill_number}",
                "skill_id": skill,
                "skill": skill,
                "course_id": course_id,
                "course_name": course_name,
                "program_id": PROGRAM_ID,
                "country": "IR",
                "source_phrase": "synthetic skill-to-course assignment",
                "course_coverage": 0.0,
                "market_demand": round(
                    5.0 * posting_frequency.get(skill, 0) / max_frequency, 2
                ),
                "market_gap": 0.0,
                "data_classification": "synthetic",
                "collection_batch": COLLECTION_BATCH,
                "generation_version": GENERATION_VERSION,
                "generator": GENERATOR,
                "source": (
                    "Synthetic skill assignment; demand metric derives only from the "
                    f"24-posting synthetic fixture; audit report SHA-256={audit_sha256}"
                ),
            })

    for mapping in mappings:
        coverage = round(5.0 * course_skill_counts[mapping["skill_id"]] / candidate_count, 2)
        mapping["course_coverage"] = coverage
        mapping["market_gap"] = round(mapping["market_demand"] - coverage, 2)

    return {
        "university_courses": courses,
        "university_graduates": graduates,
        "course_graduate_records": links,
        "skill_mapping": mappings,
        "metadata": {
            "data_classification": "synthetic",
            "collection_batch": COLLECTION_BATCH,
            "generation_version": GENERATION_VERSION,
            "generator": GENERATOR,
            "candidate_count_used": candidate_count,
            "candidate_text_used": False,
            "audit_sha256": audit_sha256,
            "counts": {
                "university_courses": len(courses),
                "university_graduates": len(graduates),
                "course_graduate_records": len(links),
                "skill_mapping": len(mappings),
            },
        },
    }
