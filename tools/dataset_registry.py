from copy import deepcopy
import re

from tools.datasets.course_graduate_records import COURSE_GRADUATE_RECORDS_PROFILE
from tools.datasets.curriculum_catalog import COURSE_EVIDENCE_PROFILE, CURRICULUM_CATALOG_PROFILE
from tools.datasets.national_curriculum import NATIONAL_CURRICULUM_PROFILE, NATIONAL_PROGRAM_RULES_PROFILE
from tools.datasets.job_postings import IRAN_CE_POSTINGS_PROFILE, JOB_POSTINGS_PROFILE
from tools.datasets.iranitjobs2021 import IRANITJOBS2021_PROFILE
from tools.datasets.labor_market import LABOR_MARKET_PROFILE
from tools.datasets.skill_mapping import SKILL_MAPPING_PROFILE
from tools.datasets.student_outcomes import DATASET_ID as STUDENT_OUTCOMES_ID
from tools.datasets.student_outcomes import STUDENT_OUTCOMES_PROFILE, academic_v2_mapping, outcomes_mapping
from tools.datasets.synthetic_education_v2 import apply_synthetic_education_v2
from tools.datasets.university_courses import UNIVERSITY_COURSES_PROFILE
from tools.datasets.university_graduates import UNIVERSITY_GRADUATES_PROFILE


DATASET_PROFILES = {
    profile["dataset_id"]: profile
    for profile in (
        LABOR_MARKET_PROFILE,
        JOB_POSTINGS_PROFILE,
        IRAN_CE_POSTINGS_PROFILE,
        IRANITJOBS2021_PROFILE,
        UNIVERSITY_COURSES_PROFILE,
        UNIVERSITY_GRADUATES_PROFILE,
        COURSE_GRADUATE_RECORDS_PROFILE,
        SKILL_MAPPING_PROFILE,
        STUDENT_OUTCOMES_PROFILE,
        COURSE_EVIDENCE_PROFILE,
        CURRICULUM_CATALOG_PROFILE,
        NATIONAL_CURRICULUM_PROFILE,
        NATIONAL_PROGRAM_RULES_PROFILE,

    )
}


for _profile in DATASET_PROFILES.values():
    apply_synthetic_education_v2(_profile)


_DATASET_SEMANTICS = {
    "national_curriculum_catalog": (
        "real", {"course_membership": "One course membership in a national program and publication batch."},
    ),
    "national_curriculum_program_rules": (
        "real", {"program_rules": "One program's degree requirements per batch.",
                 "program_structure": "One program's degree structure per batch."},
    ),
    "course_skill_evidence": (
        "real", {"evidence": "One course-skill witness; multiple witnesses can support one analytical course-skill pair."},
    ),
    IRAN_CE_POSTINGS_PROFILE["dataset_id"]: (
        "synthetic", {"posting": "One scenario job posting per collection batch."},
    ),
    STUDENT_OUTCOMES_ID: (
        "synthetic", {
            "student_profile": "One synthetic person profile.",
            "student_status": "One dated status observation for a person and enrollment.",
            "course_feedback": "One person's course and term feedback.",
            "graduate_outcome": "One graduation baseline or horizon follow-up per person.",
            "completed_course": "One linked completion record in a degree episode.",
            "academic_path": "One academic-path summary per degree episode.",
            "academic_course_attempt": "One catalog-course attempt record in a degree episode.",
            "academic_component": "One requirement component in a degree episode.",
            "academic_prior_profile": "One synthetic prior-degree enrollment profile.",
            "academic_prior_status": "One synthetic prior-degree status observation.",
        },
    ),
}

_DYNAMIC_DATASET_ID = re.compile(r"^[a-z][a-z0-9_]{1,62}$")


def operational_dataset_ids(*, include_dynamic: bool = False, client=None) -> tuple[str, ...]:
    ids = list(_DATASET_SEMANTICS)
    if include_dynamic:
        ids.extend(item["dataset_id"] for item in list_registered_datasets(
            include_dynamic=True, client=client
        ) if item.get("dynamic_contract"))
    return tuple(dict.fromkeys(ids))


