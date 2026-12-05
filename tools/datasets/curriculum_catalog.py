"""Canonical course memberships for an explicitly scoped curriculum catalog."""

from tools.data_governance import OPTIONAL_PROVENANCE_FIELDS, REQUIRED_PROVENANCE_FIELDS


CURRICULUM_CATALOG_PROFILE = {
    "dataset_id": "curriculum_catalog",
    "index": "curriculum_catalog",
    "real_index": "curriculum_catalog_real",
    "description": "Course memberships in a reviewed academic program and collection batch.",
    "source_type": "elasticsearch",
    "data_classification": "synthetic",
    "document_id_fields": ["collection_batch", "program_id", "course_id"],
    "provenance_contract": {
        "required_fields": list(REQUIRED_PROVENANCE_FIELDS),
        "optional_fields": list(OPTIONAL_PROVENANCE_FIELDS),
    },
    "fields": {
        name: {"type": "keyword", "roles": ["dimension", "filter", "group_by"]}
        for name in ("program_id", "major", "study_level", "course_id", "course_name", "course_type", "skills")
    } | {"credits": {"type": "double", "roles": ["metric", "filter"]}},
    "validation": {
        "required_fields": ["program_id", "major", "study_level", "course_id", "course_name"],
        "expected_numeric_ranges": {"credits": {"min": 0}},
    },
}


EVIDENCE_FIELDS = ('program_id', 'course_id', 'term', 'term_status', 'source_url', 'skill_id', 'source_phrase')
COURSE_EVIDENCE_PROFILE = {
    **CURRICULUM_CATALOG_PROFILE,
    "dataset_id": "course_skill_evidence",
    "index": "course_skill_evidence",
    "real_index": "course_skill_evidence_real",
    "description": "Reviewed and candidate course-skill statements with source phrase and source reference.",
    "document_id_fields": ["program_id", "course_id", "skill_id"],
    "fields": {
        "program_id": {"type": "keyword", "roles": ["dimension", "filter", "group_by"]},
        "course_id": {"type": "keyword", "roles": ["dimension", "filter", "group_by"]},
        "course_name_fa": {"type": "keyword", "roles": ["dimension", "filter", "group_by"]},
        "study_level": {"type": "keyword", "roles": ["dimension", "filter", "group_by"]},
        "specialization": {"type": "keyword", "roles": ["dimension", "filter", "group_by"]},
        "term": {"type": "keyword", "roles": ["dimension", "filter", "group_by"]},
        "term_status": {"type": "keyword", "roles": ["filter", "group_by"]},
        "source_url": {"type": "keyword", "roles": []},
        "source_document": {"type": "keyword", "roles": []},
        "source_document_sha256": {"type": "keyword", "roles": []},
        "skill_id": {"type": "keyword", "roles": ["dimension", "filter", "group_by"]},
        "skill_name_fa": {"type": "keyword", "roles": ["dimension", "filter", "group_by"]},
        "source_phrase": {"type": "text", "roles": []},
        "matched_literal": {"type": "keyword", "roles": []},
        "pdf_page_start": {"type": "integer", "roles": ["dimension", "filter", "group_by"]},
        "pdf_page_end": {"type": "integer", "roles": ["dimension", "filter", "group_by"]},
        "syllabus_source_pages": {"type": "integer", "roles": []},
        "evidence_type": {"type": "keyword", "roles": ["filter", "group_by"]},
        "review_status": {"type": "keyword", "roles": ["filter", "group_by"]},
        "alignment_status": {"type": "keyword", "roles": ["filter", "group_by"]},
        "taxonomy_version": {"type": "keyword", "roles": []},
    },
    "validation": {
        "required_fields": ["program_id", "course_id", "term_status", "skill_id", "source_phrase"],
    },
}
