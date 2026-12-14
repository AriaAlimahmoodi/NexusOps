from copy import deepcopy

import pytest

from tools.dataset_registry import (
    activate_dynamic_dataset_contract,
    approve_dynamic_dataset_contract,
    get_active_dynamic_dataset_contract,
    get_dynamic_dataset_contract_state,
    get_operational_contract,
    list_registered_datasets,
    resolve_scope,
    register_dynamic_dataset_draft,
)
from tools.datasets.dynamic_contract_store import (
    DynamicDatasetRegistryError,
    DynamicDatasetRegistryConflict,
    DynamicDatasetContractStore,
    REGISTRY_MAPPING,
    dynamic_contract_mapping,
)
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.analytical_access import AnalyticalAccess, ReadRequest
from tools.analytics_engine.models import FilterCondition, FilterOperator


class FakeElasticsearchError(RuntimeError):
    def __init__(self, status, error):
        super().__init__(error)
        self.meta = type("Meta", (), {"status": status})()
        self.error = error


class FakeIndices:
    def __init__(self, client):
        self.client = client

    def create(self, *, index, mappings):
        self.client.calls.append(("create_index", index))
        if index in self.client.mappings:
            raise FakeElasticsearchError(400, "resource_already_exists_exception")
        self.client.mappings[index] = deepcopy(mappings)
        return {"acknowledged": True}

    def get_mapping(self, *, index):
        self.client.calls.append(("get_mapping", index))
        physical = self.client.aliases.get(index, index)
        if physical not in self.client.mappings:
            raise FakeElasticsearchError(404, "index_not_found_exception")
        return {physical: {"mappings": deepcopy(self.client.mappings[physical])}}

    def get_alias(self, *, name):
        self.client.calls.append(("get_alias", name))
        physical = self.client.aliases.get(name)
        if physical is None:
            raise FakeElasticsearchError(404, "alias_missing_exception")
        return {physical: {"aliases": {name: {}}}}


class FakeElasticsearch:
    def __init__(self):
        self.calls = []
        self.mappings = {}
        self.aliases = {}
        self.documents = {}
        self.data_search_calls = []
        self.indices = FakeIndices(self)

    def get(self, *, index, id, seq_no_primary_term=False):
        self.calls.append(("get", index, id))
        assert seq_no_primary_term is True
        key = (index, id)
        if key not in self.documents:
            raise FakeElasticsearchError(404, "not_found")
        source, seq_no = self.documents[key]
        return {"_source": deepcopy(source), "_seq_no": seq_no, "_primary_term": 1}

    def index(self, *, index, id, document, op_type=None, if_seq_no=None, if_primary_term=None):
        self.calls.append(("index", index, id, op_type, if_seq_no, if_primary_term))
        key = (index, id)
        current = self.documents.get(key)
        if op_type == "create" and current is not None:
            raise FakeElasticsearchError(409, "version_conflict_engine_exception")
        if if_seq_no is not None:
            if current is None or current[1] != if_seq_no or if_primary_term != 1:
                raise FakeElasticsearchError(409, "version_conflict_engine_exception")
            seq_no = current[1] + 1
        else:
            seq_no = 0 if current is None else current[1] + 1
        self.documents[key] = (deepcopy(document), seq_no)
        return {"result": "created" if current is None else "updated"}

    def search(self, *, index, query=None, size=10, track_total_hits=False, sort=None, _source=None,
               timeout=None, allow_partial_search_results=None, **kwargs):
        if index == "nexusops_dynamic_dataset_registry_v1":
            matches = [source for (target, _), (source, _) in self.documents.items()
                       if target == index and source.get("record_type") == "active_pointer"]
            return {
                "hits": {
                    "total": {"value": len(matches), "relation": "eq"},
                    "hits": [
                        {"_source": {"dataset_id": item["dataset_id"]}}
                        for item in matches[:size]
                    ],
                }
            }
        self.data_search_calls.append(index)
        return {"timed_out": False, "_shards": {"failed": 0},
                "hits": {"total": {"value": 0, "relation": "eq"}, "hits": []}}

    def options(self, **kwargs):
        return self


