"""Explicit synthetic outcomes dataset and its strict publication mapping."""
import json
from pathlib import Path

DATASET_ID = "student_outcomes_synthetic_iran_ce"
MAPPING_FILE = (Path(__file__).resolve().parents[2] / "configs" / "mappings"
                / "student-outcomes-iran-ce-v1-mapping.json")


def outcomes_mapping():
    return json.loads(MAPPING_FILE.read_bytes())


def completion_mapping():
    mapping = outcomes_mapping()
    mapping["properties"].update({
        field: {"type": "keyword"} for field in (
            "completion_status", "degree_episode_id", "status_record_id", "track", "requirement_category",
            "choice_group", "course_source_sha256", "course_source_url", "rule_version",
        )
    })
    mapping["properties"].update(completed_on={"type": "date"}, credits={"type": "integer"})
    return mapping


def academic_mapping():
    mapping = completion_mapping()
    mapping["properties"].update({
        field: {"type": "keyword"} for field in (
            "component_id", "component_type", "component_status", "research_topic",
            "episode_status", "rule_applicability", "track_provenance", "catalog_program_id",
            "attempt_status", "completion_record_id", "path_completeness", "path_blocker",
        )
    })
    mapping["properties"].update({field: {"type": "integer"} for field in (
        "rule_source_pages", "term_number", "completed_catalog_course_count",
    )})
    return mapping


def academic_v2_mapping():
    """Strict published academic V2 mapping, also used to resolve live read fields."""
    mapping = academic_mapping()
    mapping["properties"].update({field: {"type": "keyword"} for field in (
        "selection_provenance", "linked_prior_episode_id", "advisor_plan_provenance",
        "qualifying_course_ids", "history_provenance",
    )})
    return mapping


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
                                 else ["filter"] if spec["type"] == "boolean" else ["filter", "sort"])}
        for field, spec in academic_v2_mapping()["properties"].items() if field not in _PROVENANCE
    },
}
STUDENT_OUTCOMES_PROFILE["fields"]["satisfaction_score"]["aggregations"] = ["avg", "min", "max"]
