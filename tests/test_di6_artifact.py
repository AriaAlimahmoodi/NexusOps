import pytest

from tools.persian_ui.data_gateway import review_artifact_digest


def test_artifact_binds_metadata_and_all_rows():
    review = dict(status="ready_for_review", dataset_type="example", classification="real",
                  destination_alias="example_real", source={"sha256": "source"}, mapping={"a": "b"},
                  row_count=2, collection_batch="batch", retrieved_at="2026-01-01T00:00:00Z",
                  records=[{"b": 1}, {"b": 2}])
    expected = review_artifact_digest(review)
    assert review_artifact_digest(review) == expected
    for field, value in [("collection_batch", "different"), ("destination_alias", "other"),
                         ("mapping", {"a": "c"}), ("records", [{"b": 1}, {"b": 3}])]:
        assert review_artifact_digest({**review, field: value}) != expected
    with pytest.raises(ValueError):
        review_artifact_digest({**review, "records": [{"b": 1}]})
