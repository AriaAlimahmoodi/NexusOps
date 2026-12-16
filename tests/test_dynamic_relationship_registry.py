from copy import deepcopy
from dataclasses import asdict, replace
import json

import pytest

from tools.dataset_registry import (
    activate_dynamic_dataset_contract,
    activate_dynamic_relationship_contract,
    approve_dynamic_dataset_contract,
    approve_dynamic_relationship_contract,
    get_active_dynamic_relationship_contract,
    get_dynamic_relationship_contract_state,
    register_dynamic_dataset_draft,
    register_dynamic_relationship_draft,
)
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.analytical_access import AnalyticalAccess
from tools.datasets.dynamic_contract_store import (
    DynamicDatasetRegistryConflict,
    dynamic_contract_mapping,
)
from tools.datasets.dynamic_relationship_store import (
    DynamicRelationshipContractStore,
)
from tools.dynamic_relationship_contract import relationship_contract_digest
from tools.relationship_access import RelationshipAccess, RelationshipRequest
from tests.test_dynamic_dataset_registry_store import FakeElasticsearch


@pytest.fixture
def dataset_contract():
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
            "score": {"type": "integer", "roles": ["metric", "filter"], "aggregations": ["sum"]},
        },
        "operations": ["retrieve", "count", "filter", "group_by", "sum"],
        "storage": {
            "alias": "uploaded_skill_courses_real",
            "physical_index": "uploaded_skill_courses_real_v1_0_0",
        },
        "compatibility": {"policy": "additive_optional_fields"},
        "relationships": [],
    }


@pytest.fixture
def relationship_contract():
    return make_relationship_contract()


def make_relationship_contract():
    return {
        "relationship_id": "national_course_skill_records",
        "contract_version": "1.0.0",
        "left": {
            "dataset_id": "national_curriculum_catalog",
            "record_type": "course_membership",
            "fields": ["course_id"],
        },
        "right": {
            "dataset_id": "uploaded_skill_courses",
            "fields": ["course_id"],
        },
        "cardinality": "one_to_many",
        "duplicate_policy": "enforce_cardinality",
        "unmatched_policy": "include_anchor",
        "qualification": "Match rows by the exact national course identifier.",
    }


def activate_dataset(client, contract):
    draft = register_dynamic_dataset_draft(contract, submitted_by="owner:42", client=client)
    approve_dynamic_dataset_contract(
        contract["dataset_id"], contract["contract_version"],
        expected_digest=draft["contract_digest"], approved_by="reviewer:7", client=client,
    )
    alias, physical = contract["storage"]["alias"], contract["storage"]["physical_index"]
    client.aliases[alias] = physical
    client.mappings[physical] = dynamic_contract_mapping(contract)
    activate_dynamic_dataset_contract(
        contract["dataset_id"], contract["contract_version"],
        expected_digest=draft["contract_digest"], activated_by="reviewer:7",
        expected_active_version=None, client=client,
    )


class SearchQueueElasticsearch(FakeElasticsearch):
    def __init__(self):
        super().__init__()
        self.data_responses = []

    def search(self, *, index, **kwargs):
        if index != "nexusops_dynamic_dataset_registry_v1" and self.data_responses:
            self.data_search_calls.append(index)
            return self.data_responses.pop(0)
        return super().search(index=index, **kwargs)


def hits(rows):
    return {
        "timed_out": False,
        "_shards": {"failed": 0},
        "hits": {
            "total": {"value": len(rows), "relation": "eq"},
            "hits": [{"_source": deepcopy(row)} for row in rows],
        },
    }


def test_relationship_draft_is_persisted_but_not_discoverable(dataset_contract, relationship_contract):
    client = FakeElasticsearch()
    activate_dataset(client, dataset_contract)
    draft = register_dynamic_relationship_draft(
        relationship_contract, submitted_by="owner:42", client=client,
    )
    assert draft["status"] == "draft"
    assert draft["contract_digest"] == relationship_contract_digest(relationship_contract)
    assert get_active_dynamic_relationship_contract(
        relationship_contract["relationship_id"], client=client,
    ) is None
    stored = get_dynamic_relationship_contract_state(
        relationship_contract["relationship_id"], "1.0.0", client=client,
    )
    assert stored["status"] == "draft"
    assert stored["contract"] == relationship_contract


def test_relationship_activation_requires_digest_approval_and_cas(dataset_contract, relationship_contract):
    client = FakeElasticsearch()
    activate_dataset(client, dataset_contract)
    draft = register_dynamic_relationship_draft(
        relationship_contract, submitted_by="owner:42", client=client,
    )
    with pytest.raises(DynamicDatasetRegistryConflict, match="exact approved"):
        activate_dynamic_relationship_contract(
            relationship_contract["relationship_id"], "1.0.0",
            expected_digest=draft["contract_digest"], activated_by="reviewer:7",
            expected_active_version=None, client=client,
        )
    with pytest.raises(DynamicDatasetRegistryConflict, match="digest"):
        approve_dynamic_relationship_contract(
            relationship_contract["relationship_id"], "1.0.0",
            expected_digest="0" * 64, approved_by="reviewer:7", client=client,
        )
    approved = approve_dynamic_relationship_contract(
        relationship_contract["relationship_id"], "1.0.0",
        expected_digest=draft["contract_digest"], approved_by="reviewer:7", client=client,
    )
    activated = activate_dynamic_relationship_contract(
        relationship_contract["relationship_id"], "1.0.0",
        expected_digest=approved["contract_digest"], activated_by="reviewer:7",
        expected_active_version=None, client=client,
    )
    assert activated["idempotent"] is False
    assert activate_dynamic_relationship_contract(
        relationship_contract["relationship_id"], "1.0.0",
        expected_digest=approved["contract_digest"], activated_by="reviewer:7",
        expected_active_version=None, client=client,
    )["idempotent"] is True
    active = get_active_dynamic_relationship_contract(
        relationship_contract["relationship_id"], client=client,
    )
    assert active["contract_digest"] == approved["contract_digest"]
    assert active["contract"]["cardinality"] == "one_to_many"


