from tools.national_curriculum_gaps import calculate_national_curriculum_gaps


def test_gaps_rank_pooled_market_share_against_approved_national_course_coverage():
    market = [
        {"skill": "python", "total_frequency": 70, "record_count": 70},
        {"skill": "networking", "total_frequency": 30, "record_count": 30},
    ]
    courses = [
        {"record_type": "course_membership", "program_id": "p1", "course_id": "c1", "course_name_fa": "درس یک"},
        {"record_type": "course_membership", "program_id": "p1", "course_id": "c2", "course_name_fa": "درس دو"},
    ]
    evidence = [
        {"program_id": "p1", "course_id": "c1", "skill_id": "python", "review_status": "approved",
         "term_status": "explicit_textual_mention", "source_phrase": "Python"},
        {"program_id": "p1", "course_id": "c1", "skill_id": "python", "review_status": "approved",
         "term_status": "explicit_textual_mention", "source_phrase": "Python"},
        {"program_id": "p1", "course_id": "c2", "skill_id": "networking", "review_status": "needs_human_review",
         "term_status": "explicit_textual_mention", "source_phrase": "شبکه"},
    ]

    rows = calculate_national_curriculum_gaps(market, courses, evidence, limit=2)

    assert [row["skill"] for row in rows] == ["networking", "python"]
    assert rows[0]["market_frequency_share_pct"] == 30
    assert rows[0]["course_documentation_coverage_pct"] == 0
    assert rows[0]["market_gap"] == 30
    assert rows[0]["evidence_status"] == "no_approved_relation_found"
    assert rows[1]["course_documentation_coverage_pct"] == 50
    assert rows[1]["market_gap"] == 20
    assert rows[1]["national_courses_with_evidence"] == 1


def test_gap_calculation_excludes_non_membership_and_unapproved_or_unquoted_evidence():
    courses = [
        {"record_type": "course_membership", "program_id": "p", "course_id": "c"},
        {"record_type": "syllabus", "program_id": "p", "course_id": "ignored"},
    ]
    evidence = [
        {"program_id": "p", "course_id": "c", "skill_id": "sql", "review_status": "approved",
         "term_status": "explicit_textual_mention", "source_phrase": ""},
        {"program_id": "p", "course_id": "c", "skill_id": "sql", "review_status": "needs_human_review",
         "term_status": "explicit_textual_mention", "source_phrase": "SQL"},
    ]
    rows = calculate_national_curriculum_gaps(
        [{"skill": "SQL", "total_frequency": 1, "record_count": 1}], courses, evidence
    )
    assert rows[0]["national_course_count"] == 1
    assert rows[0]["course_documentation_coverage_pct"] == 0
    assert rows[0]["evidence_status"] == "no_approved_relation_found"
