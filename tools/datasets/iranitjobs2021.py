"""Source-specific profile for the IranITJobs2021 public workbook."""

from tools.data_governance import OPTIONAL_PROVENANCE_FIELDS, REQUIRED_PROVENANCE_FIELDS

_IRANIT_PROVENANCE = {
    "required_fields": list(REQUIRED_PROVENANCE_FIELDS),
    "optional_fields": list(OPTIONAL_PROVENANCE_FIELDS),
}

_KEYWORD = {"type": "keyword", "roles": ["dimension", "filter", "group_by"]}
_TEXT = {"type": "text", "roles": []}

IRANITJOBS2021_PROFILE = {
    "dataset_id": "iranitjobs2021_market",
    "index": None,
    "real_index": "iranitjobs2021_market_real",
    "description": (
        "Source-specific Iranian IT job advertisements from IranITJobs2021; "
        "kept separate from JobVision until reviewed for cross-source compatibility."
    ),
    "source_type": "elasticsearch",
    "data_classification": "real",
    "supported_classifications": ["real"],
    "document_id_fields": ["collection_batch", "posting_id"],
    "provenance_contract": _IRANIT_PROVENANCE,
    "fields": {
        "posting_id": {"type": "keyword", "roles": ["identifier", "filter"]},
        "source_row_number": {"type": "integer", "roles": ["filter"]},
        "source_document_sha256": _KEYWORD,
        "source_file": _KEYWORD,
        "source_url": _KEYWORD,
        "company_name": _KEYWORD,
        "company_type": _KEYWORD,
        "published_at": {"type": "date", "roles": ["dimension", "filter", "group_by"]},
        "ad_date_raw": _KEYWORD,
        "date_quality_status": _KEYWORD,
        "ad_title": _KEYWORD,
        "remote_work": _KEYWORD,
        "location": _KEYWORD,
        "knowledge_enterprise": _KEYWORD,
        "part_time": _KEYWORD,
        "gender": _KEYWORD,
        "project_based": _KEYWORD,
        "military_service": _KEYWORD,
        "ad_text": _TEXT,
        "keywords_raw": _TEXT,
        "source_license": _KEYWORD,
        "license_status": _KEYWORD,
    },
    "validation": {
        "required_fields": [
            "posting_id", "source_row_number", "source_document_sha256",
            "source_file", "ad_title", "ad_date_raw",
            "date_quality_status", "ad_text", "keywords_raw",
        ],
        "expected_numeric_ranges": {"source_row_number": {"min": 2}},
    },
}
