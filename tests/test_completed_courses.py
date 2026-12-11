from scripts.generate_completed_courses import BSC, BSC_HASH, generate
from tools.computational_engine import completed_course_coverage as coverage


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


def test_path_uses_exact_join_and_returns_null_for_unknown(monkeypatch):
    base = dict(program_id=BSC, degree_episode_id="episode")
    path = [{**base, "course_id": "A", "credits": 3}, {**base, "course_id": "B", "credits": 1}]
    evidence = [
        dict(program_id=BSC, course_id="A", skill_id="git", term_status="explicit_textual_mention"),
        dict(program_id="other", course_id="B", skill_id="git", term_status="explicit_textual_mention"),
    ]
    def read(_, index, query, *args):
        if index == coverage.EVIDENCE:
            return iter(evidence)
        return iter([] if "terms" in query["bool"]["filter"][0] else path)

    monkeypatch.setattr(coverage, "read", read)
    unknown = coverage.completed_required_path(None, "S1", "Git")
    assert unknown["unknown_course_ids"] == ["B"] and unknown["credit_coverage"]["result"] is None
    evidence.append(dict(program_id=BSC, course_id="B", skill_id="git", term_status="reviewed_absent"))
    known = coverage.completed_required_path(None, "S1", "Git")
    assert known["course_coverage"]["result"] == 50 and known["credit_coverage"]["result"] == 75
