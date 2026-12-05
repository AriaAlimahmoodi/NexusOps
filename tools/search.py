import json
import re
from typing import Any

from config import get_elasticsearch_client
from tools.dataset_registry import get_dataset_index, get_dataset_profile


# ============================================================
# Searchable fields
# ============================================================

INDEX_FIELDS = {
    "university_graduates": [
        "graduate_id",
        "major",
        "study_level",
        "job_title",
        "job_field",
        "additional_skills",
    ],
    "university_courses": [
        "course_id",
        "course_name",
        "course_category",
        "skills",
    ],
    "course_graduate_records": [
        "course_id",
        "course_name",
        "graduate_id",
        "job_field",
        "related_skills",
    ],
    "labor_market": [
        "job_title",
        "job_field",
        "skill",
        "experience_level",
        "source_type",
    ],
    "skill_mapping": [
        "course_id",
        "course_name",
        "skill",
    ],
    "national_curriculum_catalog": [
        "course_id", "course_name", "course_name_fa", "course_name_en",
        "specialization_fa", "syllabus_text_fa",
    ],
    "national_curriculum_program_rules": [
        "program_id", "program_name_fa", "degree_level",
        "course_selection_rule", "credits_note",
    ],
}


# ============================================================
# Structured entity patterns
# ============================================================

ENTITY_PATTERNS = {
    "graduate_id": re.compile(
        r"\bG\d{4,}\b",
        re.IGNORECASE,
    ),
    "course_id": re.compile(
        r"\b(?:NCE-MSC-[A-Z0-9_]+-P\d{3}|CSE-\d{3}|(?:SYN(?:-[A-Z0-9]+)+-)?C\d{3,})\b",
        re.IGNORECASE,
    ),
}
SHORT_COURSE_ID_PATTERN = re.compile(r"^C\d{3,}$", re.IGNORECASE)


# ============================================================
# Entity detection
# ============================================================

def detect_entities(
    query: str,
) -> list[dict[str, str]]:
    """
    Detect structured identifiers.

    This function is intentionally language-independent.

    Examples:
        G0001 -> graduate_id
        C013  -> course_id
    """

    detected = []

    for entity_type, pattern in ENTITY_PATTERNS.items():

        for match in pattern.finditer(query):

            value = match.group(0).upper()

            detected.append(
                {
                    "type": entity_type,
                    "value": value,
                }
            )

    # Deduplicate.
    result = []
    seen = set()

    for entity in detected:

        key = (
            entity["type"],
            entity["value"].casefold(),
        )

        if key in seen:
            continue

        seen.add(key)
        result.append(entity)

    return result


# ============================================================
# Exact entity query
# ============================================================

def build_entity_query(
    entity_type: str,
    entity_value: str,
) -> dict[str, Any]:

    if entity_type not in {
        "graduate_id",
        "course_id",
    }:
        raise ValueError(
            f"Unsupported structured entity type: {entity_type}"
        )

    return {
        "term": {
            entity_type: entity_value,
        }
    }


