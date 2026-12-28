from types import SimpleNamespace
import json
import pytest

from scripts.score_phase4r_g import rescore
from scripts.phase4r_f_executable import (
    expected_dialogue_status, goal_contract_matches, numeric_response_matches,
)


@pytest.fixture(autouse=True)
def _use_static_dataset_registry(monkeypatch):
    """Offline scoring fixtures must not depend on the live ES registry."""
    monkeypatch.setattr(
        "tools.dataset_registry.list_active_dynamic_dataset_contracts",
        lambda *args, **kwargs: [],
    )


def test_social_label_is_status_normalization_not_original_strict_match():
    assert "general" != "dialogue"
    assert expected_dialogue_status("dialogue", "general")
    assert not expected_dialogue_status("unsupported", "general")


def test_goal_contract_requires_all_expected_objectives_and_fields():
    assert goal_contract_matches([{"operation": "count", "dataset": "jobs"}],
                                 [{"operation": "count", "dataset": "jobs"}])
    assert not goal_contract_matches([{"operation": "count", "dataset": "jobs"}],
                                    [{"operation": "count", "dataset": "jobs"},
                                     {"operation": "group", "dataset": "jobs"}])
    assert not goal_contract_matches([{"operation": "count", "dataset": "other"}],
                                     [{"operation": "count", "dataset": "jobs"}])


def test_numeric_score_requires_result_value_and_rejects_unsupported_claims():
    read = SimpleNamespace(data={"total_documents": 1})
    reply = SimpleNamespace(execution=SimpleNamespace(steps=[SimpleNamespace(read=read)]))
    assert numeric_response_matches("نتیجه ۱ است؛ سال ۲۰۲۲.", [reply], "Count postings in 2022")
    assert not numeric_response_matches("There are 2 postings.", [reply], "Count postings")
    assert numeric_response_matches("There is 1 posting.", [reply], "Count postings")
    assert numeric_response_matches("There is one posting.", [reply], "Count postings")


def test_numeric_score_is_unavailable_without_count_evidence():
    reply = SimpleNamespace(execution=None)
    assert numeric_response_matches("There are 3 items.", [reply], "Show groups") is None


def test_offline_rescore_replays_captured_response_without_provider_calls(tmp_path):
    text = "Count job postings."
    fixture = [{"id": "controlled", "text": text, "goals": [{
        "dataset": "job_postings_synthetic_iran_ce", "operation": "count", "scope": "operational"
    }], "status": "verified"}]
    proposal = {"dialogue_acts": [], "goals": [{
        "dataset": "job_postings_synthetic_iran_ce", "operation": "count",
        "scope": "operational", "goal_span": text,
    }], "reply": None}
    attempt = {"response": {"role": "assistant", "content": json.dumps(proposal)},
               "http_attempted": True, "elapsed_ms": 2.0, "input_tokens": 9, "output_tokens": 4}
    source = tmp_path / "capture.json"
    fixture_path = tmp_path / "fixture.json"
    output = tmp_path / "rescore.json"
    source.write_text(json.dumps([{"id": "controlled", "provider": "ollama", "compact": False,
                                  "attempts": [attempt]}]), encoding="utf-8")
    fixture_path.write_text(json.dumps(fixture), encoding="utf-8")

    result = rescore(source, fixture_path, output)
    row, = result["turns"]
    assert row["first_attempt_success"] is True
    assert row["final_task_success"] is True
    assert row["replayed_model_calls"] == 1
    assert result["unexecuted_combinations"] == 1
