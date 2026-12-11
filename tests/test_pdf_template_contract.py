from tools.dataset_registry import canonical_mapping
from tools.persian_ui.pdf_templates import extract_pdf_templates


def test_pdf_template_page_count_matches_integer_contract():
    records, errors = extract_pdf_templates(
        [{
            "pdf_page": 2,
            "text": (
                "program_id: iran_national_computer_engineering_bsc\n"
                "course_id: CSE-110\n"
                "term_status: explicit_textual_mention\n"
                "skill_id: algorithms\n"
                "source_phrase: data structures and algorithms"
            ),
        }],
        source_name="sample.pdf",
        source_sha256="a" * 64,
    )

    assert not errors
    assert len(records) == 1
    assert records[0]["syllabus_source_pages"] == 1
    assert type(records[0]["syllabus_source_pages"]) is int
    assert (
        canonical_mapping("course_skill_evidence")["properties"]
        ["syllabus_source_pages"]["type"]
        == "integer"
    )