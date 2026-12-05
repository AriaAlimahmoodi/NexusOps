from tools.datasets.alias_migration import build_alias_swap_actions


def test_alias_swap_removes_old_bindings_and_adds_new_targets_without_deleting_indices():
    actions = build_alias_swap_actions(
        old_targets={
            "curriculum_catalog_national_real": ["old-courses-v1"],
            "curriculum_program_rules_national_real": ["old-rules-v1"],
        },
        new_targets={
            "curriculum_catalog_national_real": "new-courses-v2",
            "curriculum_program_rules_national_real": "new-rules-v2",
        },
    )

    assert actions == [
        {"remove": {"index": "old-courses-v1", "alias": "curriculum_catalog_national_real"}},
        {"add": {"index": "new-courses-v2", "alias": "curriculum_catalog_national_real", "is_write_index": False}},
        {"remove": {"index": "old-rules-v1", "alias": "curriculum_program_rules_national_real"}},
        {"add": {"index": "new-rules-v2", "alias": "curriculum_program_rules_national_real", "is_write_index": False}},
    ]
    assert all("delete" not in action for action in actions)


def test_alias_swap_supports_first_publication():
    actions = build_alias_swap_actions(
        old_targets={"catalog": []},
        new_targets={"catalog": "catalog-v1"},
    )

    assert actions == [
        {"add": {"index": "catalog-v1", "alias": "catalog", "is_write_index": False}}
    ]


def test_alias_swap_rejects_mismatched_alias_sets():
    try:
        build_alias_swap_actions({"catalog": []}, {"rules": "rules-v1"})
    except ValueError as exc:
        assert "sets must match" in str(exc)
    else:
        raise AssertionError("Mismatched aliases must be rejected.")