@pytest.fixture
def contract():
    return {
        "dataset_id": "uploaded_skill_courses",
        "contract_version": "1.0.0",
        "grain": "one skill observation for one course in one source batch",
        "identity_fields": ["record_id"],
        "classification": "real",
        "provenance": {"required_fields": ["source", "collection_batch"], "optional_fields": []},
        "fields": {
            "record_id": {"type": "keyword", "roles": ["identifier", "filter"]},
            "course_id": {"type": "keyword", "roles": ["dimension", "filter", "group_by"]},
            "skill": {"type": "keyword", "roles": ["dimension", "filter", "group_by"]},
        },
        "operations": ["retrieve", "count", "filter", "group_by"],
        "storage": {
            "alias": "uploaded_skill_courses_real",
            "physical_index": "uploaded_skill_courses_real_v1_0_0",
        },
        "compatibility": {"policy": "additive_optional_fields"},
        "relationships": [],
    }


def prepare_target(client, contract):
    alias = contract["storage"]["alias"]
    physical = contract["storage"]["physical_index"]
    client.aliases[alias] = physical
    client.mappings[physical] = dynamic_contract_mapping(contract)


def activate_contract(client, contract):
    draft = register_dynamic_dataset_draft(contract, submitted_by="owner:42", client=client)
    approve_dynamic_dataset_contract(
        contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
        approved_by="reviewer:7", client=client,
    )
    prepare_target(client, contract)
    activate_dynamic_dataset_contract(
        contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
        activated_by="reviewer:7", expected_active_version=None, client=client,
    )


def test_draft_persists_unapproved_and_is_not_active(contract):
    client = FakeElasticsearch()
    result = register_dynamic_dataset_draft(contract, submitted_by="owner:42", client=client)

    assert result["status"] == "draft"
    assert result["contract_digest"]
    assert get_active_dynamic_dataset_contract(contract["dataset_id"], client=client) is None
    stored = get_dynamic_dataset_contract_state(
        contract["dataset_id"], "1.0.0", client=client
    )
    assert stored["status"] == "draft"
    assert stored["contract"] == contract


def test_draft_replay_is_idempotent_but_version_content_is_immutable(contract):
    client = FakeElasticsearch()
    first = register_dynamic_dataset_draft(contract, submitted_by="owner:42", client=client)
    replay = register_dynamic_dataset_draft(contract, submitted_by="owner:99", client=client)
    assert replay["idempotent"] is True
    assert replay["submitted_by"] == "owner:42"

    changed = deepcopy(contract)
    changed["fields"]["skill"]["type"] = "text"
    with pytest.raises(DynamicDatasetRegistryConflict, match="different content"):
        register_dynamic_dataset_draft(changed, submitted_by="owner:42", client=client)
    assert first["contract_digest"] == replay["contract_digest"]


def test_invalid_draft_is_rejected_before_backend_contact(contract):
    client = FakeElasticsearch()
    invalid = deepcopy(contract)
    invalid["fields"]["skill"]["type"] = "unknown_es_type"
    with pytest.raises(ValueError):
        register_dynamic_dataset_draft(invalid, submitted_by="owner:42", client=client)
    assert client.calls == []


def test_registry_reads_never_create_or_modify_the_metadata_index():
    client = FakeElasticsearch()
    store = DynamicDatasetContractStore(client)
    assert store.get_active("not_registered") is None
    assert store.get_contract_state("not_registered", "1.0.0") is None
    assert all(call[0] != "create_index" for call in client.calls)


