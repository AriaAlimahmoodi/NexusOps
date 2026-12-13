"""DI.3 deterministic structure discovery, independent of live storage/models."""
import unittest
from tools.source_discovery import discover_record_schema


class SchemaDiscoveryTests(unittest.TestCase):
    def test_nested_variants_and_path_collision(self):
        rows = iter([
            {"a.b": "007", "a": {"b": 1}, "items": [{"amount": 1}, {"amount": None}]},
            {"a": {"b": 2.5}, "items": [{"amount": "unknown"}]},
            {"a": None, "items": []},
        ])
        result = discover_record_schema(rows)
        self.assertTrue(result["complete"])
        self.assertEqual(result["row_count"], 3)
        self.assertFalse(result["ingestion_authorized"])
        self.assertIsNone(result.get("selected_dataset"))
        fields = {tuple((next(iter(part)), next(iter(part.values()))) for part in f["path"]): f
                  for f in result["fields"]}
        literal = fields[(("field", "a.b"),)]
        nested = fields[(("field", "a"), ("field", "b"))]
        array = fields[(("field", "items"), ("items", True), ("field", "amount"))]
        self.assertEqual(literal["proposed_physical_type"], "string")
        self.assertEqual(literal["rows_missing"], 2)
        self.assertEqual(nested["proposed_physical_type"], "number")
        self.assertEqual(nested["rows_missing"], 1)
        self.assertEqual(array["observed_types"], {"integer": 1, "null": 1, "string": 1})
        self.assertEqual(array["occurrences"], 3)
        self.assertEqual(array["rows_present"], 2)
        self.assertEqual(array["proposed_physical_type"], "mixed")
        self.assertTrue(array["requires_type_review"])

    def test_no_raw_values_and_late_fields(self):
        rows = [{"sensor": "secret-raw-value", "reading": 12}, {"reading": 13, "late": True}]
        result = discover_record_schema(rows)
        self.assertNotIn("secret-raw-value", str(result))
        fields = {f["path"][0]["field"]: f for f in result["fields"]}
        self.assertEqual(fields["late"]["rows_missing"], 1)
        self.assertEqual(fields["late"]["proposed_physical_type"], "boolean")

    def test_limits_fail_closed_as_proposal(self):
        result = discover_record_schema([{"a": {"b": {"c": 1}}, "d": 2, "e": 3}],
                                        max_fields=2, max_depth=2)
        self.assertFalse(result["complete"])
        self.assertEqual(result["status"], "partial")
        self.assertLessEqual(result["field_count"], 2)
        self.assertFalse(result["ingestion_authorized"])
        bounded = discover_record_schema([{"x": list(range(20))}], max_nodes_per_row=3)
        self.assertIn("node_limit", bounded["limitations"])

    def test_empty_and_null(self):
        self.assertEqual(discover_record_schema([])["status"], "empty")
        result = discover_record_schema([{"x": None}, {}])
        self.assertEqual(result["fields"][0]["proposed_physical_type"], "unknown")
        self.assertEqual(result["fields"][0]["null_occurrences"], 1)
        self.assertEqual(result["fields"][0]["rows_missing"], 1)

    def test_stream_multiple_domains(self):
        def rows():
            for i in range(20000):
                yield {"device": "temperature", "reading": i, "active": True}
        result = discover_record_schema(rows())
        self.assertEqual(result["row_count"], 20000)
        self.assertEqual(result["field_count"], 3)
        for examples in (
            [{"invoice_number": "001", "total": 1.25}],
            [{"course": "math", "credits": 3}],
            [{"station_id": 1, "coordinates": [1.2, 3.4]}],
        ):
            self.assertTrue(discover_record_schema(examples)["complete"])

    def test_registry_candidates_never_select_or_register(self):
        from tools.source_compatibility import propose_schema_contracts
        profiles = [
            {"dataset_id": "known", "fields": {"id": {"type": "keyword"},
              "amount": {"type": "double"}}, "validation": {"required_fields": ["id", "amount"]}},
            {"dataset_id": "other", "fields": {"id": {"type": "keyword"}}},
        ]
        result = propose_schema_contracts(
            discover_record_schema([{"id": "001", "amount": "12"}, {"id": "002"}]),
            profiles=profiles,
        )
        self.assertEqual(result["status"], "review_existing_or_new")
        self.assertEqual(result["candidates"][0]["dataset_id"], "known")
        self.assertEqual(result["candidates"][0]["required_fields_with_missing_or_null"], ["amount"])
        self.assertEqual(result["candidates"][0]["type_review_required"][0]["field"], "amount")
        self.assertIsNone(result["selected_dataset"])
        self.assertFalse(result["registration_authorized"])
        self.assertFalse(result["publication_authorized"])
        unknown = propose_schema_contracts(discover_record_schema([{"unseen": 1}]), profiles=profiles)
        self.assertEqual(unknown["status"], "new_contract_proposal")
        self.assertFalse(unknown["publication_authorized"])
        partial = propose_schema_contracts(discover_record_schema([{"id": 1, "extra": 2}], max_fields=1),
                                           profiles=profiles)
        self.assertEqual(partial["status"], "incomplete_schema")

    def test_adapter_discovery_keeps_source_receipt(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from tools.adapters.base import SourceSpec
        from tools.source_discovery import discover_source_schema
        import hashlib

        payload = b'{"reading":1,"station":"001"}\n{"reading":null,"station":"002"}\n'
        with TemporaryDirectory() as root:
            path = Path(root) / "source.jsonl"
            path.write_bytes(payload)
            result = discover_source_schema("json", SourceSpec(str(path)))
        self.assertEqual(result["row_count"], 2)
        self.assertEqual(result["source_receipt"]["sha256"], hashlib.sha256(payload).hexdigest())
        self.assertEqual(result["source_receipt"]["status"], "completed")
        self.assertTrue(result["complete"])

    def test_invalid_limits_and_record(self):
        with self.assertRaises(ValueError):
            discover_record_schema([{"x": 1}], max_fields=True)
        with self.assertRaises(ValueError):
            discover_record_schema([["not", "a", "mapping"]])


if __name__ == "__main__":
    unittest.main()
