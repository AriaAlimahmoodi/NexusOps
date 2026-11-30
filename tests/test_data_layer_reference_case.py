"""Independent hand-calculated reference case for the synthetic supplement."""
from tools.synthetic_candidate_records import build_synthetic_candidate_records


def test_reference_gap_and_source_relationships():
    # Sorted vocabulary and two courses yield assignments [a,d] and [b,a].
    # Postings mention a twice, b once. On the 0..5 peak-relative scale:
    # a: 5 demand, 5 coverage; b: 2.5 and 2.5; d: 0 and 2.5.
    batch = build_synthetic_candidate_records(
        2, ["a", "b", "c", "d"], [{"skills": ["a", "b"]}, {"skills": ["a"]}],
        audit_sha256="0" * 64,
    )
    expected = [
        ("a", 5, 5, 0), ("d", 0, 2.5, -2.5),
        ("b", 2.5, 2.5, 0), ("a", 5, 5, 0),
    ]
    assert [
        (r["skill_id"], r["market_demand"], r["course_coverage"], r["market_gap"])
        for r in batch["skill_mapping"]
    ] == expected
    courses = {r["course_id"]: r for r in batch["university_courses"]}
    graduates = {r["graduate_id"] for r in batch["university_graduates"]}
    links = batch["course_graduate_records"]
    assert len(courses) == len(graduates) == len({r["record_id"] for r in links}) == 2
    for link in links:
        assert link["graduate_id"] in graduates
        assert courses[link["course_id"]]["program_id"] == link["program_id"]
    for row in batch["skill_mapping"]:
        assert row["skill_id"] in courses[row["course_id"]]["skills"]