def test_relationship_draft_rejects_untyped_or_non_filterable_keys(dataset_contract, relationship_contract):
    client = FakeElasticsearch()
    activate_dataset(client, dataset_contract)
    invalid = deepcopy(relationship_contract)
    invalid["right"]["fields"] = ["score"]
    with pytest.raises(DynamicDatasetRegistryConflict, match="types do not match"):
        register_dynamic_relationship_draft(invalid, submitted_by="owner:42", client=client)

    invalid["right"]["fields"] = ["missing_key"]
    with pytest.raises(DynamicDatasetRegistryConflict, match="filterable scalar"):
        register_dynamic_relationship_draft(invalid, submitted_by="owner:42", client=client)
    assert not any(source.get("record_type") == "relationship_contract_version"
                   for (index, _), (source, _) in client.documents.items()
                   if index == "nexusops_dynamic_dataset_registry_v1")


def test_registry_store_checks_endpoint_contract_again_when_reading_active(dataset_contract, relationship_contract):
    client = FakeElasticsearch()
    activate_dataset(client, dataset_contract)
    draft = register_dynamic_relationship_draft(
        relationship_contract, submitted_by="owner:42", client=client,
    )
    approve_dynamic_relationship_contract(
        relationship_contract["relationship_id"], "1.0.0",
        expected_digest=draft["contract_digest"], approved_by="reviewer:7", client=client,
    )
    activate_dynamic_relationship_contract(
        relationship_contract["relationship_id"], "1.0.0",
        expected_digest=draft["contract_digest"], activated_by="reviewer:7",
        expected_active_version=None, client=client,
    )
    active = get_active_dynamic_relationship_contract(
        relationship_contract["relationship_id"], client=client,
    )
    assert active is not None
    assert DynamicRelationshipContractStore(client).get_active(
        relationship_contract["relationship_id"]
    )["contract_digest"] == draft["contract_digest"]


def test_active_dynamic_relationship_executes_bounded_join_against_both_typed_endpoints(dataset_contract):
    from tools.agent.v1_controller_mcp import controller_request
    from tools.analytical_access import ReadRequest

    client = SearchQueueElasticsearch()
    activate_dataset(client, dataset_contract)
    relation = make_relationship_contract()
    relation_draft = register_dynamic_relationship_draft(
        relation, submitted_by="owner:42", client=client,
    )
    approve_dynamic_relationship_contract(
        relation["relationship_id"], "1.0.0",
        expected_digest=relation_draft["contract_digest"], approved_by="reviewer:7", client=client,
    )
    activate_dynamic_relationship_contract(
        relation["relationship_id"], "1.0.0",
        expected_digest=relation_draft["contract_digest"], activated_by="reviewer:7",
        expected_active_version=None, client=client,
    )
    client.data_responses = [
        hits([{"program_id": "P1", "course_id": "C1"},
              {"program_id": "P1", "course_id": "C2"}]),
        hits([{"program_id": "P1", "course_id": "C1"},
              {"program_id": "P1", "course_id": "C2"}]),
        hits([{"record_id": "r1", "course_id": "C1", "skill": "python"},
              {"record_id": "r2", "course_id": "C1", "skill": "linux"}]),
    ]

    request = controller_request(json.dumps({
        "operation": "relationship", "id": relation["relationship_id"],
        "version": "1.0.0", "periods": [],
        "read": asdict(ReadRequest("national_curriculum_catalog", "count", limit=10)),
    }))
    access = RelationshipAccess(AnalyticalAccess(ElasticsearchAdapter(client)))
    for rejected in (replace(request, expected_version="2.0.0"),
                     replace(request, anchor_dataset="uploaded_skill_courses"),
                     replace(request, name="unknown_dynamic_relationship")):
        rejected_result = access.execute(rejected)
        assert rejected_result.status == "invalid"
        assert rejected_result.requests == 0
        assert client.data_search_calls == []

    result = access.execute(replace(request, related_fields=("skill",)))
    assert result.status == "success"
    assert result.requests == 3
    assert result.diagnostics["matched"] == 1
    assert result.diagnostics["unmatched"] == 1
    assert result.data["rows"][0]["matches"] == [
        {"record_id": "r1", "course_id": "C1", "skill": "python"},
        {"record_id": "r2", "course_id": "C1", "skill": "linux"},
    ]
    assert result.data["rows"][1]["status"] == "unmatched"
    assert client.data_search_calls == [
        "curriculum_catalog_national_real",
        "curriculum_catalog_national_real",
        "uploaded_skill_courses_real",
    ]
