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
        "fields": {"record_id": {"type": "keyword", "roles": ["identifier"]},
                   "value": {"type": "long", "roles": ["filter"]}},
        "operations": ["retrieve", "count", "filter"],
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
    numeric = data_gateway.review_versioned_records(
        None, [{"record_id": "one", "value": "7"}], *args[2:])
    assert numeric["records"][0]["value"] == 7
    with pytest.raises(ValueError, match="integer"):
        data_gateway.review_versioned_records(
            None, [{"record_id": "one", "value": "seven"}], *args[2:])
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


def test_jsonplaceholder_rows_map_to_normalized_contract_without_losing_columns():
    contract = {
        "fields": {
            "id": {"type": "long", "required": True},
            "user_id": {"type": "long", "required": True},
            "title": {"type": "text", "required": True},
            "body": {"type": "text", "required": True},
        }
    }
    source_rows = [{"id": 1, "userId": 7, "title": "Post", "body": "Example"}]
    mapping = {"id": "id", "userId": "user_id", "title": "title", "body": "body"}
    prepared = data_gateway.map_versioned_source_records(
        source_rows, ["body", "id", "title", "userId"], mapping, contract
    )
    try:
        assert list(prepared) == [{"id": 1, "user_id": 7, "title": "Post", "body": "Example"}]
    finally:
        prepared.close()


@pytest.mark.parametrize("rows,mapping", [
    ([{"id": 1, "userId": 7, "title": "Post", "body": "Example"}],
     {"id": "id", "title": "title", "body": "body"}),
    ([{"id": True, "userId": 7, "title": "Post", "body": "Example"}],
     {"id": "id", "userId": "user_id", "title": "title", "body": "body"}),
    ([{"id": 1, "userId": "7", "title": "Post", "body": "Example"}],
     {"id": "id", "userId": "user_id", "title": "title", "body": "body"}),
])
def test_jsonplaceholder_mapping_rejects_missing_or_mistyped_data(rows, mapping):
    contract = {"fields": {
        "id": {"type": "long", "required": True},
        "user_id": {"type": "long", "required": True},
        "title": {"type": "text", "required": True},
        "body": {"type": "text", "required": True},
    }}
    with pytest.raises(ValueError):
        data_gateway.map_versioned_source_records(
            rows, ["body", "id", "title", "userId"], mapping, contract
        )


@pytest.mark.parametrize("through_relay", [False, True])
def test_jsonplaceholder_api_source_then_versioned_review(monkeypatch, tmp_path, through_relay):
    from io import BytesIO
    from tools import atomic_data_publisher
    from tools.adapters import api_adapter
    from fastapi.testclient import TestClient
    from tools.persian_ui import app as ui

    contract = {
        "dataset_id": "nexusops_di7_jsonplaceholder_posts",
        "contract_version": "1.0.0",
        "grain": "One synthetic placeholder post per JSONPlaceholder post ID.",
        "identity_fields": ["id"],
        "classification": "synthetic",
        "provenance": {"required_fields": ["collection_batch"], "optional_fields": []},
        "fields": {
            "id": {"type": "long", "roles": ["identifier"]},
            "user_id": {"type": "long", "roles": ["dimension"]},
            "title": {"type": "text", "roles": ["dimension"]},
            "body": {"type": "text", "roles": ["dimension"]},
        },
        "operations": ["retrieve", "count"],
        "storage": {
            "alias": "nexusops_di7_jsonplaceholder_posts",
            "physical_index": "nexusops_di7_jsonplaceholder_posts__v_1_0_0",
        },
        "compatibility": {"policy": "additive_optional_fields"},
        "relationships": [],
    }
    from tools.dynamic_dataset_contract import validate_dataset_contract
    contract = validate_dataset_contract(contract)
    digest = "a" * 64

    class ClientContext:
        class Fake:
            pass
        def __enter__(self): return self.Fake()
        def __exit__(self, *_): return False

    class Response(BytesIO):
        def __enter__(self): return self
        def __exit__(self, *_): self.close()

    monkeypatch.setenv("NEXUSOPS_UI_STATE_FILE", str(tmp_path / "ui.sqlite3"))
    monkeypatch.setenv("NEXUSOPS_INGEST_API_HOSTS", "jsonplaceholder.typicode.com")
    monkeypatch.setattr(atomic_data_publisher, "approved_publication_contract",
                        lambda client, *selection: contract)
    monkeypatch.setattr(api_adapter, "urlopen", lambda *args, **kwargs: Response(
        b'[{"id":1,"userId":7,"title":"Post","body":"Example"}]'
    ))
    redemptions = []
    relay = None
    if through_relay:
        import httpx
        from tools.persian_ui.n8n_intake_relay import IntakeRelay

        def webhook(request):
            import json
            body = json.loads(request.content)
            assert set(body) == {"grant"}
            from contextlib import closing
            with closing(TestClient(app)) as callback:
                response = callback.post("/api/gateway/n8n/redeem", json=body)
                assert response.status_code in {200, 403}
                if response.status_code == 200:
                    assert "draft_id" in response.json() or "review_id" in response.json()
                redemptions.append(response.status_code)
                assert callback.post("/api/gateway/n8n/redeem", json=body).status_code == 404
            return httpx.Response(200, json=response.json() if response.status_code == 200 else {})

        relay = IntakeRelay("http://127.0.0.1/webhook-test/intake", transport=httpx.MockTransport(webhook))

    app = ui.create_app(client_factory=ClientContext, intake_relay=relay)
    token = app.state.intake_owners.provision()
    client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    selected = client.post("/api/gateway/source", json={
        "url": "https://jsonplaceholder.typicode.com/posts?id=1",
        "dataset_id": contract["dataset_id"], "contract_version": "1.0.0",
        "contract_digest": digest,
        "field_mapping": {"id": "id", "userId": "user_id", "title": "title", "body": "body"},
    })
    assert selected.status_code == 200, selected.text
    assert selected.json()["classification"] == "synthetic"
    assert selected.json()["destination_alias"] == contract["storage"]["alias"]
    assert selected.json()["columns"] == ["body", "id", "title", "user_id"]

    reviewed = client.post("/api/gateway/review", json={
        "draft_id": selected.json()["draft_id"], "collection_batch": "jsonplaceholder-test-1",
        "dataset_id": contract["dataset_id"], "contract_version": "1.0.0",
        "contract_digest": digest,
    })
    assert reviewed.status_code == 200, reviewed.text
    assert reviewed.json()["status"] == "ready_for_review"
    assert reviewed.json()["destination_alias"] == contract["storage"]["alias"]
    assert reviewed.json()["mapping"] == {
        "id": "id", "userId": "user_id", "title": "title", "body": "body"
    }
    assert reviewed.json()["row_count"] == 1
    assert reviewed.json()["classification"] == "synthetic"
    if through_relay:
        assert redemptions == [200, 200]


