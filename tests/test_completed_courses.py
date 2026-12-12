from scripts.generate_completed_courses import BSC, BSC_HASH, generate


def test_generation_reproducible_and_requires_time_for_prerequisite():
    profile = dict(person_id="S1", program_id=BSC, degree="bachelor", enrolled_on="2022-01-01")
    status = {**profile, "status": "active", "record_id": "status", "observed_on": "2022-07-01"}
    courses = [
        dict(program_id=BSC, course_id=cid, study_level="bachelor", course_type="core_required",
             credits=credits, source_document_sha256=BSC_HASH, source_url="https://example.org/curriculum")
        for cid, credits in (("CSE-104", 3), ("CSE-105", 1))
    ]
    rows, _ = generate([profile], [status], courses, [])
    assert rows == generate([profile], [status], courses[::-1], [])[0]
    assert [r["course_id"] for r in rows] == ["CSE-104"]
    assert rows[0]["completed_on"] == "2022-07-01"
    status["status"] = "graduated"
    assert generate([profile], [status], courses, [])[0] == []
