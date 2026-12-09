import asyncio
import json

from tools.agent.analysis_reasoning import (
    build_evidence_packet,
    run_analysis_loop,
    should_use_analysis_agent,
    validate_candidate,
)


def _evidence():
    return [{
        "tool_name": "analyze_university_market",
        "arguments": {"analysis_type": "skill_gaps"},
        "data": {
            "status": "partial_success",
            "dataset_id": "skill_mapping",
            "data_source": {"classification": "synthetic"},
            "results": [{"skill": "git", "market_share_pct": 4.82, "gap_pp": 4.82}],
            "warnings": ["One curriculum source was unavailable."],
        },
    }]


def _candidate(citations=None):
    return {
        "answer": "Git has the largest recorded gap in this result.",
        "claims": [{"text": "Git has a gap of 4.82 percentage points.",
                    "evidence_ids": ["S1_R1"] if citations is None else citations}],
        "limitations": ["The result is based on synthetic evidence."],
        "insufficient_evidence": False,
    }


def test_only_interpretive_domain_requests_use_the_reasoning_agent():
    assert should_use_analysis_agent("analyze_university_market", "Explain why Git ranks first")
    assert should_use_analysis_agent("analyze_university_market", "تحلیل کن کدام مهارت شکاف بیشتری دارد")
    assert not should_use_analysis_agent("get_top_skill_gaps", "Explain the ranking")
    assert not should_use_analysis_agent("analyze_university_market", "فهرست مهارت‌ها را نشان بده")


def test_evidence_packet_assigns_ids_per_result_row_and_preserves_warnings():
    packet, ids = build_evidence_packet(_evidence())
    assert ids == {"S1_META", "S1_R1"}
    assert packet["records"][0]["warnings"] == ["One curriculum source was unavailable."]
    assert packet["records"][1]["data"]["skill"] == "git"


def test_candidate_rejects_missing_or_unknown_citations():
    _, ids = build_evidence_packet(_evidence())
    assert any("no evidence citations" in issue for issue in validate_candidate(_candidate([]), ids))
    assert any("unknown evidence ID" in issue for issue in validate_candidate(_candidate(["S9_R9"]), ids))
    assert validate_candidate(_candidate(), ids) == []


def test_loop_fails_closed_without_evidence_and_does_not_call_model():
    async def scenario():
        async def generate(messages):
            raise AssertionError("model must not be called without evidence")

        result = await run_analysis_loop("Explain the gap", [], generate)
        assert result["status"] == "rejected"
        assert result["answer"] is None

    asyncio.run(scenario())


def test_loop_returns_only_after_analyst_and_critic_pass():
    async def scenario():
        outputs = [
            json.dumps(_candidate()),
            json.dumps({"passed": True, "issues": []}),
        ]
        calls = []
        critic_calls = []

        async def generate(messages):
            calls.append(messages)
            return outputs.pop(0)

        async def review(messages):
            critic_calls.append(messages)
            return outputs.pop(0)

        result = await run_analysis_loop("Explain the gap", _evidence(), generate, review=review)
        assert result["status"] == "verified"
        assert result["attempts"] == 1
        assert len(calls) == 1
        assert len(critic_calls) == 1
        assert "S1_R1" in result["evidence_ids"]

    asyncio.run(scenario())


def test_loop_repairs_invalid_candidate_once_then_fails_closed_if_audit_still_fails():
    async def scenario():
        outputs = [
            json.dumps(_candidate(["UNKNOWN"])),
            json.dumps({"passed": False, "issues": ["citation is unknown"]}),
            json.dumps(_candidate()),
            json.dumps({"passed": False, "issues": ["ranking direction is wrong"]}),
        ]

        async def generate(messages):
            return outputs.pop(0)

        result = await run_analysis_loop("Explain the gap", _evidence(), generate)
        assert result["status"] == "rejected"
        assert result["answer"] is None
        assert result["attempts"] == 2
        assert "ranking direction is wrong" in result["issues"]

    asyncio.run(scenario())
