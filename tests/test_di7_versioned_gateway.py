import pytest

from tools.persian_ui import data_gateway


@pytest.mark.parametrize("classification", ["real", "synthetic"])
def test_review_binds_approved_version_and_rows(monkeypatch, classification):
    from tools import atomic_data_publisher

    dataset_id = "nexusops_di7_example"
    contract = {
        "dataset_id": dataset_id, "contract_version": "1.0.0", "grain": "one row",
        "classification": classification, "identity_fields": ["record_id"],
        "provenance": {"required_fields": ["collection_batch"], "optional_fields": []},
        "fields": {"record_id": {"type": "keyword", "roles": ["identifier"]}},
        "operations": ["retrieve", "count"],
        "storage": {"alias": dataset_id, "physical_index": dataset_id + "__v_1_0_0"},
        "compatibility": {"policy": "additive_optional_fields"}, "relationships": [],
    }
    digest = "a" * 64

    def approved(client, name, version, supplied_digest):
        assert (name, version, supplied_digest) == (dataset_id, "1.0.0", digest)
        return contract

    monkeypatch.setattr(atomic_data_publisher, "approved_publication_contract", approved)
    args = (None, [{"record_id": "one"}], (dataset_id, "1.0.0", digest), {}, "batch", "2026-12-16")
    review = data_gateway.review_versioned_records(*args)
    assert review["records"] == [
        {"record_id": "one", "collection_batch": "batch", "data_classification": classification}
    ]
    original = data_gateway.review_artifact_digest(review)
    assert data_gateway.review_artifact_digest({**review, "approved_contract": ("1.0.1", digest)}) != original
    with pytest.raises(ValueError, match="Duplicate"):
        data_gateway.review_versioned_records(None, args[1] * 2, *args[2:])
    with pytest.raises(ValueError, match="Source columns"):
        data_gateway.review_versioned_records(None, [{"record_id": "one", "extra": 1}], *args[2:])
    opposite = "real" if classification == "synthetic" else "synthetic"
    with pytest.raises(ValueError, match="classification"):
        data_gateway.review_versioned_records(
            None, [{"record_id": "one", "data_classification": opposite}], *args[2:]
        )
