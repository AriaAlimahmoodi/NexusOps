"""Operational entity keys, exact relationship contracts and domain terms."""

from dataclasses import dataclass

from tools.computational_engine.skill_ids import ALIAS_VERSION, canonical
from tools.dataset_registry import get_operational_contract
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
from tools.datasets.student_outcomes import DATASET_ID as OUTCOMES

CATALOG = "national_curriculum_catalog"
RULES = "national_curriculum_program_rules"
EVIDENCE = "course_skill_evidence"

PROGRAM_KEY = ("program_id",)
PROGRAM_COURSE_KEY = ("program_id", "course_id")
PERSON_KEY = ("person_id",)
EPISODE_KEY = ("person_id", "degree_episode_id")

# Verified witness IDs and posting label used by the existing education consumer.
SKILL_CROSSWALK = (
    (("python", "پایتون"), "python"),
    (("linux", "لینوکس"), "linux"),
    (("javascript", "جاوا اسکریپت"), "javascript"),
    (("powerbi",), "power bi"),
    (("spark",), "apache spark"),
    (("natural_language_processing",), "nlp"),
)

_GLOSSARY = {
    "program": "National program identifier. A title or study level is not an identifier.",
    "program_course": "A course membership in a program. Course code alone is insufficient.",
    "skill": "Canonical skill identifier; raw labels and self-reported skills retain their source meaning.",
    "person": "Synthetic person across enrollments, confined to the student scenario.",
    "degree_episode": "One enrollment trajectory for a person; multiple rows may describe one episode.",
    "posting": "One scenario job ad, scoped by collection batch and posting ID.",
    "documented_mention": "Approved explicit textual evidence in a syllabus, without a proficiency claim.",
    "missing": "No value or observation was recorded. Empty denominators yield no rate.",
    "reviewed_absence": "Explicitly assessed absence under the applicable evidence rule.",
    "zero": "A measured numeric value. It is distinct from missing or inapplicable.",
    "activation_month": "Source activation month; the scenario demand series uses published_at.",
    "collection_batch": "Source snapshot or generator run. Match within the appropriate publication scope.",
    "term_status": "The evidence status of the course term or textual mention.",
    "catalog_program_id": "Program owning the attempted national course membership.",
    "linked_prior_episode_id": "Explicit synthetic prior episode for the same person.",
    "horizon_months": "Months since graduation; zero denotes the graduation baseline.",
    "missing_follow_up": "No qualifying follow-up observation; excluded from the observed rate.",
    "no_job_observed": "A qualifying follow-up with no first job observed; included in the observed denominator.",
}


def glossary_term(term: str) -> str:
    try:
        return _GLOSSARY[term]
    except KeyError:
        raise ValueError(f"Unknown glossary term '{term}'.") from None


_ENTITY_KEYS = {
    "program": PROGRAM_KEY,
    "program_course": PROGRAM_COURSE_KEY,
    "skill": ("skill_id",),
    "person": PERSON_KEY,
    "degree_episode": EPISODE_KEY,
    "posting": ("collection_batch", "posting_id"),
}


def entity_key(entity: str, record: dict) -> tuple[str, ...]:
    try:
        fields = _ENTITY_KEYS[entity]
    except KeyError:
        raise ValueError(f"Unknown entity '{entity}'.") from None
    values = tuple(record.get(field) for field in fields)
    if any(not isinstance(value, str) or not value.strip() for value in values):
        raise ValueError(f"Incomplete {entity} key; expected {', '.join(fields)}.")
    return (canonical(values[0]),) if entity == "skill" else tuple(value for value in values if isinstance(value, str))


@dataclass(frozen=True)
class Endpoint:
    dataset: str
    record_type: str | None
    fields: tuple[str, ...]


@dataclass(frozen=True)
class Relationship:
    left: Endpoint
    right: Endpoint
    cardinality: str
    duplicates: str
    unmatched: str
    qualification: str
    dynamic: bool = False
    relationship_id: str | None = None
    contract_version: str | None = None
    contract_digest: str | None = None
    unmatched_policy: str = "include_anchor"