def get_operational_alias(dataset_id: str, *, client=None) -> str:
    """Resolve an operational dataset ID to its sole permitted default target."""
    if dataset_id in _DATASET_SEMANTICS:
        return get_dataset_index(dataset_id, _DATASET_SEMANTICS[dataset_id][0])
    # Known static profiles outside the operational allowlist (for example
    # training/reference sources) must not be probed as dynamic contracts.
    # Reject malformed IDs before any persistent registry access as well.
    if dataset_id in DATASET_PROFILES or not isinstance(dataset_id, str) or not _DYNAMIC_DATASET_ID.fullmatch(dataset_id):
        raise ValueError(f"Dataset '{dataset_id}' is outside operational scope.")
    active = get_active_dynamic_dataset_contract(dataset_id, client=client)
    if active is None:
        raise ValueError(f"Dataset '{dataset_id}' is not an active operational dataset.")
    return active["contract"]["storage"]["alias"]


def resolve_scope(
    scope: str = "operational",
    *,
    dataset_id=None,
    classification=None,
    client=None,
) -> tuple[str, ...]:
    """Resolve operational targets or one explicitly selected reference target."""
    if scope == "operational":
        if classification is not None:
            raise ValueError("Operational classification is fixed per dataset.")
        ids = _DATASET_SEMANTICS if dataset_id is None else (dataset_id,)
        return tuple(get_operational_alias(key, client=client) for key in ids)
    if scope == "reference":
        if dataset_id is None or classification is None:
            raise ValueError("Reference scope requires one dataset and classification.")
        index = get_dataset_index(dataset_id, classification)
        if index in resolve_scope():
            raise ValueError("Select the operational scope for this target.")
        return (index,)
    raise ValueError(f"Unknown scope '{scope}'.")


def get_operational_contract(dataset_id: str, *, client=None) -> dict:
    """Return one isolated contract for the currently served read schema."""
    if dataset_id not in _DATASET_SEMANTICS:
        # Profiles outside the operational V1 allowlist are not dynamic
        # datasets. Reject them before consulting Elasticsearch.
        if dataset_id in DATASET_PROFILES:
            raise ValueError(f"Dataset '{dataset_id}' is not active in the Dataset Registry.")
        if not isinstance(dataset_id, str) or not _DYNAMIC_DATASET_ID.fullmatch(dataset_id):
            raise ValueError(f"Dataset '{dataset_id}' is not active in the Dataset Registry.")
        active = get_active_dynamic_dataset_contract(dataset_id, client=client)
        if active is None:
            raise ValueError(f"Dataset '{dataset_id}' is not active in the Dataset Registry.")
        stored = active["contract"]
        fields = deepcopy(stored["fields"])
        for name in stored["provenance"]["required_fields"] + stored["provenance"]["optional_fields"]:
            field_type = "date" if name in {"observed_at", "published_at", "valid_from", "valid_until"} else "keyword"
            roles = ["filter", "sort"] if field_type == "date" else ["filter", "group_by"]
            fields[name] = {"type": field_type, "roles": roles}
        fields["data_classification"] = {"type": "keyword", "roles": ["filter"]}
        return {
            "dataset_id": dataset_id,
            "alias": stored["storage"]["alias"],
            "classification": stored["classification"],
            "description": f"Dynamic dataset with grain: {stored['grain']}",
            "grain_description": stored["grain"],
            "identity_fields": list(stored["identity_fields"]),
            "physical_record_type_field": None,
            "record_types": {},
            "provenance_fields": list(stored["provenance"]["required_fields"] + stored["provenance"]["optional_fields"]),
            "fields": fields,
            "operations": tuple(stored["operations"]),
            "dynamic_contract": True,
            "contract_version": active["contract_version"],
            "contract_digest": active["contract_digest"],
            "storage": deepcopy(stored["storage"]),
        }
    alias = get_operational_alias(dataset_id)
    classification, record_types = _DATASET_SEMANTICS[dataset_id]
    profile = get_dataset_profile(dataset_id)
    provenance = profile["provenance_contract"]
    fields = get_dataset_query_fields(profile, classification)
    return {
        "dataset_id": dataset_id, "alias": alias, "classification": classification,
        "description": profile["description"], "identity_fields": profile["document_id_fields"],
        "physical_record_type_field": "record_type" if "record_type" in fields else None,
        "record_types": dict(record_types),
        "provenance_fields": [*provenance["required_fields"], *provenance["optional_fields"]],
        "fields": fields,
        "operations": ("retrieve", "count", *sorted({
            role for spec in fields.values() for role in spec["roles"] if role != "dimension"
        })),
    }


def get_dataset_profile(dataset_id: str) -> dict:
    """Return an isolated copy of a registered dataset profile."""
    profile = DATASET_PROFILES.get(dataset_id)
    if profile is None:
        raise ValueError(f"Dataset '{dataset_id}' is not registered.")
    return deepcopy(profile)


