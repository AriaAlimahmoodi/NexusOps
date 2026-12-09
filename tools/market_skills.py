"""Market demand details from the same pooled input used for ranking."""
from __future__ import annotations

from typing import Any

from config import get_elasticsearch_client
from tools.computational_engine.skill_ids import canonical
from tools.unified_market_analytics import collect_market_skill_metrics


def get_market_skill_details(
    skills: list[str],
    data_classification: str | None = None,
    include_sources: bool = False,
) -> dict[str, Any]:
    """Return pooled demand metrics for the requested skills.

    ``data_classification`` remains as a compatibility argument and is not a
    filter: real and synthetic records are always analyzed together.
    """
    requested = [value.strip() for value in (skills or []) if isinstance(value, str) and value.strip()]
    if not requested:
        return {
            "analysis": "market_skill_details",
            "requested_skills": [],
            "results": [],
            "missing_skills": [],
            "message": "No valid skill names were provided.",
        }

    client = get_elasticsearch_client()
    try:
        rows, sources = collect_market_skill_metrics(client)
    finally:
        client.close()

    requested_keys = {canonical(value) for value in requested}
    results = [
        row for row in rows
        if canonical(str(row.get("skill") or "")) in requested_keys
    ]
    returned_keys = {canonical(str(row.get("skill") or "")) for row in results}
    missing = [value for value in requested if canonical(value) not in returned_keys]
    response: dict[str, Any] = {
        "analysis": "market_skill_details",
        "requested_skills": requested,
        "results": results,
        "missing_skills": missing,
    }
    if include_sources:
        response["source_details"] = sources
    return response
