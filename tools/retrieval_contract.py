"""Prepare bounded V1 evidence requests without opening a backend connection."""

from dataclasses import dataclass
from typing import Literal

from tools.analytical_access import ReadRequest, validate_read_request
from tools.analytics_engine.models import FilterCondition, FilterGroup
from tools.conversation_semantics import PROTECTED_IDENTITY_FIELDS
from tools.dataset_registry import get_operational_contract, resolve_scope
from tools.search import build_text_query


MAX_RESULTS = 100
MAX_QUERY_LENGTH = 500

# Public evidence fields only. Mapping, roles, aliases and classification come
# from the registry. Person-level outcome rows require a separate release policy.
_EVIDENCE_FIELDS = {
    "national_curriculum_catalog": (
        "course_id", "program_id", "course_name_fa", "course_name_en", "study_level", "credits",
        "specialization", "specialization_fa", "syllabus_text_fa", "syllabus_source_pages",
    ),
    "national_curriculum_program_rules": (
        "program_id", "program_name_fa", "degree_level", "course_selection_rule",
        "stated_course_selection_reference", "credits_note", "requirements_source_pdf_pages",
    ),
    "course_skill_evidence": (
        "program_id", "course_id", "course_name_fa", "study_level", "specialization",
        "skill_id", "skill_name_fa", "source_phrase", "pdf_page_start", "pdf_page_end",
        "syllabus_source_pages", "review_status",
    ),
    "job_postings_synthetic_iran_ce": (
        "posting_id", "posting_title", "job_field", "skills", "activation_month",
    ),
}
_PROVENANCE_FIELDS = (
    "source", "source_document", "source_url", "source_document_sha256", "collection_batch",
    "observed_at", "published_at", "valid_from", "valid_until",
)


def retrieval_prompt_catalog(contracts):
    """Describe approved record kinds and searchable evidence fields to the planner.

    This is derived from the public projection and mapped contracts used by
    ``prepare_retrieval``. It guides source selection; validation and projection
    authorization remain in the retrieval contract.
    """
    result = {}
    for dataset, evidence_fields in _EVIDENCE_FIELDS.items():
        contract = contracts.get(dataset)
        if not isinstance(contract, dict):
            continue
        mapped = contract.get("fields", {})
        content_fields = [
            name for name in evidence_fields
            if isinstance(mapped.get(name), dict)
            and mapped[name].get("type") == "text"
            and name not in PROTECTED_IDENTITY_FIELDS
        ]
        if not content_fields:
            continue
        result[dataset] = {
            "record_kinds": list(contract.get("record_types", {})),
            "content_fields": content_fields,
        }
    return result


class RetrievalRequestError(ValueError):
    def __init__(
        self,
        code: Literal["invalid_request", "unauthorized_scope", "unsupported_field", "unsupported_filter"],
        message: str,
    ):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class RetrievalRequest:
    dataset: str
    query: str | None = None
    filters: tuple[FilterCondition | FilterGroup, ...] = ()
    fields: tuple[str, ...] = ()
    scope: Literal["operational", "reference"] = "operational"
    classification: Literal["real", "synthetic"] | None = None
    record_type: str | None = None
    limit: int = 20


@dataclass(frozen=True)
class PreparedRetrieval:
    selection: ReadRequest
    alias: str
    classification: str
    text_query: dict | None


def _filter_fields(filters):
    for node in filters:
        if isinstance(node, FilterGroup):
            yield from _filter_fields(node.conditions)
        else:
            yield node.field


def prepare_retrieval(request: RetrievalRequest) -> PreparedRetrieval:
    """Validate an explicit dataset selection and prepare its lexical clause."""
    if not isinstance(request, RetrievalRequest) or not isinstance(request.dataset, str):
        raise RetrievalRequestError("invalid_request", "Provide a typed retrieval request.")
    if request.scope not in ("operational", "reference"):
        raise RetrievalRequestError("invalid_request", "Unknown retrieval scope.")
    try:
        (alias,) = resolve_scope(
            request.scope, dataset_id=request.dataset, classification=request.classification,
        )
    except ValueError as exc:
        raise RetrievalRequestError("unauthorized_scope", "Dataset or classification is outside this scope.") from exc
    if request.scope == "reference" or request.dataset not in _EVIDENCE_FIELDS:
        raise RetrievalRequestError("unauthorized_scope", "This source has no approved evidence projection.")
    if type(request.limit) is not int or not 1 <= request.limit <= MAX_RESULTS:
        raise RetrievalRequestError("invalid_request", "Result limit must be between 1 and 100.")
    if request.query is None:
        query = None
        if not request.filters:
            raise RetrievalRequestError("invalid_request", "Supply text or an explicit structured filter.")
    elif not isinstance(request.query, str) or not (query := request.query.strip()) or len(query) > MAX_QUERY_LENGTH:
        raise RetrievalRequestError("invalid_request", "Text must contain between 1 and 500 characters.")

    contract = get_operational_contract(request.dataset)
    mapped = contract["fields"]
    evidence = tuple(name for name in _EVIDENCE_FIELDS[request.dataset] if name in mapped)
    provenance = tuple(name for name in _PROVENANCE_FIELDS if name in mapped)
    allowed = (set(evidence) | set(provenance)) - PROTECTED_IDENTITY_FIELDS
    if not isinstance(request.fields, tuple) or any(
        not isinstance(name, str) or name not in allowed for name in request.fields
    ):
        raise RetrievalRequestError("unsupported_field", "Projection contains an unavailable field.")
    if not allowed:
        raise RetrievalRequestError("unauthorized_scope", "No approved evidence fields are mapped.")
    searchable = [name for name in evidence if name in allowed and mapped[name]["type"] == "text"]
    if query is not None and not searchable:
        raise RetrievalRequestError("unsupported_field", "The dataset has no approved analyzed text fields.")

    selected = request.fields or tuple(name for name in evidence if name in allowed)
    required = searchable if query is not None else []
    if "review_status" in allowed:
        required = [*required, "review_status"]
    projection = tuple(dict.fromkeys((*selected, *required, *(name for name in provenance if name in allowed))))
    selection = ReadRequest(
        request.dataset, "select", fields=projection, filters=request.filters,
        record_type=request.record_type, limit=request.limit,
    )
    try:
        validate_read_request(selection)
    except (ValueError, TypeError) as exc:
        raise RetrievalRequestError("unsupported_filter", "Filter or record type violates the dataset contract.") from exc
    if any(name not in allowed for name in _filter_fields(request.filters)):
        raise RetrievalRequestError("unsupported_filter", "Filter contains an unavailable field.")

    return PreparedRetrieval(
        selection, alias, contract["classification"],
        build_text_query(query, searchable) if query is not None else None,
    )