def list_registered_datasets(*, include_dynamic: bool = False, client=None) -> list[dict]:
    """Return registered datasets; include only active dynamic contracts on request."""
    datasets = []
    for profile in DATASET_PROFILES.values():
        item = {
            "dataset_id": profile["dataset_id"],
            "index": profile["index"],
            "description": profile["description"],
            "data_classification": profile.get("data_classification", "unspecified"),
            "real_index": profile.get("real_index"),
            "fields": deepcopy(profile.get("fields", {})),
        }
        classifications = profile.get("supported_classifications", ("synthetic", "real"))
        targets = []
        for classification in classifications:
            try:
                target = get_dataset_index(profile["dataset_id"], classification)
            except ValueError:
                continue
            targets.append({"classification": classification, "index": target})
        item["query_targets"] = targets
        datasets.append(item)
    if include_dynamic:
        for active in list_active_dynamic_dataset_contracts(client=client):
            stored = active["contract"]
            datasets.append({
                "dataset_id": active["dataset_id"],
                "index": stored["storage"]["alias"],
                "alias": stored["storage"]["alias"],
                "description": f"Dynamic dataset with grain: {stored['grain']}",
                "data_classification": stored["classification"],
                "real_index": None,
                "fields": deepcopy(get_operational_contract(
                    active["dataset_id"], client=client
                )["fields"]),
                "query_targets": [{
                    "classification": stored["classification"],
                    "index": stored["storage"]["alias"],
                }],
                "dynamic_contract": True,
                "contract_version": active["contract_version"],
                "contract_digest": active["contract_digest"],
            })
    return datasets


# These are inputs to one market computation. Classification and source names
# remain record metadata; callers must not filter this list by classification.
_UNIFIED_MARKET_SOURCES = (
    {
        "source_id": "jobvision_real",
        "source_name": "JobVision market postings",
        "dataset_id": "job_postings",
        "index": "job_postings_real",
        "classification": "real",
        "grain": "posting",
        "fields": ["posting_id", "skills", "raw_skill_labels", "posting_title", "job_field", "activation_month", "source", "collection_batch"],
    },
    {
        "source_id": "jobvision_synthetic",
        "source_name": "Synthetic scenario postings",
        "dataset_id": "job_postings",
        "index": "job_postings_synthetic",
        "classification": "synthetic",
        "grain": "posting",
        "fields": ["posting_id", "skills", "raw_skill_labels", "posting_title", "job_field", "activation_month", "source", "collection_batch"],
    },
    {
        "source_id": "iranitjobs2021_real",
        "source_name": "IranITJobs2021",
        "dataset_id": "iranitjobs2021_market",
        "index": "iranitjobs2021_market_real",
        "classification": "real",
        "grain": "posting",
        "fields": ["posting_id", "source_row_number", "ad_title", "keywords_raw", "ad_text", "source", "collection_batch"],
    },
    {
        "source_id": "manual_market_fixture_synthetic",
        "source_name": "Owner-authored synthetic market fixture",
        "dataset_id": "labor_market",
        "index": "labor_market",
        "classification": "synthetic",
        "grain": "skill_demand_observation",
        "fields": ["market_record_id", "skill", "demand_score", "frequency", "job_title", "job_field", "source", "collection_batch", "time_granularity"],
    },
)


def get_unified_market_sources() -> list[dict]:
    """Return every configured market input for a single pooled analysis."""
    return deepcopy(list(_UNIFIED_MARKET_SOURCES))


def validate_dataset_field(
    dataset_id: str,
    field: str,
    required_role: str,
) -> bool:
    """Validate whether a field supports a specific analytical role."""
    if dataset_id in DATASET_PROFILES:
        profile = get_dataset_profile(dataset_id)
        classification = _DATASET_SEMANTICS.get(dataset_id, (profile["data_classification"],))[0]
        field_config = get_dataset_query_fields(profile, classification).get(field)
    else:
        field_config = get_operational_contract(dataset_id)["fields"].get(field)

    if field_config is None:
        raise ValueError(
            f"Field '{field}' does not exist in dataset '{dataset_id}'."
        )

    if required_role not in field_config["roles"]:
        raise ValueError(
            f"Field '{field}' does not support the role '{required_role}'."
        )

    return True