def test_dynamic_contract_routes_are_owner_authenticated_and_return_no_record_data(monkeypatch):
    from fastapi.testclient import TestClient
    from tools.persian_ui import app as ui

    seen = {}
    monkeypatch.setattr("tools.dataset_registry.register_dynamic_dataset_draft",
                        lambda contract, **kwargs: seen.update(contract=contract, **kwargs) or {
                            "dataset_id": contract["dataset_id"], "contract_version": "1.0.0",
                            "contract_digest": "a" * 64, "status": "draft", "idempotent": False,
                        })
    monkeypatch.setattr("tools.dataset_registry.approve_dynamic_dataset_contract",
                        lambda dataset_id, version, **kwargs: seen.update(approved=dataset_id, **kwargs) or {
                            "dataset_id": dataset_id, "contract_version": version,
                            "contract_digest": kwargs["expected_digest"], "status": "approved", "idempotent": False,
                        })

    class ClientContext:
        def __enter__(self): return object()
        def __exit__(self, *_): return False

    contract = {
        "dataset_id": "nexusops_di7_jsonplaceholder_posts", "contract_version": "1.0.0",
        "grain": "one post per id", "identity_fields": ["id"], "classification": "synthetic",
        "provenance": {"required_fields": ["collection_batch"], "optional_fields": []},
        "fields": {"id": {"type": "long", "roles": ["identifier"]}},
        "operations": ["retrieve", "count"],
        "storage": {"alias": "nexusops_di7_jsonplaceholder_posts",
                    "physical_index": "nexusops_di7_jsonplaceholder_posts__v_1_0_0"},
        "compatibility": {"policy": "additive_optional_fields"}, "relationships": [],
    }
    app = ui.create_app(client_factory=ClientContext)
    anonymous = TestClient(app)
    payload = {"contract": contract}
    assert anonymous.post("/api/gateway/contracts/drafts", json=payload).status_code == 401
    token = app.state.intake_owners.provision()
    client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    draft = client.post("/api/gateway/contracts/drafts", json=payload)
    assert draft.status_code == 200, draft.text
    assert draft.json()["status"] == "draft"
    approval = client.post("/api/gateway/contracts/approve", json={
        "dataset_id": contract["dataset_id"], "contract_version": "1.0.0",
        "contract_digest": draft.json()["contract_digest"],
    })
    assert approval.status_code == 200, approval.text
    assert approval.json()["status"] == "approved"
    assert seen["submitted_by"] and seen["approved_by"] == seen["submitted_by"]
