from __future__ import annotations

import pytest

from scripts.live_concurrency_acceptance import (
    REFERENCE_PATH,
    build_cases,
    evaluate_response,
    get_chat_endpoint,
)
from scripts.run_agent_e2e import DEFAULT_PRODUCTION_CHAT_URL, load_reference


def test_live_concurrency_cases_use_unique_sessions_and_cover_both_languages():
    cases = build_cases("run-token")

    assert len(cases) == 3
    assert len({case["session_id"] for case in cases}) == 3
    assert {case["expected_language"] for case in cases} == {"fa", "en"}
    assert [case["test_id"] for case in cases] == ["C01", "C02", "C03"]
    assert all("synthetic" in case["chat_input"].casefold() for case in cases)


def test_concurrency_endpoint_is_limited_to_the_verified_local_chat_route(monkeypatch):
    monkeypatch.delenv("NEXUSOPS_PRODUCTION_CHAT_URL", raising=False)
    assert get_chat_endpoint() == DEFAULT_PRODUCTION_CHAT_URL

    monkeypatch.setenv(
        "NEXUSOPS_PRODUCTION_CHAT_URL",
        "https://example.invalid/webhook/chat",
    )
    with pytest.raises(RuntimeError, match="verified local Chat Trigger route"):
        get_chat_endpoint()


def test_live_count_acceptance_requires_exact_value_and_expected_language():
    case = build_cases("run")[0]
    reference = load_reference(REFERENCE_PATH)
    expected_count = reference["graduate_count"]

    good = evaluate_response(
        case, 200, {"output": str(expected_count)}, reference
    )
    grouped_value = evaluate_response(
        case, 200, {"output": f"{expected_count:,}"}, reference
    )
    wrong_value = evaluate_response(
        case, 200, {"output": str(expected_count + 1)}, reference
    )
    extra_text = evaluate_response(
        case, 200, {"output": f"Count: {expected_count}"}, reference
    )
    wrong_language = evaluate_response(
        case, 200, {"output": f"تعداد کل فارغ‌التحصیلان {expected_count} نفر است"},
        reference,
    )

    assert good["status"] == "PASS"
    assert grouped_value["status"] == "PASS"
    assert wrong_value["status"] == "FAIL"
    assert extra_text["status"] == "FAIL"
    assert wrong_language["status"] == "FAIL"
    assert good["response_sha256"]
    assert "response_excerpt" not in good


def test_live_course_ambiguity_acceptance_lists_every_full_id_in_persian():
    case = build_cases("run")[1]
    candidates = load_reference(REFERENCE_PATH)["short_course_id_candidates"]["C002"]
    good_text = "شناسه کوتاه C002 مبهم است. گزینه‌ها: " + ", ".join(candidates)

    good = evaluate_response(case, 200, {"output": good_text})
    missing_candidate = evaluate_response(
        case, 200, {"output": "شناسه کوتاه C002 مبهم است. گزینه‌ها: " + candidates[0]}
    )
    wrong_language = evaluate_response(
        case,
        200,
        {"output": "The short ID C002 is ambiguous. " + ", ".join(candidates)},
    )

    assert good["status"] == "PASS"
    assert missing_candidate["status"] == "FAIL"
    assert wrong_language["status"] == "FAIL"


def test_live_skill_gap_acceptance_matches_unique_reference_rows_and_scores():
    case = build_cases("run")[2]
    reference = load_reference(REFERENCE_PATH)
    expected = reference["top_skill_gaps"][:5]
    rows = [
        f"{index}. {item['skill']} — شکاف {item['maximum_market_gap']} "
        f"(درس {item['witness_course_id']})"
        for index, item in enumerate(expected, 1)
    ]
    valid = {"output": "\n".join(rows)}
    repeated_skill = {"output": "\n".join([rows[0]] * 5)}
    wrong_metric = {"output": "\n".join(
        [rows[0].replace(str(expected[0]["maximum_market_gap"]), "1.11"), *rows[1:]]
    )}

    assert evaluate_response(case, 200, valid, reference)["status"] == "PASS"
    assert evaluate_response(case, 200, repeated_skill, reference)["status"] == "FAIL"
    assert evaluate_response(case, 200, wrong_metric, reference)["status"] == "FAIL"


def test_live_acceptance_fails_closed_for_http_and_execution_integrity_errors():
    case = build_cases("run")[0]
    expected_count = load_reference(REFERENCE_PATH)["graduate_count"]

    http_failure = evaluate_response(case, 503, {"output": "service unavailable"})
    incomplete = evaluate_response(
        case,
        200,
        {"output": f"{expected_count}\nExecution status: partial_failure"},
    )

    assert http_failure["status"] == "FAIL"
    assert incomplete["status"] == "FAIL"
