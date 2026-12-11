from tools.computational_engine.operational_curriculum_coverage import (
    BSC_SOURCE_SHA256, BSC_TABLES, prepare_coverage, reconcile_bsc_catalog,
)


SCOPE = {"program_id": "p", "study_level": "bachelor", "major": "engineering"}


def course(cid, credits, program="p"):
    return {**SCOPE, "program_id": program, "course_id": cid,
            "course_type": "core_required", "credits": credits}


def witness(cid, skill="git", program="p", status="explicit_textual_mention"):
    return dict(program_id=program, course_id=cid, skill_id=skill,
                review_status="approved", term_status=status)


def prepare(courses, witnesses, required=("A", "B")):
    return prepare_coverage(courses, witnesses, scope=SCOPE, skill_id="git",
                            required_ids=list(required) if required is not None else None)


def test_duplicate_and_cross_program_witnesses_do_not_change_either_denominator():
    result = prepare(
        [course("A", 3), course("B", 1), course("B", 9, "other")],
        [witness("A"), witness("A"), witness("B", program="other"),
         witness("B", None, status="reviewed_empty"), witness("missing")],
    )
    count, credit = result["indicators"].values()
    assert (count["numerator"], count["denominator"], count["result"]) == (1, 2, 50)
    assert (credit["numerator"], credit["denominator"], credit["result"]) == (3, 4, 75)
    assert result["ignored_orphan_evidence_rows"] == 1


def test_absent_review_is_unknown_and_candidate_pool_is_not_inventory():
    courses = [course("A", 3), course("B", 1)]
    result = prepare(courses, [witness("A")])
    assert result["unresolved_required_course_ids"] == ["B"]
    assert result["indicators"]["mandatory_course_coverage"]["result"] is None
    unverified = prepare(courses, [witness("A")], required=None)
    assert unverified["unresolved_required_course_ids"] is None
    assert unverified["candidate_ids_without_reviewed_evidence"] == ["B"]
    assert unverified["indicators"]["mandatory_course_coverage"]["denominator"] is None


def test_missing_credit_preserves_course_count():
    result = prepare([course("A", 3), course("B", None)],
                     [witness("A"), witness("B", "sql")])
    assert result["indicators"]["mandatory_course_coverage"]["result"] == 50
    credit = result["indicators"]["mandatory_credit_coverage"]
    assert credit["result"] is None and credit["limitation"] == "missing_required_course_credits"
    assert result["missing_credit_course_ids"] == ["B"]


def test_bsc_reconciliation_keeps_selectable_courses_out_of_fixed_inventory():
    rows = [
        {"course_id": f"{prefix}-{number}", "course_type": category, "credits": value,
         "source_document_sha256": BSC_SOURCE_SHA256}
        for _, prefix, start, category, credits in BSC_TABLES
        for number, value in enumerate(credits, start)
    ]
    evidence = dict(catalog_candidate_ids=[row["course_id"] for row in rows],
                    candidate_ids_with_skill=["CSE-105", "CSE-201"],
                    candidate_ids_without_reviewed_evidence=["SCI-101"])
    result = reconcile_bsc_catalog(rows, evidence)
    assert result["catalog_matches_official_tables"]
    assert len(result["fixed_table_course_ids"]) == 32
    assert len(result["selection_pool_course_ids"]) == 14
    assert result["observed_fixed_matches"] == ["CSE-105"]
    rows[0]["credits"] = 0
    assert reconcile_bsc_catalog(rows, evidence)["table_mismatch_course_ids"] == ["SCI-101"]
