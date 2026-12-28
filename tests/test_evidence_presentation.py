from types import SimpleNamespace

from tools.agent.evidence_presentation import render_outcome


def _outcome(*, complete=True, rows=None):
    read = SimpleNamespace(
        dataset="national_curriculum_catalog",
        scope="operational",
        classification="real",
        status="success",
        operation="relationship",
        relationship="course_witness",
        data={"rows": rows if rows is not None else [{
            "key": ("program-a", "CSE-112"),
            "status": "matched",
            "documented_skills": ["circuit_simulation", "digital_design"],
            "matches": [
                {"review_status": "approved", "term_status": "explicit_textual_mention",
                 "skill_id": "circuit_simulation", "source_phrase": "simulate a circuit",
                 "source": "https://example.test/syllabus.pdf"},
                {"review_status": "approved", "term_status": "explicit_textual_mention",
                 "skill_id": "digital_design", "source_phrase": "implement a four-bit circuit",
                 "source": "https://example.test/syllabus.pdf"},
                {"review_status": "rejected", "term_status": "explicit_textual_mention",
                 "skill_id": "excluded", "source_phrase": "not approved", "source": "https://example.test/no"},
            ],
        }]},
        complete=complete,
        count_unit="anchor records",
        trace_id="trace-fixture",
        limitations=("Uses approved explicit mentions.", "Orphan witnesses are excluded."),
    )
    step = SimpleNamespace(goal_position=0, read=read)
    return SimpleNamespace(steps=(step,), status="success", complete=complete, requests=3)


def test_course_witness_answer_renders_cited_approved_skills_and_limitations():
    result = render_outcome(_outcome(), language="en")

    assert "documented skill IDs: circuit_simulation, digital_design" in result
    assert "approved explicit witnesses: 2" in result
    assert "simulate a circuit" in result
    assert "implement a four-bit circuit" in result
    assert "https://example.test/syllabus.pdf" in result
    assert "https://example.test/no" not in result
    assert "Uses approved explicit mentions." in result
    assert "Orphan witnesses are excluded." in result


def test_course_witness_persian_answer_is_cited_and_reports_incomplete_read():
    result = render_outcome(_outcome(complete=False), language="fa")

    assert "مهارت‌های مستند" in result
    assert "شاهدهای صریحِ تأییدشده: 2" in result
    assert "https://example.test/syllabus.pdf" in result
    assert "نتیجه محدود و ناقص است." in result
    assert "محدودیت:" in result
