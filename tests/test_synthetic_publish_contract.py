from copy import deepcopy

from scripts.publish_synthetic_education import _validate_mapping
from tools.dataset_registry import canonical_mapping


class MappingClient:
    def __init__(self, response):
        self.response = response
        self.indices = self

    def get_mapping(self, *, index):
        return {index: deepcopy(self.response)}


def test_mapping_audit_accepts_elasticsearch_default_object_mapping():
    expected = canonical_mapping("university_courses")
    expected["properties"]["source_reference"].pop("type")

    result = _validate_mapping(
        MappingClient({"mappings": expected}),
        "synthetic-courses-v1",
        "university_courses",
    )

    assert result["compatible_with_current_registry"] is True
    assert result["missing_registered_fields"] == []
    assert result["type_mismatches"] == []
