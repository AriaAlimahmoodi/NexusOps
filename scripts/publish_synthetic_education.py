"""Preflight or atomically publish the synthetic education v2 snapshot."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from tools.synthetic_scenario import (
    COLLECTION_BATCH as SCENARIO_BATCH,
    GENERATION_VERSION as SCENARIO_VERSION,
    GENERATOR as SCENARIO_GENERATOR,
    build_synthetic_scenario,
)
from tools.dataset_registry import canonical_mapping, get_dataset_profile

FILES = {
    "university_graduates": "university_graduates.jsonl",
    "university_courses": "university_courses.jsonl",
    "course_graduate_records": "course_graduate_records.jsonl",
    "skill_mapping": "skill_mapping.jsonl",
}
ALIASES = {dataset: dataset + "_synthetic" for dataset in FILES}
ALIASES["job_postings"] = "job_postings_synthetic"
LEGACY_COUNTS = {
    "university_graduates": 30,
    "university_courses": 20,
    "course_graduate_records": 240,
    "skill_mapping": 30,
}
EXPECTED_COUNTS = {
    "university_graduates": 1000,
    "university_courses": 111,
    "course_graduate_records": 8000,
    "skill_mapping": 121,
    "job_postings": 24,
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_jsonl(archive, member):
    with archive.open(member) as stream:
        return [json.loads(line) for line in stream if line.strip()]


def check_type(value, spec, label):
    if value is None:
        return
    kind = spec.get("type")
    if kind == "keyword":
        if isinstance(value, str):
            require(bool(value.strip()), f"{label}: empty keyword")
        else:
            require(
                isinstance(value, list)
                and all(isinstance(x, str) and x.strip() for x in value),
                f"{label}: expected string or string array",
            )
    elif kind == "boolean":
        require(type(value) is bool, f"{label}: expected boolean")
    elif kind == "integer":
        require(type(value) is int, f"{label}: expected integer")
    elif kind in ("float", "double", "scaled_float", "half_float"):
        require(type(value) in (int, float), f"{label}: expected number")
    elif kind == "date":
        require(isinstance(value, str), f"{label}: expected ISO date")
        datetime.fromisoformat(value.replace("Z", "+00:00"))
    elif kind == "object":
        require(isinstance(value, dict), f"{label}: expected object")
        children = spec.get("properties", {})
        require(not (set(value) - set(children)), f"{label}: unknown nested field")
        for key, item in value.items():
            check_type(item, children[key], f"{label}.{key}")
    else:
        raise ValueError(f"{label}: unsupported Registry type {kind!r}")


def load_bundle(source_path):
    source_hash = sha256_file(source_path)
    with ZipFile(source_path) as archive:
        names = archive.namelist()
        require(len(names) == len(set(names)), "Archive has duplicate members.")
        manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
        require(manifest.get("batch") == "nexusops-iran-synthetic-cohorts-v2",
                "Unexpected synthetic collection batch.")
        rows_by_dataset = {
            dataset: read_jsonl(archive, member)
            for dataset, member in FILES.items()
        }

    for dataset, rows in rows_by_dataset.items():
        require(len(rows) == EXPECTED_COUNTS[dataset],
                f"{dataset}: unexpected row count {len(rows)}")
        profile = get_dataset_profile(dataset)
        contract = profile["synthetic_validation"]
        properties = canonical_mapping(dataset)["properties"]
        id_fields = profile.get(
            "synthetic_document_id_fields",
            profile["document_id_fields"],
        )
        identities = set()

        for position, row in enumerate(rows):
            label = f"{dataset}[{position}]"
            require(row.get("data_classification") == "synthetic",
                    f"{label}: classification must be synthetic")
            require(row.get("collection_batch") == manifest["batch"],
                    f"{label}: batch mismatch")
            require(row.get("country") == "IR", f"{label}: country must be IR")
            require(not (set(row) - set(properties)),
                    f"{label}: fields absent from Registry: {sorted(set(row) - set(properties))}")

            for field in contract["required_fields"]:
                value = row.get(field)
                require(value is not None and (not isinstance(value, str) or value.strip()),
                        f"{label}: missing required field {field}")

            identity = tuple(row.get(field) for field in id_fields)
            require(all(value is not None and str(value).strip() for value in identity),
                    f"{label}: missing identity")
            require(identity not in identities, f"{label}: duplicate identity {identity!r}")
            identities.add(identity)

            for field, value in row.items():
                check_type(value, properties[field], f"{label}.{field}")

            for field, bounds in contract["expected_numeric_ranges"].items():
                value = row.get(field)
                if value is not None:
                    require(type(value) in (int, float), f"{label}.{field}: not numeric")
                    require(bounds.get("min") is None or value >= bounds["min"],
                            f"{label}.{field}: below minimum")
                    require(bounds.get("max") is None or value <= bounds["max"],
                            f"{label}.{field}: above maximum")

    scenario = build_synthetic_scenario(
        rows_by_dataset["university_courses"],
        rows_by_dataset["skill_mapping"],
        source_sha256=source_hash,
    )
    rows_by_dataset["skill_mapping"] = scenario["skill_mapping"]
    rows_by_dataset["job_postings"] = scenario["job_postings"]

    for dataset, rows in rows_by_dataset.items():
        require(len(rows) == EXPECTED_COUNTS[dataset],
                f"{dataset}: unexpected publication row count {len(rows)}")
        profile = get_dataset_profile(dataset)
        contract = profile["synthetic_validation"]
        properties = canonical_mapping(dataset)["properties"]
        id_fields = profile.get(
            "synthetic_document_id_fields", profile["document_id_fields"]
        )
        identities = set()
        for position, row in enumerate(rows):
            label = f"{dataset}[{position}]"
            require(row.get("data_classification") == "synthetic",
                    f"{label}: classification must be synthetic")
            require(bool(row.get("collection_batch")),
                    f"{label}: collection_batch is required")
            if dataset in {"job_postings", "skill_mapping"}:
                require(bool(row.get("source")), f"{label}: source is required")
                require(bool(row.get("generation_version")),
                        f"{label}: generation_version is required")
                require(bool(row.get("generator")), f"{label}: generator is required")
            require(not (set(row) - set(properties)),
                    f"{label}: fields absent from Registry: {sorted(set(row) - set(properties))}")
            for field in contract["required_fields"]:
                value = row.get(field)
                require(value is not None and (not isinstance(value, str) or value.strip()),
                        f"{label}: missing required field {field}")
            identity = tuple(row.get(field) for field in id_fields)
            require(all(value is not None and str(value).strip() for value in identity),
                    f"{label}: missing identity")
            require(identity not in identities, f"{label}: duplicate identity {identity!r}")
            identities.add(identity)
            for field, value in row.items():
                check_type(value, properties[field], f"{label}.{field}")
            for field, bounds in contract["expected_numeric_ranges"].items():
                value = row.get(field)
                if value is not None:
                    require(type(value) in (int, float), f"{label}.{field}: not numeric")
                    require(bounds.get("min") is None or value >= bounds["min"],
                            f"{label}.{field}: below minimum")
                    require(bounds.get("max") is None or value <= bounds["max"],
                            f"{label}.{field}: above maximum")

    courses = {row["course_id"]: row for row in rows_by_dataset["university_courses"]}
    graduates = {row["graduate_id"] for row in rows_by_dataset["university_graduates"]}
    link_pairs = set()

    for row in rows_by_dataset["course_graduate_records"]:
        require(row["course_id"] in courses, f"Orphan course link {row['record_id']}")
        require(row["graduate_id"] in graduates, f"Orphan graduate link {row['record_id']}")
        pair = (row["course_id"], row["graduate_id"])
        require(pair not in link_pairs, f"Duplicate course/graduate link {pair!r}")
        link_pairs.add(pair)

    mapping_pairs = set()
    for row in rows_by_dataset["skill_mapping"]:
        course = courses.get(row["course_id"])
        require(course is not None, f"Orphan skill mapping {row['mapping_id']}")
        require(course["program_id"] == row["program_id"],
                f"Program mismatch in mapping {row['mapping_id']}")
        require(course["course_name"] == row["course_name"],
                f"Course mismatch in mapping {row['mapping_id']}")
        require(row["skill_id"] in course["skills"],
                f"Skill absent from course in mapping {row['mapping_id']}")
        pair = (row["program_id"], row["skill_id"], row["course_id"])
        require(pair not in mapping_pairs, f"Duplicate skill mapping {pair!r}")
        mapping_pairs.add(pair)

        expected_gap = row["market_demand"] - row["course_coverage"]
        require(abs(row["market_gap"] - expected_gap) <= 1e-6,
                f"Incorrect synthetic gap formula for {row['mapping_id']}")

    course_skill_vocabulary = {
        skill for row in courses.values() for skill in row.get("skills", [])
    }
    for row in rows_by_dataset["job_postings"]:
        require(row["skills"], f"{row['posting_id']}: skills must not be empty")
        require(set(row["skills"]) <= course_skill_vocabulary,
                f"{row['posting_id']}: uses a skill outside the synthetic curriculum")
        require(row["skill_count"] == len(row["skills"]),
                f"{row['posting_id']}: skill_count mismatch")

    return manifest, source_hash, rows_by_dataset


def inspect_cluster(client):
    health = client.cluster.health()
    require(health.get("status") in {"green", "yellow"},
            f"Cluster is not publishable: status={health.get('status')!r}")
    visible = client.indices.get(index="*", allow_no_indices=True, expand_wildcards="open")
    result = {}
    for dataset, alias in ALIASES.items():
        legacy = visible.get(dataset)
        targets = sorted(
            index for index, metadata in visible.items()
            if alias in metadata.get("aliases", {})
        )
        if alias in visible and alias not in targets:
            raise ValueError(
                f"Synthetic alias name is occupied by a concrete index: {alias}; "
                "existing data will not be replaced."
            )
        target_counts = {}
        for target in targets:
            total = client.count(index=target)["count"]
            classified = client.count(
                index=target,
                query={"term": {"data_classification": "synthetic"}},
            )["count"]
            require(total == classified,
                    f"{alias}: existing target {target} contains non-synthetic rows; refusing alias move")
            target_counts[target] = total
        result[dataset] = {
            "legacy_index_present": legacy is not None,
            "legacy_documents": client.count(index=dataset)["count"] if legacy else None,
            "proposed_alias": alias,
            "existing_alias_targets": targets,
            "existing_alias_document_counts": target_counts,
            "existing_alias_targets_synthetic_only": True,
        }
    return health, result


def publish(client, source_path, manifest, source_hash, rows_by_dataset):
    from elasticsearch.helpers import bulk, scan

    health, inventory = inspect_cluster(client)
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    staged = {}
    actions = []
    previous_alias_targets = {
        dataset: list(item["existing_alias_targets"])
        for dataset, item in inventory.items()
    }

    for dataset, rows in rows_by_dataset.items():
        profile = get_dataset_profile(dataset)
        id_fields = profile.get(
            "synthetic_document_id_fields",
            profile["document_id_fields"],
        )
        alias = ALIASES[dataset]
        index = alias + "__v_" + __import__("uuid").uuid4().hex[:16]
        staged[dataset] = index
        client.indices.create(
            index=index,
            settings={"number_of_replicas": 0},
            mappings=canonical_mapping(dataset),
        )

        member = FILES.get(dataset)
        source_label = (
            f"{source_path.name}#{member}; SHA-256={source_hash}"
            if member else None
        )
        operations = []
        for row in rows:
            document = dict(row)
            previous_source = document.get("source")
            if dataset == "job_postings":
                document["source"] = previous_source
                document["generation_version"] = SCENARIO_VERSION
                document["generator"] = SCENARIO_GENERATOR
            else:
                document["source"] = source_label
                if previous_source:
                    document["source"] += f"; synthetic basis={previous_source}"
                if dataset == "skill_mapping":
                    document["generation_version"] = SCENARIO_VERSION
                    document["generator"] = SCENARIO_GENERATOR
                else:
                    document["generation_version"] = "2.0.0"
                    document["generator"] = "NexusOps synthetic education v2 package"
            document["observed_at"] = timestamp
            document["time_granularity"] = (
                "synthetic_scenario_sequence"
                if dataset == "job_postings"
                else "synthetic_scenario_snapshot"
                if dataset == "skill_mapping"
                else "snapshot"
            )
            document["data_classification"] = "synthetic"
            doc_id = "::".join(str(document[field]).strip() for field in id_fields)
            operations.append({
                "_op_type": "create",
                "_index": index,
                "_id": doc_id,
                "_source": document,
            })

        indexed, errors = bulk(
            client,
            operations,
            chunk_size=500,
            raise_on_error=False,
        )
        if errors or indexed != len(rows):
            raise ValueError(
                f"{dataset}: staging failed; index retained={index}; "
                f"indexed={indexed}; errors={errors[:3]}"
            )
        client.indices.refresh(index=index)
        count = client.count(index=index)["count"]
        require(count == len(rows), f"{dataset}: staged count mismatch")
        for previous in previous_alias_targets[dataset]:
            actions.append({"remove": {
                "index": previous, "alias": alias, "must_exist": True,
            }})
        actions.append({"add": {"index": index, "alias": alias}})

    receipt = client.indices.update_aliases(actions=actions)
    require(receipt.get("acknowledged"), "Atomic alias update was not acknowledged.")

    analytics_scenarios = {}
    try:
        for dataset, index in staged.items():
            alias = ALIASES[dataset]
            targets = client.indices.get_alias(name=alias)
            require(set(targets) == {index}, f"{alias}: unexpected alias target")
            require(client.count(index=alias)["count"] == EXPECTED_COUNTS[dataset],
                    f"{alias}: published count mismatch")
            classified = client.count(
                index=alias,
                query={"term": {"data_classification": "synthetic"}},
            )["count"]
            require(classified == EXPECTED_COUNTS[dataset],
                    f"{alias}: classification audit failed")
            profile = get_dataset_profile(dataset)
            required_fields = set(profile["synthetic_validation"]["required_fields"])
            required_fields.update(profile["provenance_contract"]["required_fields"])
            required_fields.update({"generation_version", "generator"})
            id_fields = profile.get(
                "synthetic_document_id_fields", profile["document_id_fields"]
            )
            identities = set()
            audited = 0
            for hit in scan(
                client,
                index=alias,
                query={"query": {"match_all": {}}},
                _source=True,
                size=500,
            ):
                document = hit.get("_source") or {}
                missing_fields = sorted(required_fields - set(document))
                require(not missing_fields,
                        f"{alias}: document {hit.get('_id')} missing fields {missing_fields}")
                require(document.get("data_classification") == "synthetic",
                        f"{alias}: document {hit.get('_id')} is not synthetic")
                identity = tuple(document.get(field) for field in id_fields)
                require(all(value is not None and str(value).strip() for value in identity),
                        f"{alias}: document {hit.get('_id')} has incomplete identity")
                require(identity not in identities,
                        f"{alias}: duplicate document identity {identity!r}")
                identities.add(identity)
                audited += 1
            require(audited == EXPECTED_COUNTS[dataset],
                    f"{alias}: source audit count mismatch ({audited})")

        from tools.university_market_analytics import analyze_university_market

        for analysis_type in (
            "skill_demand", "skill_gaps", "major_comparison",
            "course_effectiveness", "curriculum_recommendations",
        ):
            result = analyze_university_market(analysis_type, limit=10)
            rows_out = result.get("rows") or result.get("recommendations") or []
            require(result.get("status") in {"success", "limited"},
                    f"Analytics scenario failed: {analysis_type}: {result.get('error')}")
            require(bool(rows_out),
                    f"Analytics scenario returned no rows: {analysis_type}")
            analytics_scenarios[analysis_type] = {
                "status": result["status"],
                "returned_rows": len(rows_out),
                "data_classification": "synthetic",
            }
    except Exception:
        rollback = []
        for dataset, index in staged.items():
            rollback.append({"remove": {
                "index": index, "alias": ALIASES[dataset], "must_exist": True,
            }})
            for previous in previous_alias_targets[dataset]:
                rollback.append({"add": {"index": previous, "alias": ALIASES[dataset]}})
        client.indices.update_aliases(actions=rollback)
        raise

    return {
        "published": True,
        "cluster_status_before_publish": health.get("status"),
        "unassigned_shards_before_publish": health.get("unassigned_shards"),
        "active_aliases": {
            ALIASES[dataset]: {
                "index": staged[dataset],
                "documents": EXPECTED_COUNTS[dataset],
            }
            for dataset in staged
        },
        "legacy_indices_retained": inventory,
        "previous_alias_targets_retained": previous_alias_targets,
        "analytics_scenarios": analytics_scenarios,
        "source_sha256": source_hash,
        "observed_at": timestamp,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("validate", "preflight", "publish"))
    parser.add_argument("source", type=Path, help="Original synthetic education v2 ZIP")
    args = parser.parse_args()

    manifest, source_hash, rows = load_bundle(args.source)
    if args.operation == "validate":
        print(json.dumps({
            "status": "local_contracts_passed",
            "source_sha256": source_hash,
            "batch": manifest["batch"],
            "row_counts": {key: len(value) for key, value in rows.items()},
            "classification": "synthetic",
            "generation_version": {
                "education_archive": "2.0.0",
                "scenario_supplement": SCENARIO_VERSION,
            },
            "elasticsearch_written": False,
        }, ensure_ascii=False, indent=2))
        return

    from config import get_elasticsearch_client

    client = get_elasticsearch_client()
    try:
        health, inventory = inspect_cluster(client)
        if args.operation == "preflight":
            print(json.dumps({
                "status": "preflight_passed",
                "source_sha256": source_hash,
                "batch": manifest["batch"],
                "row_counts": {key: len(value) for key, value in rows.items()},
                "cluster_status": health.get("status"),
                "unassigned_shards": health.get("unassigned_shards"),
                "datasets": inventory,
                "replicas_for_new_indices": 0,
                "elasticsearch_written": False,
            }, ensure_ascii=False, indent=2))
        else:
            receipt = publish(client, args.source, manifest, source_hash, rows)
            print(json.dumps(receipt, ensure_ascii=False, indent=2))
    finally:
        client.close()


if __name__ == "__main__":
    main()
