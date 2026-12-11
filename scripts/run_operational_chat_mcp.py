"""MCP entry point for the Persian chat workflow."""
import os

from server import server, run_sync_tool
from config import get_elasticsearch_client
from tools.computational_engine.completed_course_coverage import answer_path_question, completed_required_path
from tools.operational_chat_metrics import answer_metric
from tools.persian_ui import education_chat, market_chat, student_outcomes_chat
from tools.dataset_registry import DATASET_PROFILES
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID, IRAN_CE_POSTINGS_PROFILE
from tools.datasets.student_outcomes import STUDENT_OUTCOMES_PROFILE

for profile in (IRAN_CE_POSTINGS_PROFILE, STUDENT_OUTCOMES_PROFILE):
    DATASET_PROFILES[profile["dataset_id"]] = profile


def answer_operational(question, dataset_id=""):
    """Read the selected operational domain and return its evidence envelope."""
    with get_elasticsearch_client() as client:
        metric = answer_path_question(client, question) if dataset_id in {"", student_outcomes_chat.DATASET_ID} else None
        if metric is None and (not dataset_id or dataset_id == IRAN_CE_POSTINGS_ID):
            metric = answer_metric(client, question)
        if metric is not None:
            result = metric
        elif dataset_id == student_outcomes_chat.DATASET_ID or (
            not dataset_id and student_outcomes_chat.select_outcomes(question)
        ):
            result = student_outcomes_chat.answer_selected(client, question)
        elif not dataset_id and education_chat.select_education(question):
            result = education_chat.answer_education(client, question)
        elif dataset_id == IRAN_CE_POSTINGS_ID or (
            not dataset_id and market_chat.select_market(question) == IRAN_CE_POSTINGS_ID
        ):
            result = market_chat.answer_scenario(client, question)
        elif not dataset_id and market_chat.select_market(question) == "jobvision_python_count":
            result = market_chat.answer_jobvision_python(client)
        else:
            return {"status": "unsupported", "reason": "No operational chat intent matched."}
    return {"status": "success", **result}


@server.tool(name="answer_operational_chat")
async def answer_operational_chat(question: str, dataset_id: str = "") -> str:
    """Answer operational market, national curriculum or student questions with source evidence."""
    return await run_sync_tool("answer_operational_chat", answer_operational, question, dataset_id)


def _completed_path(person_id, skill_id, degree_episode_id, scope="mandatory", include_components=False):
    with get_elasticsearch_client() as client:
        return completed_required_path(
            client, person_id, skill_id, degree_episode_id,
            scope=scope, include_components=include_components,
        )


@server.tool(name="completed_required_path")
async def completed_path(
    person_id: str,
    skill_id: str,
    degree_episode_id: str | None = None,
    scope: str = "mandatory",
    include_components: bool = False,
) -> str:
    """Measure course or whole-degree skill coverage for one synthetic episode."""
    return await run_sync_tool(
        "completed_required_path", _completed_path, person_id, skill_id,
        degree_episode_id, scope, include_components,
    )


if __name__ == "__main__":
    server.run(transport="streamable-http", host=os.getenv("NEXUSOPS_MCP_HOST", "127.0.0.1"),
               port=int(os.getenv("NEXUSOPS_MCP_PORT", "8001")), streamable_http_path="/mcp")
