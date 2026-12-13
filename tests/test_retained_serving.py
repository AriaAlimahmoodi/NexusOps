import pytest

from tools.retained_sources import SHARIF_SOFTWARE, retained_query


def test_serving_scope_preserves_existing_query():
    for original in (
        {"term": {"program_id": "University-of-Tehran-CmPE-BS-user-image-undated-excerpt"}},
        {"term": {"program_id": "iran_national_computer_engineering_bsc"}},
        {"term": {"skill": "fpga"}},
        None,
    ):
        query = retained_query(original)["bool"]
        assert query["filter"] == [original or {"match_all": {}}]
        excluded = query["must_not"][0]["terms"]["program_id"]
        assert SHARIF_SOFTWARE in excluded
        assert "SYN-IR-FUM-BSC-CE" in excluded
        assert not any(key.startswith(("University-of-Tehran", "iran_national_")) for key in excluded)


def test_scoring_scope_keeps_text_query_scored_and_exclusions_in_filters():
    original = {"multi_match": {"query": "FPGA", "fields": ["syllabus_text_fa"]}}
    query = retained_query(original, scoring=True)["bool"]
    assert query["must"] == [original]
    assert query["must_not"][0]["terms"]["program_id"]
    assert "filter" not in query


def test_scoring_flag_is_explicitly_boolean():
    for invalid in (1, "true", None):
        with pytest.raises(ValueError):
            retained_query({"match": {"text": "FPGA"}}, scoring=invalid)
