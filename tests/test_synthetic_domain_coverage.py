from tools.synthetic_domain_coverage import JOB_FIELDS, build_domain_coverage_report


def test_domain_coverage_reports_explicit_denominators_and_unavailable_domains():
    rows = {
        "job_postings": [
            {"job_field": "software_engineering", "skills": ["algorithms"]},
            {"job_field": "software_engineering", "skills": ["algorithms", "databases"]},
        ],
        "university_courses": [
            {"course_id": "C1", "skills": ["algorithms"]},
            {"course_id": "C2", "skills": ["databases"]},
        ],
        "university_graduates": [
            {"graduate_id": "G1"},
            {"graduate_id": "G2"},
        ],
        "course_graduate_records": [
            {"course_id": "C1", "graduate_id": "G1"},
            {"course_id": "C2", "graduate_id": "G2"},
        ],
        "skill_mapping": [
            {"course_id": "C1", "skill_id": "algorithms"},
            {"course_id": "C2", "skill_id": "databases"},
        ],
    }

    report = build_domain_coverage_report(rows)
    by_field = {item["job_field"]: item for item in report["domains"]}
    software = by_field["software_engineering"]

    assert tuple(by_field) == JOB_FIELDS
    assert software["synthetic_postings"] == {
        "count": 2,
        "denominator": 2,
        "percent": 100.0,
        "unit": "posting records; percent denominator is all synthetic postings",
    }
    assert software["unique_skills"]["count"] == 2
    assert software["related_courses"]["count"] == 2
    assert software["related_graduates"]["count"] == 2
    assert software["related_course_graduate_records"]["count"] == 2
    assert software["related_skill_mapping_records"]["count"] == 2

    absent = by_field["applied_research"]
    assert absent["status"] == "no_synthetic_postings"
    assert absent["synthetic_postings"]["count"] == 0
    assert absent["synthetic_postings"]["percent"] == 0.0
    assert absent["unique_skills"]["count"] is None
    assert absent["related_courses"]["count"] is None
    assert absent["related_graduates"]["count"] is None
