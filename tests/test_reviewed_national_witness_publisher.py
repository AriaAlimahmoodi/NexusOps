import pytest

from tools.reviewed_national_witness_publisher import ALIAS, _alias_state


class AliasClient:
    class Indices:
        def __init__(self, value):
            self.value = value

        def get_alias(self, *, name):
            return self.value

    def __init__(self, value):
        self.indices = self.Indices(value)


def test_alias_read_only_option_is_preserved_as_an_explicit_option():
    client = AliasClient({"course_skill_evidence_real__v_test": {
        "aliases": {ALIAS: {"is_write_index": False}},
    }})
    assert _alias_state(client, ALIAS) == (
        "course_skill_evidence_real__v_test", {"is_write_index": False},
    )


@pytest.mark.parametrize("options", [{"is_write_index": True}, {"filter": {"term": {"x": "y"}}}])
def test_unexpected_alias_options_are_rejected(options):
    client = AliasClient({"course_skill_evidence_real__v_test": {"aliases": {ALIAS: options}}})
    with pytest.raises(RuntimeError, match="Unexpected alias options"):
        _alias_state(client, ALIAS)
