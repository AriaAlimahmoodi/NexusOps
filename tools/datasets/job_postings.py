"""Canonical posting-level job market observations."""

from tools.data_governance import OPTIONAL_PROVENANCE_FIELDS, REQUIRED_PROVENANCE_FIELDS


JOB_POSTINGS_PROFILE = {
    "dataset_id": "job_postings",
    # Keep the historical concrete index immutable; synthetic scenario data
    # is published through this isolated alias.
    "index": "job_postings_synthetic",
    "real_index": "job_postings_real",
    "description": "One source posting per row within a collection snapshot.",
    "source_type": "elasticsearch",
    "data_classification": "synthetic",
    "document_id_fields": ["collection_batch", "posting_id"],
    "provenance_contract": {
        "required_fields": list(REQUIRED_PROVENANCE_FIELDS),
        "optional_fields": list(OPTIONAL_PROVENANCE_FIELDS) + [
            "generation_version", "generator",
        ],
    },
    "fields": {
        name: {"type": "keyword", "roles": ["dimension", "filter", "group_by"]}
        for name in (
            "posting_id", "job_field", "activation_month", "skills",
            "raw_skill_labels", "posting_title", "country",
        )
    } | {"skill_count": {"type": "integer", "roles": ["metric", "filter"]}},
    "synthetic_only_query_fields": ["country"],
    "validation": {
        "required_fields": ["posting_id", "job_field", "activation_month", "skills", "skill_count"],
        # A posting may explicitly list zero software skills. Missing is not zero.
        "allow_empty_arrays": ["skills"],
        "expected_numeric_ranges": {"skill_count": {"min": 0}},
    },
    "synthetic_validation": {
        "required_fields": [
            "posting_id", "job_field", "activation_month", "skills", "skill_count",
            "country", "data_classification", "collection_batch", "source",
            "generation_version", "generator",
        ],
        "nullable_fields": ["raw_skill_labels"],
        "expected_numeric_ranges": {"skill_count": {"min": 0}},
    },
}

IRAN_CE_POSTINGS_ID = "job_postings_synthetic_iran_ce"
IRAN_CE_POSTINGS_PROFILE = {
    **JOB_POSTINGS_PROFILE,
    "dataset_id": IRAN_CE_POSTINGS_ID,
    "index": IRAN_CE_POSTINGS_ID,
    "real_index": None,
    "supported_classifications": ["synthetic"],
    "description": "Reviewed synthetic Iran computer engineering job postings.",
}