def test_approval_is_digest_bound_and_activation_requires_approval(contract):
    client = FakeElasticsearch()
    draft = register_dynamic_dataset_draft(contract, submitted_by="owner:42", client=client)
    with pytest.raises(DynamicDatasetRegistryConflict, match="exact approved"):
        activate_dynamic_dataset_contract(
            contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
            activated_by="owner:42", expected_active_version=None, client=client,
        )
    with pytest.raises(DynamicDatasetRegistryConflict, match="digest"):
        approve_dynamic_dataset_contract(
            contract["dataset_id"], "1.0.0", expected_digest="0" * 64,
            approved_by="reviewer:7", client=client,
        )
    approved = approve_dynamic_dataset_contract(
        contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
        approved_by="reviewer:7", client=client,
    )
    assert approved["status"] == "approved"
    assert approved["approved_by"] == "reviewer:7"
    assert approve_dynamic_dataset_contract(
        contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
        approved_by="reviewer:7", client=client,
    )["idempotent"] is True


def test_active_pointer_uses_compare_and_set_and_resolves_approved_digest(contract):
    client = FakeElasticsearch()
    prepare_target(client, contract)
    draft = register_dynamic_dataset_draft(contract, submitted_by="owner:42", client=client)
    approve_dynamic_dataset_contract(
        contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
        approved_by="reviewer:7", client=client,
    )
    pointer = activate_dynamic_dataset_contract(
        contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
        activated_by="reviewer:7", expected_active_version=None, client=client,
    )
    assert pointer["previous_active_version"] is None
    active = get_active_dynamic_dataset_contract(contract["dataset_id"], client=client)
    assert active["contract_version"] == "1.0.0"
    assert active["contract_digest"] == draft["contract_digest"]
    assert active["contract"] == contract
    assert activate_dynamic_dataset_contract(
        contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
        activated_by="reviewer:7", expected_active_version=None, client=client,
    )["idempotent"] is True


def test_stale_active_version_and_registry_mapping_drift_fail_closed(contract):
    client = FakeElasticsearch()
    prepare_target(client, contract)
    draft = register_dynamic_dataset_draft(contract, submitted_by="owner:42", client=client)
    approve_dynamic_dataset_contract(
        contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
        approved_by="reviewer:7", client=client,
    )
    with pytest.raises(DynamicDatasetRegistryConflict, match="Active version changed"):
        activate_dynamic_dataset_contract(
            contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
            activated_by="reviewer:7", expected_active_version="0.9.0", client=client,
        )

    client.mappings["nexusops_dynamic_dataset_registry_v1"] = {
        **deepcopy(REGISTRY_MAPPING), "dynamic": True,
    }
    with pytest.raises(RuntimeError, match="strict mapping"):
        DynamicDatasetContractStore(client).get_contract_state(contract["dataset_id"], "1.0.0")


def test_active_contract_content_tampering_is_detected(contract):
    client = FakeElasticsearch()
    prepare_target(client, contract)
    draft = register_dynamic_dataset_draft(contract, submitted_by="owner:42", client=client)
    approve_dynamic_dataset_contract(
        contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
        approved_by="reviewer:7", client=client,
    )
    activate_dynamic_dataset_contract(
        contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
        activated_by="reviewer:7", expected_active_version=None, client=client,
    )
    key = ("nexusops_dynamic_dataset_registry_v1", "contract__uploaded_skill_courses__1.0.0")
    tampered, seq_no = client.documents[key]
    tampered["contract"]["grain"] = "silently changed"
    client.documents[key] = (tampered, seq_no + 1)
    with pytest.raises(DynamicDatasetRegistryError, match="digest"):
        get_active_dynamic_dataset_contract(contract["dataset_id"], client=client)


