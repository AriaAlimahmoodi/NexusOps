from scripts.phase4r_b_semantic_compare import _compare, load_cases


def test_frozen_semantic_subset_preserves_existing_fixture_labels():
    cases = load_cases()
    assert len(cases) == 13
    assert {case["language"] for _, case in cases if "language" in case} == {"en", "fa", "mixed"}
    assert any(case.get("group") == "F" for _, case in cases)
    assert any(case.get("group") == "G" for _, case in cases)


def test_boundary_null_goal_canonicalizes_to_no_resolved_goal():
    assert _compare({"status": "unsupported", "goals": []},
                    {"shape": "single", "status": "unsupported", "goal": None})
    assert not _compare({"status": "ready", "goals": []},
                        {"shape": "single", "status": "unsupported", "goal": None})
    assert not _compare({"status": "unsupported", "goals": [{"operation": "count"}] * 2},
                        {"shape": "single", "status": "unsupported", "goal": None})


def test_semantic_goal_comparison_does_not_drop_material_contract_fields():
    expected_goal = {"dataset": "catalog", "operation": "count", "scope": "operational",
                     "classification": "real", "filters": [["field", "neq", "x"]]}
    observed = {"status": "ready", "goals": [expected_goal]}
    assert _compare(observed, {"shape": "single", "status": "ready", "goal": expected_goal})
    changed = {**expected_goal, "filters": [["field", "eq", "x"]]}
    assert not _compare({**observed, "goals": [changed]},
                        {"shape": "single", "status": "ready", "goal": expected_goal})
