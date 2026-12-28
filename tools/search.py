import json
import re
from typing import Any

from config import get_serving_elasticsearch_client as get_elasticsearch_client
from tools.dataset_registry import get_dataset_index, get_dataset_profile, list_registered_datasets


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
        r"\b(?:NCE-MSC-[A-Z0-9_]+-P\d{3}|CSE-\d{3,}|(?:SYN(?:-[A-Z0-9]+)+-)?C\d{3,})\b",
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

def _build_original_text_query(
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


# nexusops_persian_text_variants
def build_text_query(query: str, fields: list[str]) -> dict[str, Any]:
    original = _build_original_text_query(query, fields)
    table = {0x064A: 0x06CC, 0x0643: 0x06A9, 0x200C: 0x20}
    normalized = " ".join(query.translate(table).split())
    if normalized == query:
        return original
    alternate = _build_original_text_query(normalized, fields)
    return {"dis_max": {"queries": [original, alternate]}}


# NEXUSOPS_GLOBAL_ELK_SEARCH_V1
def search_all_registered_elasticsearch(query: str, limit: int = 20) -> dict[str, Any]:
    """Search all active application indices in one pooled Elasticsearch request."""
    query = query.strip() if isinstance(query, str) else ""
    if not query:
        raise ValueError("Query must not be empty.")
    if len(query) > 500:
        raise ValueError("Query must be 500 characters or fewer.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be an integer between 1 and 100.")

    client = get_elasticsearch_client()
    live_targets: dict[str, dict[str, Any]] = {}
    stale_registry_targets: list[dict[str, Any]] = []
    inventory_errors: list[dict[str, Any]] = []
    try:
        registered = list_registered_datasets()
        registered_by_target: dict[str, str] = {}
        registered_classification: dict[str, str] = {}
        for dataset in registered:
            for target in dataset.get("query_targets", []):
                index = target.get("index")
                if isinstance(index, str) and index:
                    registered_by_target[index] = dataset.get("dataset_id", "registered_dataset")
                    registered_classification[index] = target.get("classification", "unspecified")

        # A stale registry name is recorded for cleanup, while the actual live
        # aliases and indices below define the one search request's target set.
        alias_inventory = client.indices.get_alias(index="*,-.*")
        covered_concrete: set[str] = set()
        for concrete_index, metadata in alias_inventory.items():
            aliases = metadata.get("aliases") or {}
            for alias in aliases:
                alias_folded = alias.casefold()
                if alias.startswith(".") or "migration" in alias_folded or "__alias__" in alias_folded:
                    continue
                classification = (
                    "real" if alias_folded.endswith("_real") else
                    "synthetic" if alias_folded.endswith("_synthetic") else
                    registered_classification.get(alias, "unspecified")
                )
                base = alias_folded.removesuffix("_real").removesuffix("_synthetic")
                dataset_id = base if base in {row.get("dataset_id") for row in registered} else "unregistered_alias"
                live_targets[alias] = {
                    "index": alias,
                    "dataset_id": dataset_id,
                    "classification": classification,
                    "concrete_index": concrete_index,
                }
                covered_concrete.add(concrete_index)

        physical_indices = client.indices.get(index="*,-.*")
        for concrete_index in physical_indices:
            folded = concrete_index.casefold()
            if concrete_index.startswith(".") or "migration" in folded or "__v_" in folded or "_restore_" in folded or concrete_index in covered_concrete:
                continue
            classification = (
                "real" if re.search(r"_real(?:__v_|$)", folded) else
                "synthetic" if re.search(r"_synthetic(?:__v_|$)", folded) else
                "unspecified"
            )
            live_targets[concrete_index] = {
                "index": concrete_index,
                "dataset_id": "unaliased_index",
                "classification": classification,
                "concrete_index": concrete_index,
            }

        for index, dataset_id in registered_by_target.items():
            if index in live_targets:
                continue
            if client.indices.exists(index=index):
                if index in covered_concrete:
                    continue
                folded = index.casefold()
                classification = (
                    "real" if re.search(r"_real(?:__v_|$)", folded) else
                    "synthetic" if re.search(r"_synthetic(?:__v_|$)", folded) else
                    registered_classification.get(index, "unspecified")
                )
                live_targets[index] = {
                    "index": index,
                    "dataset_id": dataset_id,
                    "classification": classification,
                    "concrete_index": index,
                }
            else:
                stale_registry_targets.append({
                    "dataset_id": dataset_id,
                    "index": index,
                    "classification": registered_classification.get(index, "unspecified"),
                    "status": "missing_registry_target",
                })

        indices = sorted(live_targets)
        if not indices:
            return {
                "status": "partial_failure" if stale_registry_targets else "no_sources",
                "query": query,
                "limit": limit,
                "total_returned": 0,
                "results": [],
                "searched_sources": [],
                "source_count": 0,
                "stale_registry_targets": stale_registry_targets,
                "stale_registry_target_count": len(stale_registry_targets),
                "source_scope": "all active non-system aliases and unaliased non-migration application indices",
                "query_mode": "single_pooled_request",
                "elasticsearch_request_count": 0,
                "document_search_only": True,
            }

        response = client.search(
            index=indices,
            size=limit,
            allow_partial_search_results=False,
            query={
                "simple_query_string": {
                    "query": query,
                    "fields": ["*"],
                    "default_operator": "or",
                    "analyze_wildcard": False,
                }
            },
        )
        hits = response.get("hits", {}).get("hits", [])
        target_by_concrete = {
            target.get("concrete_index"): target
            for target in live_targets.values()
            if target.get("concrete_index")
        }
        results: list[dict[str, Any]] = []
        for hit in hits:
            concrete = hit.get("_index", "")
            row = hit.get("_source") or {}
            target = live_targets.get(concrete) or target_by_concrete.get(concrete, {})
            classification = row.get("data_classification") or target.get("classification", "unspecified")
            if classification not in {"real", "synthetic"}:
                classification = target.get("classification", "unspecified")
            results.append({
                "dataset_id": target.get("dataset_id", "unregistered_index"),
                "index": concrete,
                "classification": classification,
                "source": row.get("source") or row.get("source_name"),
                "score": hit.get("_score"),
                "id": hit.get("_id"),
                "data": row,
            })

        total_info = response.get("hits", {}).get("total", 0)
        total = total_info.get("value", 0) if isinstance(total_info, dict) else total_info
        searched_sources = [
            {**target, "status": "included_in_single_pooled_search"}
            for target in live_targets.values()
        ]
        return {
            "status": "success" if results else "no_matches",
            "query": query,
            "limit": limit,
            "total_returned": len(results),
            "total_matches": total,
            "results": results,
            "searched_sources": searched_sources,
            "source_count": len(searched_sources),
            "stale_registry_targets": stale_registry_targets,
            "stale_registry_target_count": len(stale_registry_targets),
            "source_scope": "all active non-system aliases and unaliased non-migration application indices",
            "query_mode": "single_pooled_request",
            "elasticsearch_request_count": 1,
            "document_search_only": True,
        }
    except Exception as exc:
        return {
            "status": "partial_failure",
            "query": query,
            "limit": limit,
            "total_returned": 0,
            "results": [],
            "searched_sources": [],
            "source_count": len(live_targets),
            "stale_registry_targets": stale_registry_targets,
            "stale_registry_target_count": len(stale_registry_targets),
            "source_inventory_errors": inventory_errors,
            "error_type": type(exc).__name__,
            "source_scope": "all active non-system aliases and unaliased non-migration application indices",
            "query_mode": "single_pooled_request",
            "elasticsearch_request_count": 1 if live_targets else 0,
            "document_search_only": True,
        }
    finally:
        close = getattr(client, "close", None)
        if callable(close):
            close()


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