def get_dataset_index(dataset_id: str, classification: str) -> str:
    """Resolve the isolated Elasticsearch index for a registered data class."""
    profile = get_dataset_profile(dataset_id)
    supported = profile.get("supported_classifications")
    if supported and classification not in supported:
        raise ValueError(
            f"Dataset '{dataset_id}' does not support {classification} data."
        )
    if classification == "synthetic":
        index = profile.get("index")
        other_index = profile.get("real_index")
    elif classification == "real":
        index = profile.get("real_index")
        other_index = profile.get("index")
    else:
        raise ValueError("classification must be explicitly 'synthetic' or 'real'.")

    if not isinstance(index, str) or not index.strip() or index == other_index:
        raise ValueError(
            f"Dataset '{dataset_id}' has no isolated {classification} index."
        )
    return index


def get_dataset_query_fields(profile: dict, classification: str) -> dict:
    """Expose live operational fields and legacy classification-specific query fields."""
    fields = deepcopy(profile.get("fields", {}))
    semantics = _DATASET_SEMANTICS.get(profile["dataset_id"])
    if semantics and semantics[0] == classification:
        properties = (academic_v2_mapping() if profile["dataset_id"] == STUDENT_OUTCOMES_ID
                      else canonical_mapping(profile["dataset_id"]))["properties"]
        for name, spec in properties.items():
            roles = ["filter", "group_by"] if spec["type"] == "keyword" else ["filter", "sort"]
            fields.setdefault(name, {"roles": roles})
        return {name: {**fields[name], **spec} for name, spec in properties.items()}
    if classification == "real":
        for name in profile.get("synthetic_only_query_fields", []):
            fields.pop(name, None)
        required = profile.get("provenance_contract", {}).get("required_fields", [])
        for name in ("source", "collection_batch", "time_granularity"):
            if name in required:
                fields[name] = {"type": "keyword", "roles": ["filter", "group_by"]}
    return fields


def canonical_mapping(dataset_id: str) -> dict:
    if dataset_id == STUDENT_OUTCOMES_ID:
        return outcomes_mapping()
    profile = get_dataset_profile(dataset_id)
    properties = {}
    for field, config in profile.get("fields", {}).items():
        if not config.get("type"):
            continue
        field_mapping = {"type": config["type"]}
        if config.get("properties"):
            field_mapping["properties"] = deepcopy(config["properties"])
        properties[field] = field_mapping

    provenance_contract = profile.get("provenance_contract", {})
    timestamp_fields = {"observed_at", "published_at", "valid_from", "valid_until"}
    for field in (
        list(provenance_contract.get("required_fields", []))
        + list(provenance_contract.get("optional_fields", []))
    ):
        properties[field] = {
            "type": "date" if field in timestamp_fields else "keyword"
        }

    properties["data_classification"] = {"type": "keyword"}
    return {"dynamic": "strict", "properties": properties}


def _dynamic_contract_store(client=None, *, read_only=False):
    """Build the internal persistence adapter behind this Registry API."""
    owns_client = client is None
    if owns_client:
        if read_only:
            from config import get_serving_elasticsearch_client

            client = get_serving_elasticsearch_client()
        else:
            from config import get_elasticsearch_client

            client = get_elasticsearch_client()
    from tools.datasets.dynamic_contract_store import DynamicDatasetContractStore

    return DynamicDatasetContractStore(client), client, owns_client


def _dynamic_relationship_store(client=None, *, read_only=False):
    """Build the internal persistence adapter for reviewed relationship contracts."""
    owns_client = client is None
    if owns_client:
        if read_only:
            from config import get_serving_elasticsearch_client

            client = get_serving_elasticsearch_client()
        else:
            from config import get_elasticsearch_client

            client = get_elasticsearch_client()
    from tools.datasets.dynamic_relationship_store import DynamicRelationshipContractStore

    return DynamicRelationshipContractStore(client), client, owns_client


def register_dynamic_dataset_draft(contract: dict, *, submitted_by: str, client=None) -> dict:
    """Persist one validated, unapproved dynamic contract version."""
    store, es_client, owns_client = _dynamic_contract_store(client)
    try:
        return store.register_draft(contract, submitted_by=submitted_by)
    finally:
        if owns_client:
            es_client.close()


def approve_dynamic_dataset_contract(
    dataset_id: str,
    version: str,
    *,
    expected_digest: str,
    approved_by: str,
    client=None,
) -> dict:
    """Persist an explicit approval bound to the exact contract digest."""
    store, es_client, owns_client = _dynamic_contract_store(client)
    try:
        return store.approve(
            dataset_id, version, expected_digest=expected_digest, approved_by=approved_by
        )
    finally:
        if owns_client:
            es_client.close()


