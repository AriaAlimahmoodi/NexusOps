"""Audit published synthetic relationship endpoints and reproduce a supplement gap."""
import json
from collections import Counter

from elasticsearch.helpers import scan

from tools.dataset_registry import get_dataset_index
from tools.synthetic_candidate_records import COLLECTION_BATCH


def verify(client):
    def rows(dataset):
        alias = get_dataset_index(dataset, "synthetic")
        result = [hit["_source"] for hit in scan(client, index=alias)]
        if not result or any(row.get("data_classification") != "synthetic" for row in result):
            raise ValueError(f"Empty or mixed classification: {alias}")
        return result

    courses = rows("university_courses")
    graduates = rows("university_graduates")
    links = rows("course_graduate_records")
    mappings = rows("skill_mapping")
    course_keys = {(r["program_id"], r["course_id"]) for r in courses}
    graduate_keys = {(r["program_id"], r["graduate_id"]) for r in graduates}
    violations = {
        "duplicate_course_ids": len(courses) - len({r["course_id"] for r in courses}),
        "duplicate_graduate_ids": len(graduates) - len({r["graduate_id"] for r in graduates}),
        "duplicate_record_ids": len(links) - len({r["record_id"] for r in links}),
        "duplicate_mapping_ids": len(mappings) - len({r["mapping_id"] for r in mappings}),
        "duplicate_link_pairs": len(links) - len({(r["course_id"], r["graduate_id"]) for r in links}),
        "orphan_course_links": sum((r["program_id"], r["course_id"]) not in course_keys for r in links),
        "orphan_graduate_links": sum((r["program_id"], r["graduate_id"]) not in graduate_keys for r in links),
        "orphan_course_mappings": sum((r["program_id"], r["course_id"]) not in course_keys for r in mappings),
    }
    assigned = {(r["program_id"], r["course_id"], skill) for r in courses for skill in r["skills"]}
    violations["unsupported_skill_links"] = sum(
        (r["program_id"], r["course_id"], r["skill_id"]) not in assigned for r in mappings
    )
    scoped = [r for r in courses if r["collection_batch"] == COLLECTION_BATCH]
    checked = [r for r in mappings if r["collection_batch"] == COLLECTION_BATCH]
    if not scoped or not checked:
        raise ValueError("Missing published supplement")
    frequency = Counter(skill for row in scoped for skill in set(row["skills"]))
    violations["coverage_mismatch"] = sum(
        round(5 * frequency[r["skill_id"]] / len(scoped), 2) != r["course_coverage"] for r in checked
    )
    violations["gap_mismatch"] = sum(
        round(r["market_demand"] - r["course_coverage"], 2) != r["market_gap"] for r in checked
    )
    trace = min(checked, key=lambda row: row["mapping_id"])
    return {
        "status": "FAIL" if any(violations.values()) else "PASS",
        "classification": "synthetic", "batch": COLLECTION_BATCH,
        "links_checked": len(links), "mappings_checked": len(mappings),
        "supplement_courses": len(scoped), "supplement_mappings": len(checked),
        "trace": {key: trace[key] for key in ("course_id", "mapping_id", "skill_id", "market_demand", "course_coverage", "market_gap")},
        "trace_coverage_numerator": frequency[trace["skill_id"]], "violations": violations,
    }


if __name__ == "__main__":
    from config import get_elasticsearch_client

    with get_elasticsearch_client() as es:
        report = verify(es)
    print(json.dumps(report, indent=2))
    raise SystemExit(report["status"] != "PASS")
