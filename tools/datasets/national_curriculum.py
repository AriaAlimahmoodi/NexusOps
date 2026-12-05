"""Profiles for the official Iranian national computer engineering curricula."""

from tools.data_governance import OPTIONAL_PROVENANCE_FIELDS, REQUIRED_PROVENANCE_FIELDS

_PROVENANCE = {
    "required_fields": list(REQUIRED_PROVENANCE_FIELDS),
    "optional_fields": list(OPTIONAL_PROVENANCE_FIELDS),
}
_DIMENSION = {"type": "keyword", "roles": ["dimension", "filter", "group_by"]}
_TEXT = {"type": "text", "roles": []}
_INTEGER = {"type": "integer", "roles": ["metric", "filter"]}
_CREDIT = {"type": "double", "roles": ["metric", "filter"]}

NATIONAL_CURRICULUM_PROFILE = {
    "dataset_id": "national_curriculum_catalog",
    "index": None,
    "real_index": "curriculum_catalog_national_real",
    "description": "Official national Iranian computer engineering course catalog and syllabus sheets, BSc and eight MSc tracks.",
    "source_type": "elasticsearch",
    "data_classification": "real",
    "supported_classifications": ["real"],
    "document_id_fields": ["collection_batch", "program_id", "course_id"],
    "provenance_contract": _PROVENANCE,
    "fields": {
        "record_type": _DIMENSION,
        "program_id": _DIMENSION,
        "program_name_fa": _DIMENSION,
        "major": _DIMENSION,
        "study_level": _DIMENSION,
        "level": _DIMENSION,
        "course_id": _DIMENSION,
        "course_id_type": _DIMENSION,
        "course_name": _DIMENSION,
        "course_name_fa": _DIMENSION,
        "course_name_search": _DIMENSION,
        "course_name_en": _DIMENSION,
        "course_type": _DIMENSION,
        "course_category": _DIMENSION,
        "specialization": _DIMENSION,
        "specialization_fa": _DIMENSION,
        "credits": _CREDIT,
        "teaching_hours": _INTEGER,
        "syllabus_text_fa": _TEXT,
        "syllabus_source_pages": _INTEGER,
        "pdf_page_start": _INTEGER,
        "pdf_page_end": _INTEGER,
        "source_document": _DIMENSION,
        "source_document_sha256": _DIMENSION,
        "source_url": _DIMENSION,
        "source_license": _DIMENSION,
    },
    "validation": {
        "required_fields": [
            "program_id", "major", "study_level", "course_id",
            "course_name", "course_category", "credits",
            "syllabus_text_fa", "source_document_sha256",
        ],
        "expected_numeric_ranges": {
            "credits": {"min": 0},
            "teaching_hours": {"min": 0},
        },
    },
}

NATIONAL_PROGRAM_RULES_PROFILE = {
    "dataset_id": "national_curriculum_program_rules",
    "index": None,
    "real_index": "curriculum_program_rules_national_real",
    "description": "Official national computer engineering degree rules, including the PhD research-plan model.",
    "source_type": "elasticsearch",
    "data_classification": "real",
    "supported_classifications": ["real"],
    "document_id_fields": ["collection_batch", "program_id"],
    "provenance_contract": _PROVENANCE,
    "fields": {
        "record_type": _DIMENSION,
        "program_id": _DIMENSION,
        "program_name_fa": _DIMENSION,
        "degree_level": _DIMENSION,
        "specialization_model": _DIMENSION,
        "fixed_course_catalog": {"type": "boolean", "roles": ["filter"]},
        "course_selection_rule": _TEXT,
        "stated_course_selection_reference": _TEXT,
        "credits_note": _TEXT,
        "interpretation_status": _DIMENSION,
        "total_credits": _INTEGER,
        "required_credits": _INTEGER,
        "elective_credits": _INTEGER,
        "thesis_credits": _INTEGER,
        "seminar_credits_stated_separately": _INTEGER,
        "minimum_specialized_courses": _INTEGER,
        "specialized_course_credits_each": _INTEGER,
        "maximum_thesis_credits": _INTEGER,
        "requirements_source_pdf_pages": _INTEGER,
        "source_document": _DIMENSION,
        "source_document_sha256": _DIMENSION,
        "source_url": _DIMENSION,
    },
    "validation": {
        "required_fields": [
            "record_type", "program_id", "degree_level", "fixed_course_catalog",
            "source_document_sha256",
        ],
        "expected_numeric_ranges": {
            "total_credits": {"min": 0},
            "required_credits": {"min": 0},
            "elective_credits": {"min": 0},
            "thesis_credits": {"min": 0},
            "seminar_credits_stated_separately": {"min": 0},
            "minimum_specialized_courses": {"min": 0},
            "specialized_course_credits_each": {"min": 0},
            "maximum_thesis_credits": {"min": 0},
        },
    },
}