_RELATIONSHIPS = {
    "course_witness": Relationship(
        Endpoint(CATALOG, "course_membership", PROGRAM_COURSE_KEY),
        Endpoint(EVIDENCE, "evidence", PROGRAM_COURSE_KEY),
        "one to zero or many",
        "Reject ambiguous catalog keys; deduplicate skill mentions for coverage.",
        "Exclude orphan witnesses. An unmatched course has no qualifying recorded witness.",
        "Resolve publication scope first; documented coverage uses approved explicit mentions.",
    ),
    "witness_market_skill": Relationship(
        Endpoint(EVIDENCE, "evidence", ("skill_id",)),
        Endpoint(IRAN_CE_POSTINGS_ID, "posting", ("skills",)),
        "many to many through shared skill IDs",
        "Count each canonical skill at most once per posting.",
        "Retain unknown or unmatched evidence separately; no fuzzy mapping.",
        f"Aggregate each side independently. Reviewed aliases {ALIAS_VERSION}; explicit crosswalk where supported.",
    ),
    "attempt_catalog_course": Relationship(
        Endpoint(OUTCOMES, "academic_course_attempt", ("catalog_program_id", "course_id")),
        Endpoint(CATALOG, "course_membership", PROGRAM_COURSE_KEY),
        "many to one",
        "Retain separate attempts; reject ambiguous catalog membership.",
        "Report unresolved catalog provenance and retain the scenario record.",
        "Use catalog_program_id; the student's program_id can identify a different program.",
    ),
    "feedback_catalog_course": Relationship(
        Endpoint(OUTCOMES, "course_feedback", PROGRAM_COURSE_KEY),
        Endpoint(CATALOG, "course_membership", PROGRAM_COURSE_KEY),
        "many to one",
        "Resolve one catalog key and use latest eligible feedback per person for the mean.",
        "No average for unresolved or empty feedback scope.",
        "Match program and course in the national scenario only.",
    ),
    "profile_status_person": Relationship(
        Endpoint(OUTCOMES, "student_profile", PERSON_KEY),
        Endpoint(OUTCOMES, "student_status", PERSON_KEY),
        "one to zero or many",
        "Use latest eligible status by observed_on then record_id for an as-of person count.",
        "A profile with no qualifying status is outside the as-of count.",
        "Scenario person only. Do not equate distinct people with enrollment episodes.",
    ),
    "episode_component": Relationship(
        Endpoint(OUTCOMES, "academic_path", EPISODE_KEY),
        Endpoint(OUTCOMES, "academic_component", EPISODE_KEY),
        "one to zero or many",
        "Require one path per person and episode; preserve distinct components.",
        "Keep unresolved components separate from matched episodes.",
        "Do not attach rows based only on person_id.",
    ),
    "episode_prior_path": Relationship(
        Endpoint(OUTCOMES, "academic_path", ("person_id", "linked_prior_episode_id")),
        Endpoint(OUTCOMES, "academic_path", EPISODE_KEY),
        "many to zero or one",
        "Require a unique target episode for the same person.",
        "Absent link means no prior path recorded; unresolved explicit link is incomplete evidence.",
        "Synthetic prior history only; never infer a prior episode from degree or enrollment dates.",
    ),
}


def get_relationship(name: str, *, client=None) -> Relationship:
    if name in _RELATIONSHIPS:
        return _RELATIONSHIPS[name]
    from tools.dataset_registry import get_active_dynamic_relationship_contract

    active = get_active_dynamic_relationship_contract(name, client=client)
    if active is None:
        raise ValueError(f"Unsupported relationship '{name}'.")
    contract = active["contract"]

    def endpoint(side):
        value = contract[side]
        return Endpoint(value["dataset_id"], value.get("record_type"), tuple(value["fields"]))

    return Relationship(
        endpoint("left"), endpoint("right"), contract["cardinality"],
        contract["duplicate_policy"], contract["unmatched_policy"], contract["qualification"],
        dynamic=True, relationship_id=active["relationship_id"],
        contract_version=active["contract_version"], contract_digest=active["contract_digest"],
        unmatched_policy=contract["unmatched_policy"],
    )


def list_relationships() -> tuple[str, ...]:
    return tuple(_RELATIONSHIPS)


def relationship_key(name: str, side: str, record: dict, *, client=None) -> tuple[str, ...]:
    """Resolve an exact scalar join key. Skill occurrences have their own normalization."""
    relationship = get_relationship(name, client=client)
    if side not in ("left", "right"):
        raise ValueError("Relationship side must be left or right.")
    endpoint = getattr(relationship, side)
    contract = get_operational_contract(endpoint.dataset)
    if (contract["physical_record_type_field"] and
            record.get("record_type") != endpoint.record_type):
        raise ValueError(f"Relationship requires record type '{endpoint.record_type}'.")
    if name == "witness_market_skill":
        raise ValueError("Compare independently aggregated skill occurrences.")
    result = tuple(record.get(field) for field in endpoint.fields)
    if any(not isinstance(value, str) or not value.strip() for value in result):
        raise ValueError(f"Incomplete relationship key for '{name}'.")
    return tuple(value for value in result if isinstance(value, str))