def resolve_course_identifier(
    course_id: str,
    data_classification: str,
) -> dict[str, Any]:
    """Resolve a short course suffix without selecting an arbitrary program."""
    normalized_id = course_id.strip().upper()
    if not SHORT_COURSE_ID_PATTERN.fullmatch(normalized_id):
        return {
            "status": "exact",
            "requested_course_id": normalized_id,
            "resolved_course_id": normalized_id,
            "candidates": [],
        }
    if data_classification not in {"synthetic", "real"}:
        raise ValueError(
            "data_classification must be explicitly 'synthetic' or 'real'."
        )

    index = get_dataset_index("university_courses", data_classification)
    es = get_elasticsearch_client()
    try:
        if not es.indices.exists(index=index):
            if data_classification == "synthetic":
                raise ValueError(
                    f"Registered synthetic index '{index}' is unavailable."
                )
            return {
                "status": "not_found",
                "requested_course_id": normalized_id,
                "resolved_course_id": None,
                "candidates": [],
            }

        response = es.search(
            index=index,
            size=0,
            query={
                "bool": {
                    "filter": [
                        {"term": {"data_classification": data_classification}},
                        {
                            "bool": {
                                "should": [
                                    {"term": {"course_id": normalized_id}},
                                    {
                                        "wildcard": {
                                            "course_id": {
                                                "value": f"*-{normalized_id}"
                                            }
                                        }
                                    },
                                ],
                                "minimum_should_match": 1,
                            }
                        },
                    ]
                }
            },
            aggs={
                "course_candidates": {
                    "terms": {
                        "field": "course_id",
                        "size": 1000,
                        "order": {"_key": "asc"},
                    },
                    "aggs": {
                        "course_names": {
                            "terms": {"field": "course_name", "size": 1}
                        }
                    },
                }
            },
        )
    finally:
        es.close()

    buckets = (
        response.get("aggregations", {})
        .get("course_candidates", {})
        .get("buckets", [])
    )
    candidates = [
        {
            "course_id": bucket.get("key"),
            "course_name": (
                bucket.get("course_names", {})
                .get("buckets", [{}])[0]
                .get("key")
            ),
        }
        for bucket in buckets
        if isinstance(bucket.get("key"), str)
    ]
    status = "not_found" if not candidates else (
        "unique" if len(candidates) == 1 else "ambiguous"
    )
    return {
        "status": status,
        "requested_course_id": normalized_id,
        "resolved_course_id": (
            candidates[0]["course_id"] if len(candidates) == 1 else None
        ),
        "candidates": candidates,
    }


# ============================================================
# Natural-language fallback
# ============================================================

def build_text_query(
    query: str,
    fields: list[str],
) -> dict[str, Any]:

    return {
        "multi_match": {
            "query": query,
            "fields": fields,
            "type": "best_fields",
            "operator": "or",
        }
    }


# ============================================================
# Main search tool
# ============================================================

