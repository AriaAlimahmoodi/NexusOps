"""Explicit synthetic outcomes dataset and its strict publication mapping."""
import json
from pathlib import Path

DATASET_ID = "student_outcomes_synthetic_iran_ce"
MAPPING_FILE = (Path(__file__).resolve().parents[2] / "configs" / "mappings"
                / "student-outcomes-iran-ce-v1-mapping.json")


def outcomes_mapping():
    return json.loads(MAPPING_FILE.read_bytes())


_PROVENANCE = {"collection_batch", "data_classification", "generator", "generator_version"}
STUDENT_OUTCOMES_PROFILE = {
    "dataset_id": DATASET_ID,
    "index": DATASET_ID,
    "real_index": None,
    "supported_classifications": ["synthetic"],
    "description": "Explicit synthetic student profiles, status, feedback and graduate outcomes in Iran CE.",
    "source_type": "elasticsearch",
    "data_classification": "synthetic",
    "document_id_fields": ["record_id"],
    "provenance_contract": {
        "required_fields": ["observed_on", "collection_batch", "generator", "generator_version"],
        "optional_fields": [],
    },
    "fields": {
        field: {**spec, "roles": (["filter", "group_by"] if spec["type"] == "keyword"
                                 else ["filter", "metric", "sort"] if spec["type"] == "integer"
                                 else ["filter", "sort"])}
        for field, spec in outcomes_mapping()["properties"].items() if field not in _PROVENANCE
    },
}
STUDENT_OUTCOMES_PROFILE["fields"]["satisfaction_score"]["aggregations"] = ["avg", "min", "max"]
