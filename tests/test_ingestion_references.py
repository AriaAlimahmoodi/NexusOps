from tools.ingestion_references import audit_national_course_references


class FixtureCatalog:
    def __init__(self, count=0):
        self.count = count
        self.calls = []

    def search(self, **kwargs):
        self.calls.append(kwargs)
        assert kwargs["index"] == "curriculum_catalog_national_real"
        assert kwargs["size"] == 0 and kwargs["allow_partial_search_results"] is False
        filters = kwargs["aggregations"]["course_refs"]["filters"]["filters"]
        assert len(filters) <= 200
        return {"aggregations": {"course_refs": {"buckets": {
            key: {"doc_count": self.count} for key in filters
        }}}}


def test_reference_audit_bounded_and_exact_count():
    client = FixtureCatalog()
    records = ({"program_id": "p", "course_id": str(i)} for i in range(451))
    report = audit_national_course_references(client, records, max_issue_samples=3)
    assert report["checked_records"] == report["error_count"] == 451
    assert len(report["errors"]) == 3 and report["errors_truncated"]
    assert len(client.calls) == 3


def test_reference_audit_duplicate_pairs_and_large_catalog_membership():
    client = FixtureCatalog(15000)
    report = audit_national_course_references(client, [
        {"program_id": "p1", "course_id": "c1"},
        {"program_id": "p1", "course_id": "c1"},
        {"program_id": "p2", "course_id": "c1"},
    ])
    assert report["error_count"] == 0 and report["checked_records"] == 3
    assert len(client.calls[0]["aggregations"]["course_refs"]["filters"]["filters"]) == 2


def test_reference_audit_incomplete_responses_fail_closed():
    for body in [
        {"timed_out": True},
        {"_shards": {"failed": 1}},
        {"aggregations": {"course_refs": {"buckets": {}}}},
        {"aggregations": {"course_refs": {"buckets": {"0": {"doc_count": -1}}}}},
    ]:
        class Client:
            def search(self, **kwargs):
                return body
        try:
            audit_national_course_references(Client(), [{"program_id": "p", "course_id": "c"}])
        except ValueError:
            pass
        else:
            raise AssertionError("Incomplete response accepted")
