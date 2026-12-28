"""Compute explicit synthetic job-field coverage from the validated snapshot."""

from __future__ import annotations

from tools.synthetic_scenario import (
    GENERATION_VERSION,
    POSTING_TEMPLATES,
)


JOB_FIELDS = tuple(field for _, field, _, _ in POSTING_TEMPLATES)


def _percent(count: int, denominator: int) -> float | None:
    if denominator == 0:
        return None
    return round(100.0 * count / denominator, 4)


def _measure(count: int | None, denominator: int, unit: str) -> dict:
    return {
        "count": count,
        "denominator": denominator if count is not None else None,
        "percent": _percent(count, denominator) if count is not None else None,
        "unit": unit,
    }


def build_domain_coverage_report(rows_by_dataset: dict[str, list[dict]]) -> dict:
    """Relate postings to courses by shared skills and graduates by course links."""
    required = {
        "job_postings",
        "university_courses",
        "university_graduates",
        "course_graduate_records",
        "skill_mapping",
    }
    missing = required - set(rows_by_dataset)
    if missing:
        raise ValueError(f"Domain coverage requires datasets: {sorted(missing)}")

    postings = rows_by_dataset["job_postings"]
    courses = rows_by_dataset["university_courses"]
    graduates = rows_by_dataset["university_graduates"]
    links = rows_by_dataset["course_graduate_records"]
    mappings = rows_by_dataset["skill_mapping"]
    unknown_fields = {
        str(row.get("job_field") or "<missing>") for row in postings
    } - set(JOB_FIELDS)
    if unknown_fields:
        raise ValueError(
            f"Synthetic postings use unregistered job fields: {sorted(unknown_fields)}"
        )

    skill_vocabulary = {
        skill
        for course in courses
        for skill in course.get("skills", [])
        if isinstance(skill, str) and skill.strip()
    }
    denominators = {
        "synthetic_postings": len(postings),
        "curriculum_skill_vocabulary": len(skill_vocabulary),
        "university_courses": len(courses),
        "university_graduates": len(graduates),
        "course_graduate_records": len(links),
        "skill_mapping_records": len(mappings),
    }
    domains = []
    for job_field in JOB_FIELDS:
        domain_postings = [
            row for row in postings if row.get("job_field") == job_field
        ]
        domain_skills = {
            skill
            for row in domain_postings
            for skill in row.get("skills", [])
            if isinstance(skill, str) and skill.strip()
        }
        has_postings = bool(domain_postings)
        related_courses = [
            course for course in courses
            if domain_skills.intersection(course.get("skills", []))
        ] if has_postings else []
        related_course_ids = {course["course_id"] for course in related_courses}
        related_links = [
            link for link in links
            if link["course_id"] in related_course_ids
        ] if has_postings else []
        related_graduate_ids = {link["graduate_id"] for link in related_links}
        related_mappings = [
            mapping for mapping in mappings
            if mapping["course_id"] in related_course_ids
            and mapping.get("skill_id", mapping.get("skill")) in domain_skills
        ] if has_postings else []

        domains.append({
            "job_field": job_field,
            "status": "present" if has_postings else "no_synthetic_postings",
            "synthetic_postings": _measure(
                len(domain_postings),
                denominators["synthetic_postings"],
                "posting records; percent denominator is all synthetic postings",
            ),
            "unique_skills": _measure(
                len(domain_skills) if has_postings else None,
                denominators["curriculum_skill_vocabulary"],
                "distinct skill IDs; percent denominator is the full synthetic curriculum skill vocabulary",
            ),
            "related_courses": _measure(
                len(related_courses) if has_postings else None,
                denominators["university_courses"],
                "distinct course IDs sharing at least one domain skill; percent denominator is all synthetic courses",
            ),
            "related_graduates": _measure(
                len(related_graduate_ids) if has_postings else None,
                denominators["university_graduates"],
                "distinct graduate IDs linked to a related course; percent denominator is all synthetic graduates",
            ),
            "related_course_graduate_records": _measure(
                len(related_links) if has_postings else None,
                denominators["course_graduate_records"],
                "distinct course-graduate link records for related courses; percent denominator is all synthetic links",
            ),
            "related_skill_mapping_records": _measure(
                len(related_mappings) if has_postings else None,
                denominators["skill_mapping_records"],
                "skill-mapping records for a related course and domain skill; percent denominator is all synthetic mappings",
            ),
        })

    return {
        "report_version": 1,
        "classification": "synthetic",
        "scope": "synthetic job-field coverage only; not a labor-market estimate",
        "generator_version": GENERATION_VERSION,
        "relationship_method": {
            "posting_to_skill": "distinct skills on synthetic postings in each job_field",
            "skill_to_course": "course.skills intersects that job_field's distinct posting skills",
            "course_to_graduate": "course_graduate_records links whose course_id is related",
            "skill_mapping": "mapping course_id is related and mapping skill_id is a domain skill",
            "unavailable_rule": (
                "For a job_field with no synthetic postings, dependent skill/course/"
                "graduate/link/mapping measures are null (unavailable), not zero."
            ),
        },
        "denominators": denominators,
        "domains": domains,
    }
