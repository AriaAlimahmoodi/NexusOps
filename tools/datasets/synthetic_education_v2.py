"""Versioned canonical fields for the synthetic education v2 archive."""
from copy import deepcopy

SCHEMA_VERSION = "2.0.0"

SOURCE_REFERENCE = {
    "type": "object",
    # Nested object metadata is retained for traceability, not exposed as a
    # scalar analytics filter because Elasticsearch does not index the object.
    "roles": [],
    "properties": {
        "record_id": {"type": "keyword"},
        "program_id": {"type": "keyword"},
        "file": {"type": "keyword"},
        "pdf_page": {"type": "integer"},
        "sha256": {"type": "keyword"},
        "course_code": {"type": "keyword"},
        "printed_page": {"type": "integer"},
    },
}

KEYWORD_DIMENSION = {
    "type": "keyword",
    "roles": ["dimension", "filter", "group_by"],
}
NUMERIC_0_TO_1 = {
    "type": "float",
    "roles": ["metric", "filter", "sort"],
    "aggregations": ["avg", "min", "max"],
}

CONTRACTS = {
    "university_graduates": {
        "fields": {
            "country": KEYWORD_DIMENSION,
            "institution": KEYWORD_DIMENSION,
            "program_id": {
                "type": "keyword",
                "roles": ["identifier", "dimension", "filter", "group_by"],
            },
            "year_calendar": KEYWORD_DIMENSION,
            "employment_status": KEYWORD_DIMENSION,
            "follow_up_months": {
                "type": "integer",
                "roles": ["metric", "filter", "sort"],
                "aggregations": ["avg", "min", "max"],
            },
            "scenario_id": KEYWORD_DIMENSION,
            "scenario_track_id": KEYWORD_DIMENSION,
            "time_to_first_job_months": {
                "type": "integer",
                "roles": ["metric", "filter", "sort"],
                "aggregations": ["avg", "min", "max"],
            },
        },
        "required_fields": [
            "graduate_id", "major", "graduation_year", "study_level",
            "institution", "program_id", "year_calendar", "country",
            "employment_status", "additional_skills",
        ],
        "nullable_fields": [
            "employment_months", "career_relevance", "job_title",
            "job_field", "additional_training", "follow_up_months",
            "scenario_id", "scenario_track_id", "time_to_first_job_months",
        ],
        "ranges": {
            "employment_months": {"min": 0},
            "follow_up_months": {"min": 0},
            "time_to_first_job_months": {"min": 1, "max": 24},
            "career_relevance": {"min": 0, "max": 1},
        },
    },
    "university_courses": {
        "fields": {
            "country": KEYWORD_DIMENSION,
            "course_type": KEYWORD_DIMENSION,
            "study_level": KEYWORD_DIMENSION,
            "program_id": {
                "type": "keyword",
                "roles": ["identifier", "dimension", "filter", "group_by"],
            },
            "source_reference": SOURCE_REFERENCE,
        },
        "required_fields": [
            "course_id", "course_name", "credits", "skills",
            "program_id", "country",
        ],
        "nullable_fields": ["course_category", "source_reference"],
        "ranges": {"credits": {"min": 0}},
        "default_group_by": "program_id",
    },
    "course_graduate_records": {
        "fields": {
            "country": KEYWORD_DIMENSION,
            "program_id": {
                "type": "keyword",
                "roles": ["dimension", "filter", "group_by"],
            },
            "record_id": {
                "type": "keyword",
                "roles": ["identifier", "filter"],
            },
            "course_relevance": NUMERIC_0_TO_1,
            "course_usage": NUMERIC_0_TO_1,
            "skill_transfer": NUMERIC_0_TO_1,
            "graduate_satisfaction": {
                "type": "integer",
                "roles": ["metric", "filter", "sort"],
                "aggregations": ["avg", "min", "max"],
            },
        },
        "synthetic_document_id_fields": ["record_id"],
        "required_fields": [
            "record_id", "course_id", "course_name", "graduate_id",
            "program_id", "country", "related_skills",
        ],
        "nullable_fields": [
            "job_field", "course_relevance", "course_usage",
            "skill_transfer", "graduate_satisfaction",
        ],
        "ranges": {
            "course_relevance": {"min": 0, "max": 1},
            "course_usage": {"min": 0, "max": 1},
            "skill_transfer": {"min": 0, "max": 1},
            "graduate_satisfaction": {"min": 1, "max": 5},
        },
    },
    "skill_mapping": {
        "fields": {
            "country": KEYWORD_DIMENSION,
            "program_id": {
                "type": "keyword",
                "roles": ["dimension", "filter", "group_by"],
            },
            "mapping_id": {
                "type": "keyword",
                "roles": ["identifier", "filter"],
            },
            "skill_id": {
                "type": "keyword",
                "roles": ["dimension", "filter", "group_by"],
            },
            "source_phrase": {
                "type": "keyword",
                "roles": ["filter"],
            },
            "source_reference": SOURCE_REFERENCE,
        },
        "synthetic_document_id_fields": ["mapping_id"],
        "required_fields": [
            "mapping_id", "skill_id", "skill", "course_id", "course_name",
            "program_id", "country", "source", "source_phrase",
        ],
        "nullable_fields": [
            "source_reference", "course_coverage", "market_demand", "market_gap",
        ],
        "ranges": {
            "course_coverage": {"min": 0, "max": 5},
            "market_demand": {"min": 0, "max": 5},
            "market_gap": {"min": -5, "max": 5},
        },
    },
}


def apply_synthetic_education_v2(profile):
    """Attach v2 fields without weakening Real ingestion requirements."""
    contract = CONTRACTS.get(profile.get("dataset_id"))
    if contract is None:
        return profile

    profile["schema_version"] = SCHEMA_VERSION
    profile["index"] = profile["dataset_id"] + "_synthetic"
    profile["fields"].update(deepcopy(contract["fields"]))
    optional_provenance = profile["provenance_contract"].setdefault(
        "optional_fields", []
    )
    for field in ("generation_version", "generator"):
        if field not in optional_provenance:
            optional_provenance.append(field)

    # Synthetic archive requirements are classification-specific. Keep the
    # established real validation fields and document identity unchanged.
    profile["synthetic_validation"] = {
        "required_fields": list(contract["required_fields"]),
        "nullable_fields": list(contract["nullable_fields"]),
        "expected_numeric_ranges": deepcopy(contract["ranges"]),
    }
    profile["validation"]["nullable_fields"] = list(contract["nullable_fields"])
    profile["validation"].setdefault("expected_numeric_ranges", {}).update(
        deepcopy(contract["ranges"])
    )

    if "synthetic_document_id_fields" in contract:
        profile["synthetic_document_id_fields"] = list(
            contract["synthetic_document_id_fields"]
        )
    if "default_group_by" in contract:
        profile["default_group_by"] = contract["default_group_by"]

    return profile
