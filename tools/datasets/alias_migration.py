"""Safe atomic Elasticsearch alias replacement helpers."""
from __future__ import annotations


def build_alias_swap_actions(
    old_targets: dict[str, list[str]], new_targets: dict[str, str]
) -> list[dict]:
    """Build atomic alias actions while leaving all existing indices intact."""
    if set(old_targets) != set(new_targets):
        raise ValueError("Old and new alias sets must match.")

    actions: list[dict] = []
    for alias, new_index in new_targets.items():
        if not alias.strip() or not new_index.strip():
            raise ValueError("Alias and target names must be non-empty.")
        targets = old_targets[alias]
        if len(set(targets)) != len(targets):
            raise ValueError(f"Duplicate old targets for alias {alias}.")
        for old_index in targets:
            if not old_index.strip():
                raise ValueError(f"Empty old target for alias {alias}.")
            if old_index != new_index:
                actions.append({"remove": {"index": old_index, "alias": alias}})
        actions.append({
            "add": {"index": new_index, "alias": alias, "is_write_index": False}
        })
    return actions