def test_only_active_contract_is_exposed_through_operational_registry(contract):
    client = FakeElasticsearch()
    register_dynamic_dataset_draft(contract, submitted_by="owner:42", client=client)
    with pytest.raises(ValueError, match="not active"):
        get_operational_contract(contract["dataset_id"], client=client)

    draft = get_dynamic_dataset_contract_state(contract["dataset_id"], "1.0.0", client=client)
    approve_dynamic_dataset_contract(
        contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
        approved_by="reviewer:7", client=client,
    )
    prepare_target(client, contract)
    activate_dynamic_dataset_contract(
        contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
        activated_by="reviewer:7", expected_active_version=None, client=client,
    )

    active_contract = get_operational_contract(contract["dataset_id"], client=client)
    assert active_contract["dynamic_contract"] is True
    assert active_contract["alias"] == contract["storage"]["alias"]
    assert active_contract["fields"]["source"]["type"] == "keyword"
    assert active_contract["contract_digest"] == draft["contract_digest"]
    assert resolve_scope(dataset_id=contract["dataset_id"], client=client) == (
        contract["storage"]["alias"],
    )


def test_active_contract_is_listed_but_draft_is_not(contract):
    client = FakeElasticsearch()
    draft = register_dynamic_dataset_draft(contract, submitted_by="owner:42", client=client)
    assert all(item["dataset_id"] != contract["dataset_id"]
               for item in list_registered_datasets(include_dynamic=True, client=client))
    approve_dynamic_dataset_contract(
        contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
        approved_by="reviewer:7", client=client,
    )
    prepare_target(client, contract)
    activate_dynamic_dataset_contract(
        contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
        activated_by="reviewer:7", expected_active_version=None, client=client,
    )
    active_item = next(item for item in list_registered_datasets(
        include_dynamic=True, client=client
    ) if item["dataset_id"] == contract["dataset_id"])
    assert active_item["dynamic_contract"] is True
    assert active_item["index"] == contract["storage"]["alias"]
    assert "collection_batch" in active_item["fields"]


def test_activation_requires_existing_alias_and_exact_contract_mapping(contract):
    client = FakeElasticsearch()
    draft = register_dynamic_dataset_draft(contract, submitted_by="owner:42", client=client)
    approve_dynamic_dataset_contract(
        contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
        approved_by="reviewer:7", client=client,
    )
    with pytest.raises(DynamicDatasetRegistryConflict, match="alias does not exist"):
        activate_dynamic_dataset_contract(
            contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
            activated_by="reviewer:7", expected_active_version=None, client=client,
        )
    prepare_target(client, contract)
    client.mappings[contract["storage"]["physical_index"]]["properties"]["skill"] = {
        "type": "text",
    }
    with pytest.raises(DynamicDatasetRegistryConflict, match="does not match"):
        activate_dynamic_dataset_contract(
            contract["dataset_id"], "1.0.0", expected_digest=draft["contract_digest"],
            activated_by="reviewer:7", expected_active_version=None, client=client,
        )


def test_analytical_access_executes_only_against_active_typed_contract(contract):
    client = FakeElasticsearch()
    activate_contract(client, contract)
    result = AnalyticalAccess(ElasticsearchAdapter(client)).execute(
        ReadRequest(contract["dataset_id"], "count")
    )
    assert result.status == "success"
    assert result.source == contract["storage"]["alias"]
    assert result.data["total_documents"] == 0
    assert client.data_search_calls == [contract["storage"]["alias"]]


def test_unknown_dynamic_field_is_rejected_before_dataset_search(contract):
    client = FakeElasticsearch()
    activate_contract(client, contract)
    result = AnalyticalAccess(ElasticsearchAdapter(client)).execute(
        ReadRequest(
            contract["dataset_id"], "count",
            filters=(FilterCondition("not_registered", FilterOperator.EQ, "x"),),
        )
    )
    assert result.status == "invalid"
    assert result.requests == 0
    assert client.data_search_calls == []


def test_dynamic_analytical_read_rechecks_alias_before_search(contract):
    client = FakeElasticsearch()
    activate_contract(client, contract)
    client.aliases[contract["storage"]["alias"]] = "unexpected_physical_target"
    result = AnalyticalAccess(ElasticsearchAdapter(client)).execute(
        ReadRequest(contract["dataset_id"], "count")
    )
    assert result.status == "forbidden"
    assert result.error["code"] == "alias_binding"
    assert client.data_search_calls == []