def activate_dynamic_dataset_contract(
    dataset_id: str,
    version: str,
    *,
    expected_digest: str,
    activated_by: str,
    expected_active_version: str | None,
    client=None,
) -> dict:
    """Move the versioned active pointer with compare-and-set semantics."""
    store, es_client, owns_client = _dynamic_contract_store(client)
    try:
        return store.activate(
            dataset_id,
            version,
            expected_digest=expected_digest,
            activated_by=activated_by,
            expected_active_version=expected_active_version,
        )
    finally:
        if owns_client:
            es_client.close()


def get_active_dynamic_dataset_contract(dataset_id: str, *, client=None) -> dict | None:
    """Read an active contract only when its pointer and approved digest agree."""
    store, es_client, owns_client = _dynamic_contract_store(client, read_only=True)
    try:
        return store.get_active(dataset_id)
    finally:
        if owns_client:
            es_client.close()


def list_active_dynamic_dataset_contracts(*, client=None) -> list[dict]:
    """List active contracts only for planner and catalog construction."""
    store, es_client, owns_client = _dynamic_contract_store(client, read_only=True)
    try:
        return store.list_active()
    finally:
        if owns_client:
            es_client.close()


def verify_active_dynamic_dataset_target(
    dataset_id: str,
    *,
    expected_version: str,
    expected_digest: str,
    client=None,
) -> dict:
    """Confirm the active contract is unchanged and its alias still matches."""
    store, es_client, owns_client = _dynamic_contract_store(client, read_only=True)
    try:
        return store.verify_active_target(
            dataset_id,
            expected_version=expected_version,
            expected_digest=expected_digest,
        )
    finally:
        if owns_client:
            es_client.close()


def get_dynamic_dataset_contract_state(
    dataset_id: str,
    version: str,
    *,
    client=None,
) -> dict | None:
    """Read a draft/approved version without making it analytically discoverable."""
    store, es_client, owns_client = _dynamic_contract_store(client, read_only=True)
    try:
        return store.get_contract_state(dataset_id, version)
    finally:
        if owns_client:
            es_client.close()


def register_dynamic_relationship_draft(
    contract: dict, *, submitted_by: str, client=None,
) -> dict:
    """Persist a validated, unapproved relationship contract version."""
    store, es_client, owns_client = _dynamic_relationship_store(client)
    try:
        return store.register_draft(contract, submitted_by=submitted_by)
    finally:
        if owns_client:
            es_client.close()


def approve_dynamic_relationship_contract(
    relationship_id: str,
    version: str,
    *,
    expected_digest: str,
    approved_by: str,
    client=None,
) -> dict:
    """Approve one relationship version by its exact contract digest."""
    store, es_client, owns_client = _dynamic_relationship_store(client)
    try:
        return store.approve(
            relationship_id, version,
            expected_digest=expected_digest, approved_by=approved_by,
        )
    finally:
        if owns_client:
            es_client.close()


def activate_dynamic_relationship_contract(
    relationship_id: str,
    version: str,
    *,
    expected_digest: str,
    activated_by: str,
    expected_active_version: str | None,
    client=None,
) -> dict:
    """Activate a reviewed relationship version with compare-and-set semantics."""
    store, es_client, owns_client = _dynamic_relationship_store(client)
    try:
        return store.activate(
            relationship_id, version,
            expected_digest=expected_digest,
            activated_by=activated_by,
            expected_active_version=expected_active_version,
        )
    finally:
        if owns_client:
            es_client.close()


def get_active_dynamic_relationship_contract(relationship_id: str, *, client=None) -> dict | None:
    """Return one active relationship only while both endpoints remain valid."""
    store, es_client, owns_client = _dynamic_relationship_store(client, read_only=True)
    try:
        return store.get_active(relationship_id)
    finally:
        if owns_client:
            es_client.close()


def verify_active_dynamic_relationship_target(
    relationship_id: str,
    *,
    expected_version: str,
    expected_digest: str,
    client=None,
) -> dict:
    """Recheck the active relationship digest and both endpoint contracts."""
    store, es_client, owns_client = _dynamic_relationship_store(client, read_only=True)
    try:
        return store.verify_active(
            relationship_id,
            expected_version=expected_version,
            expected_digest=expected_digest,
        )
    finally:
        if owns_client:
            es_client.close()


def get_dynamic_relationship_contract_state(
    relationship_id: str,
    version: str,
    *,
    client=None,
) -> dict | None:
    """Read a relationship draft/approval record without activating it."""
    store, es_client, owns_client = _dynamic_relationship_store(client, read_only=True)
    try:
        return store.get_contract_state(relationship_id, version)
    finally:
        if owns_client:
            es_client.close()