def search_elasticsearch(
    query: str,
    data_classification: str | None = None,
) -> str:
    """
GENERAL DOCUMENT SEARCH TOOL.

PURPOSE:
Search individual documents and records in Elasticsearch.

USE THIS TOOL ONLY FOR:
- Searching graduate records.
- Looking up a specific graduate ID such as G0001.
- Searching university courses.
- Looking up course IDs such as C013.
- Finding general records by textual keywords.
- Retrieving individual documents from indexed datasets.

DO NOT USE THIS TOOL FOR:
- Ranking market skills.
- Calculating average market demand.
- Calculating total market frequency.
- Finding top demanded skills.
- Ranking university-market skill gaps.
- Comparing market demand statistics.
- Performing aggregation-based analytics.

IMPORTANT:
Dedicated analytics tools must be used for market statistics
and university-market gap analysis.

This tool performs document retrieval, not analytical aggregation.

    """

    if data_classification not in {"synthetic", "real"}:
        raise ValueError(
            "data_classification must be explicitly 'synthetic' or 'real'."
        )

    query = query.strip()

    if not query:
        return json.dumps(
            {
                "error": "Query must not be empty."
            },
            ensure_ascii=False,
        )

    detected_entities = detect_entities(query)
    course_entities = [
        entity for entity in detected_entities
        if entity["type"] == "course_id"
    ]
    graduate_entities = [
        entity for entity in detected_entities
        if entity["type"] == "graduate_id"
    ]
    entity_resolution = None
    resolved_course_id = None
    if (
        len(course_entities) == 1
        and not graduate_entities
        and SHORT_COURSE_ID_PATTERN.fullmatch(course_entities[0]["value"])
    ):
        entity_resolution = resolve_course_identifier(
            course_entities[0]["value"],
            data_classification,
        )
        if entity_resolution["status"] in {"ambiguous", "not_found"}:
            return json.dumps(
                {
                    "query": query,
                    "data_source": {
                        "classification": data_classification,
                        "indexes": [
                            get_dataset_index(
                                "university_courses", data_classification
                            )
                        ],
                    },
                    "detected_entities": detected_entities,
                    "entity_resolution": entity_resolution,
                    "total_returned": len(entity_resolution["candidates"]),
                    "results": [
                        {
                            "index": "university_courses",
                            "score": 1.0,
                            "id": candidate["course_id"],
                            "data": candidate,
                        }
                        for candidate in entity_resolution["candidates"]
                    ],
                },
                ensure_ascii=False,
                indent=2,
            )
        resolved_course_id = entity_resolution["resolved_course_id"]

    es = get_elasticsearch_client()

    results = []
    searched_indexes = []

    try:

        for dataset_id, fields in INDEX_FIELDS.items():
            if detected_entities and not any(
                entity["type"] in fields for entity in detected_entities
            ):
                continue

            profile = get_dataset_profile(dataset_id)
            supported = profile.get("supported_classifications")
            if supported and data_classification not in supported:
                continue
            index = get_dataset_index(dataset_id, data_classification)

            if not es.indices.exists(index=index):
                if data_classification == "synthetic":
                    raise ValueError(
                        f"Registered synthetic index '{index}' is unavailable."
                    )
                continue
            searched_indexes.append(index)

            # ------------------------------------------------
            # Search each structured entity independently.
            #
            # This is important for comparisons:
            #
            # Kubernetes vs DevOps
            #
            # and for multiple IDs.
            # ------------------------------------------------

            if detected_entities:

                for entity in detected_entities:

                    entity_type = entity["type"]
                    entity_value = entity["value"]

                    if entity_type not in fields:
                        continue

                    search_value = (
                        resolved_course_id
                        if entity_type == "course_id" and resolved_course_id
                        else entity_value
                    )
                    search_query = build_entity_query(
                        entity_type=entity_type,
                        entity_value=search_value,
                    )

                    response = es.search(
                        index=index,
                        size=20,
                        query={
                            "bool": {
                                "filter": [
                                    {"term": {"data_classification": data_classification}},
                                    search_query,
                                ]
                            }
                        },
                    )

                    for hit in response["hits"]["hits"]:

                        results.append(
                            {
                                "index": index,
                                "score": hit["_score"],
                                "id": hit["_id"],
                                "data": hit["_source"],
                            }
                        )

            # ------------------------------------------------
            # Natural-language fallback
            # ------------------------------------------------

            else:

                search_query = build_text_query(
                    query=query,
                    fields=fields,
                )

                response = es.search(
                    index=index,
                    size=20,
                    query={
                        "bool": {
                            "filter": [
                                {"term": {"data_classification": data_classification}},
                                search_query,
                            ]
                        }
                    },
                )

                for hit in response["hits"]["hits"]:

                    results.append(
                        {
                            "index": index,
                            "score": hit["_score"],
                            "id": hit["_id"],
                            "data": hit["_source"],
                        }
                    )

        # ----------------------------------------------------
        # Deduplicate identical records.
        # ----------------------------------------------------

        unique_results = []
        seen = set()

        for item in results:

            key = (
                item["index"],
                item["id"],
            )

            if key in seen:
                continue

            seen.add(key)
            unique_results.append(item)

        unique_results.sort(
            key=lambda item: item["score"] or 0,
            reverse=True,
        )

        return json.dumps(
            {
                "query": query,
                "data_source": {
                    "classification": data_classification,
                    "indexes": searched_indexes,
                },
                "detected_entities": detected_entities,
                **(
                    {"entity_resolution": entity_resolution}
                    if entity_resolution is not None
                    else {}
                ),
                "total_returned": len(unique_results),
                "results": unique_results[:50],
            },
            ensure_ascii=False,
            indent=2,
        )

    except Exception as exc:

        return json.dumps(
            {
                "error": "Elasticsearch search failed.",
                "details": str(exc),
            },
            ensure_ascii=False,
        )

    finally:
        es.close()