from hashlib import sha256

from tools.synthetic_scenario import (
    COLLECTION_BATCH,
    GENERATION_VERSION,
    GENERATOR,
    build_synthetic_scenario,
)


def _inputs():
    skills = [
        "software-engineering", "algorithms", "databases", "data-analysis",
        "operating-systems", "distributed-systems", "networking",
        "cybersecurity", "research-methods",
    ]
    courses = [{
        "course_id": "SYN-COURSE-001",
        "course_name": "Synthetic Scenario Course",
        "program_id": "SYN-PROGRAM-001",
        "skills": skills,
    }]
    mappings = [{
        "mapping_id": f"SYN-MAP-{number:03d}",
        "skill_id": skill,
        "skill": skill,
        "course_id": "SYN-COURSE-001",
        "course_name": "Synthetic Scenario Course",
        "program_id": "SYN-PROGRAM-001",
        "country": "IR",
        "source": "synthetic test input",
        "source_phrase": skill,
        "data_classification": "synthetic",
        "collection_batch": "synthetic-test-v2",
    } for number, skill in enumerate(skills, start=1)]
    return courses, mappings


def test_scenario_build_is_deterministic_and_explicitly_synthetic():
    courses, mappings = _inputs()
    digest = sha256(b"synthetic v2 test archive").hexdigest()

    first = build_synthetic_scenario(courses, mappings, source_sha256=digest)
    second = build_synthetic_scenario(courses, mappings, source_sha256=digest)

    assert first == second
    assert len(first["job_postings"]) == 600
    assert first["metadata"]["counts"]["job_postings_by_field"] == {
        "software_engineering": 100,
        "data_analytics": 100,
        "platform_engineering": 100,
        "network_engineering": 100,
        "cybersecurity": 100,
        "applied_research": 100,
    }
    assert len(first["skill_mapping"]) == len(mappings)
    assert first["metadata"]["counts"]["new_courses"] == 0
    assert first["metadata"]["counts"]["new_graduates"] == 0
    assert first["metadata"]["counts"]["new_course_graduate_links"] == 0
    assert first["metadata"]["collection_batch"] == COLLECTION_BATCH
    assert first["metadata"]["generation_version"] == GENERATION_VERSION

    posting_ids = set()
    for row in first["job_postings"]:
        assert row["data_classification"] == "synthetic"
        assert row["collection_batch"] == COLLECTION_BATCH
        assert row["generation_version"] == GENERATION_VERSION
        assert row["generator"] == GENERATOR
        assert "not a real posting" in row["source"]
        assert row["posting_id"] not in posting_ids
        posting_ids.add(row["posting_id"])
        assert row["skill_count"] == len(row["skills"])

    for row in first["skill_mapping"]:
        assert row["data_classification"] == "synthetic"
        assert row["generation_version"] == GENERATION_VERSION
        assert row["generator"] == GENERATOR
        assert 0 <= row["course_coverage"] <= 5
        assert 0 <= row["market_demand"] <= 5
        assert abs(row["market_gap"] - (row["market_demand"] - row["course_coverage"])) <= 1e-6


def test_scenario_rejects_skills_without_curriculum_and_mapping_support():
    courses, mappings = _inputs()
    courses[0]["skills"].remove("algorithms")
    try:
        build_synthetic_scenario(
            courses,
            mappings,
            source_sha256=sha256(b"synthetic").hexdigest(),
        )
    except ValueError as error:
        assert "lack v2 curriculum/mapping support" in str(error)
    else:
        raise AssertionError("unsupported skills must fail the scenario preflight")
