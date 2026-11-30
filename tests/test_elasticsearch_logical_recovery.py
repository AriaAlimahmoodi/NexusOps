import hashlib
import unittest

from scripts.elasticsearch_logical_recovery import (
    RecoveryError,
    _alias_summary,
    _aliases_and_scope,
    _block_settings_body,
    _canonical_document,
    _cleanup_exact_resources,
    _comparable_settings,
    _document_digest,
    _provenance_coverage,
    _publication_version,
    _setting_body_for_create,
)


class ElasticsearchLogicalRecoveryTests(unittest.TestCase):
    def test_scope_uses_current_alias_targets_and_registered_standalone_indices(self):
        indices = {
            "jobs_synthetic__v_live": {"aliases": {"jobs_synthetic": {}}},
            "jobs_synthetic__v_old": {"aliases": {}},
            "graduates__v_live": {
                "aliases": {
                    "university_graduates_synthetic": {
                        "filter": {"term": {"data_classification": "synthetic"}}
                    }
                }
            },
            "university_graduates": {"aliases": {}},
            "nexusops_real_dynamic_datasets_v1": {"aliases": {}},
            "unrelated": {"aliases": {}},
            "derived__v_live": {
                "aliases": {"nexusops_real_fpga_evidence": {"is_write_index": True}}
            },
        }
        profiles = [
            {
                "dataset_id": "job_postings",
                "index": "jobs_synthetic",
                "real_index": "jobs_real",
            },
            {
                "dataset_id": "university_graduates",
                "index": "university_graduates_synthetic",
                "real_index": "university_graduates_real",
            },
        ]

        scope = _aliases_and_scope(profiles, indices)

        self.assertEqual(
            set(scope["indices"]),
            {
                "jobs_synthetic__v_live",
                "graduates__v_live",
                "university_graduates",
                "nexusops_real_dynamic_datasets_v1",
                "derived__v_live",
            },
        )
        self.assertEqual(
            scope["historical_indices"], ["jobs_synthetic__v_old"]
        )
        self.assertIn("unrelated", scope["other_indices"])
        self.assertEqual(scope["aliases"]["nexusops_real_fpga_evidence"][0]["options"],
                         {"is_write_index": True})

    def test_document_digest_is_order_independent_and_covers_id_and_routing(self):
        first = ("a", "route-a", {"value": 1})
        second = ("b", None, {"value": 2})

        self.assertEqual(
            _document_digest([first, second]),
            _document_digest([second, first]),
        )
        self.assertNotEqual(
            _document_digest([first]),
            _document_digest([("a", "route-b", {"value": 1})]),
        )
        self.assertEqual(
            hashlib.sha256(_canonical_document("a", None, {"value": 1})).hexdigest(),
            _document_digest([("a", None, {"value": 1})]),
        )

    def test_publication_version_is_taken_only_from_versioned_index_names(self):
        self.assertEqual(
            _publication_version("job_postings_synthetic__v_25eb52b283af40a0"),
            "25eb52b283af40a0",
        )
        self.assertIsNone(_publication_version("labor_market"))

    def test_restore_settings_keep_explicit_schema_settings_but_drop_index_identity(self):
        source = {
            "index.number_of_shards": "1",
            "index.analysis.analyzer.custom.type": "standard",
            "index.routing.allocation.include._tier_preference": "data_content",
            "index.blocks.write": "true",
            "index.uuid": "source-uuid",
            "index.creation_date": "123",
            "index.provided_name": "source-name",
            "index.version.created": "9111000",
        }

        self.assertEqual(
            _setting_body_for_create(source),
            {
                "index": {
                    "number_of_shards": "1",
                    "analysis": {"analyzer": {"custom": {"type": "standard"}}},
                    "routing": {
                        "allocation": {"include": {"_tier_preference": "data_content"}}
                    },
                }
            },
        )
        self.assertEqual(
            _block_settings_body(source),
            {"index": {"blocks": {"write": "true"}}},
        )
        self.assertEqual(
            _comparable_settings(source),
            {
                "analysis.analyzer.custom.type": "standard",
                "blocks.write": "true",
                "number_of_shards": "1",
                "routing.allocation.include._tier_preference": "data_content",
            },
        )

    def test_alias_evidence_hashes_filters_without_copying_filter_content(self):
        private_filter = {"term": {"internal_marker": "do-not-copy"}}
        summary = _alias_summary(
            {
                "filtered": [
                    {
                        "index": "index-a",
                        "options": {
                            "filter": private_filter,
                            "search_routing": "route-a",
                            "is_write_index": True,
                        },
                    }
                ]
            }
        )

        target = summary["filtered"][0]
        self.assertEqual(
            target["filter_sha256"],
            hashlib.sha256(
                b'{"term":{"internal_marker":"do-not-copy"}}'
            ).hexdigest(),
        )
        self.assertEqual(target["search_routing"], "route-a")
        self.assertTrue(target["is_write_index"])
        self.assertNotIn("do-not-copy", str(summary))

    def test_provenance_coverage_counts_presence_not_values(self):
        coverage = _provenance_coverage(
            [
                {
                    "data_classification": "synthetic",
                    "source": "not-retained",
                    "data": {"source": {"id": "not-retained"}},
                },
                {"classification": "real", "source": None},
            ]
        )

        self.assertEqual(coverage["document_count"], 2)
        self.assertEqual(
            coverage["classification_counts"], {"real": 1, "synthetic": 1}
        )
        self.assertEqual(coverage["field_presence_counts"]["source"], 1)
        self.assertEqual(coverage["field_presence_counts"]["data.source"], 1)
        self.assertNotIn("not-retained", str(coverage))

    def test_cleanup_refuses_aliases_that_drift_outside_the_restore_set(self):
        class FakeIndices:
            def __init__(self):
                self.delete_alias_called = False
                self.delete_called = False

            def exists_alias(self, name):
                return True

            def get_alias(self, index, name):
                alias_name = name[0] if isinstance(name, list) else name
                return {
                    "unrelated-index": {
                        "aliases": {alias_name: {}}
                    }
                }

            def delete_alias(self, index, name):
                self.delete_alias_called = True

            def delete(self, index):
                self.delete_called = True

        class FakeClient:
            def __init__(self):
                self.indices = FakeIndices()

        client = FakeClient()

        with self.assertRaises(RecoveryError):
            _cleanup_exact_resources(
                client,
                ["nexusops_restore__idx__source"],
                ["nexusops_restore__alias__source"],
                expected_uuids=None,
                expected_alias_targets={
                    "nexusops_restore__alias__source": [
                        "nexusops_restore__idx__source"
                    ]
                },
            )

        self.assertFalse(client.indices.delete_alias_called)
        self.assertFalse(client.indices.delete_called)


if __name__ == "__main__":
    unittest.main()
