from tools.unified_market_analytics import get_top_market_skills as _get_top_market_skills


def _require_synthetic_classification(data_classification: str | None) -> str:
    if data_classification != "synthetic":
        raise ValueError(
            "data_classification must be explicitly 'synthetic' for this legacy skill-mapping view."
        )
    from tools.dataset_registry import get_dataset_index

    return get_dataset_index("skill_mapping", data_classification)


def get_top_market_skills(
    limit: int = 10,
    data_classification: str | None = None,
    include_sources: bool = False,
) -> dict:
    """
LABOR MARKET ANALYTICS TOOL.

MANDATORY USE CASES:
- Finding the most demanded market skills.
- Ranking skills by average demand score.
- Retrieving total market frequency for skills.
- Comparing market demand between skills.
- Identifying skills with high average demand.
- Answering questions about labor-market skill popularity.

RETURNS:
- skill
- average_demand_score
- total_frequency
- record_count

RANKING:
Skills are ranked by average_demand_score in descending order.

IMPORTANT:
For questions involving average demand or total market frequency,
this tool MUST be used instead of search_elasticsearch.

LIMITATION:
This tool returns only the top N skills.
It does not support arbitrary threshold filtering
or guaranteed retrieval of every skill.
"""

    # data_classification remains accepted for clients on the previous schema;
    # it no longer filters the shared real+synthetic input.
    return _get_top_market_skills(limit, include_sources=include_sources)


def get_top_skill_gaps(
    limit: int = 10,
    data_classification: str | None = None,
) -> dict:
    """Rank national curriculum gaps against one pooled real+synthetic market."""
    from tools.national_curriculum_gaps import get_top_national_curriculum_gaps

    # Compatibility argument for the old MCP schema; it does not filter inputs.
    return get_top_national_curriculum_gaps(limit=limit)
