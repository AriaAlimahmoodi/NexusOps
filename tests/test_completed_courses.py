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
    base = dict(program_id=BSC, degree_episode_id="episode", person_id="S1", data_classification="synthetic")
    metadata = {**base, "record_type": "academic_path", "path_completeness": "complete"}
    path = [
        {**base, "record_type": "academic_course_attempt", "record_id": "A-row", "catalog_program_id": BSC,
         "course_id": "A", "credits": 3, "attempt_status": "completed",
         "requirement_category": "fixed_required", "choice_group": "fixed_specialist"},
        {**base, "record_type": "academic_course_attempt", "record_id": "B-row", "catalog_program_id": BSC,
         "course_id": "B", "credits": 1, "attempt_status": "completed",
         "requirement_category": "required_choice", "choice_group": "mandatory_choice"},
        {**base, "record_type": "academic_course_attempt", "record_id": "C-row", "catalog_program_id": BSC,
         "course_id": "C", "credits": 4, "attempt_status": "completed",
         "requirement_category": "required_choice", "choice_group": "specialist_elective"},
        {**base, "record_type": "academic_course_attempt", "record_id": "D-row", "catalog_program_id": BSC,
         "course_id": "D", "credits": 2, "attempt_status": "completed",
         "requirement_category": "elective", "choice_group": "msc_specialty_elective"},
    ]
    component = {**base, "record_type": "academic_component", "record_id": "project-row",
                 "component_id": "project", "component_type": "project", "credits": 2,
                 "component_status": "completed", "requirement_category": "fixed_required"}
    evidence = [
        dict(program_id=BSC, course_id="A", skill_id="git", review_status="approved",
             term_status="explicit_textual_mention", record_id="witness-A"),
        dict(program_id="other", course_id="B", skill_id="git", term_status="explicit_textual_mention"),
    ]
    def read(_, index, query, *args):
        if index == coverage.EVIDENCE:
            return iter(evidence)
        return iter([metadata, *path, component])

    monkeypatch.setattr(coverage, "read", read)
    unknown = coverage.completed_required_path(None, "S1", "Git", "episode", include_components=True)
    assert unknown["course_denominator_count"] == 2
    assert unknown["course_denominator_credits"] == 4
    assert unknown["credit_denominator"] == 6
    assert unknown["unknown_items"][0]["cause"] == "identity_mismatch"
    assert unknown["unknown_component_ids"] == ["project"]
    assert unknown["unknown_items"][-1]["cause"] == "missing_component_evidence"
    assert unknown["course_coverage"]["result"] is None
    assert unknown["credit_coverage"]["result"] is None

    evidence.append(dict(program_id=BSC, course_id="B", skill_id="git", review_status="approved",
                         term_status="reviewed_absent", record_id="review-B"))
    reviewed = coverage.completed_required_path(None, "S1", "Git", "episode", include_components=True)
    assert reviewed["course_coverage"]["numerator"] == 1
    assert reviewed["course_coverage"]["denominator"] == 2
    assert reviewed["course_coverage"]["result"] == 50
    assert reviewed["credit_coverage"]["result"] is None

    whole = coverage.completed_required_path(None, "S1", "Git", "episode", scope="whole_degree")
    assert whole["course_denominator_count"] == 4
