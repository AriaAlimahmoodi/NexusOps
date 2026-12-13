from scripts.phase4r_d_native import request_variant
from scripts.phase4r_d_score import proposals, slots


def test_native_tool_arguments_normalize_provider_encoding():
    row = {"path": "D", "native_response": {"message": {"tool_calls": [
        {"function": {"name": "propose_goal", "arguments": '{"operation":"count"}'}},
        {"function": {"name": "respond", "arguments": {}}},
    ]}}}
    assert proposals(row) == [{"operation": "count"}]


def test_native_tool_schema_reuses_existing_goal_contract():
    goal = {"type": "object", "properties": {"operation": {"enum": ["count"]}}}
    schema = {"properties": {"goals": {"items": goal}, "dialogue_acts": {}, "reply": {}}}
    payload = {"format": schema, "messages": [
        {"role": "system", "content": "Reference catalog {} Data contracts {} "
                                      "Metric catalog {} Relationship catalog {}"},
        {"role": "user", "content": "Count observations."},
    ]}
    converted = request_variant(payload, "D")
    assert "format" not in converted
    assert converted["tools"][0]["function"]["parameters"] == goal
    assert converted["messages"][1]["content"] == "Count observations."


def test_raw_scoring_preserves_exclusion_and_metric_identity():
    goal = {"operation": "metric", "dataset": "postings", "scope": "operational",
            "filters": [["skills", "neq", "sql"]], "dates": [], "metrics": ["demand_count"]}
    raw = {"operation": "metric", "dataset": "postings", "scope": "operational",
           "filters": [{"field": "skills", "operator": "neq", "value": "SQL"}],
           "metric": "demand_count"}
    assert all(slots({"goal": goal}, [raw]).values())
    raw["filters"][0]["operator"] = "eq"
    assert slots({"goal": goal}, [raw])["filters"] is False
    assert slots({"goal": goal}, []) == {"objective_count": False}
