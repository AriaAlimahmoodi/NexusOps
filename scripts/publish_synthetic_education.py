"""Preflight or atomically publish the synthetic education v2 snapshot."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from elasticsearch.helpers import bulk
import os
from getpass import getpass

if not os.getenv("ELASTICSEARCH_PASSWORD"):
    os.environ["ELASTICSEARCH_PASSWORD"] = getpass("Elasticsearch password: ")

from config import get_elasticsearch_client
from tools.dataset_registry import canonical_mapping, get_dataset_profile

FILES = {
    "university_graduates": "university_graduates.jsonl",
    "university_courses": "university_courses.jsonl",
    "course_graduate_records": "course_graduate_records.jsonl",
    "skill_mapping": "skill_mapping.jsonl",
}
ALIASES = {dataset: dataset + "_synthetic" for dataset in FILES}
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

    return manifest, source_hash, rows_by_dataset


def inspect_cluster(client):
    health = client.cluster.health()
    visible = client.indices.get(index="*", allow_no_indices=True, expand_wildcards="open")
    result = {}
    for dataset, alias in ALIASES.items():
        legacy = visible.get(dataset)
        alias_exists = alias in visible or any(
            alias in value.get("aliases", {}) for value in visible.values()
        )
        require(legacy is not None, f"Legacy index is missing: {dataset}")
        count = client.count(index=dataset)["count"]
        require(count == LEGACY_COUNTS[dataset],
                f"{dataset}: expected legacy count {LEGACY_COUNTS[dataset]}, got {count}")
        require(not alias_exists, f"Proposed alias is already occupied: {alias}")
        result[dataset] = {
            "legacy_documents": count,
            "proposed_alias": alias,
            "alias_available": True,
        }
    return health, result


def publish(client, source_path, manifest, source_hash, rows_by_dataset):
    health, inventory = inspect_cluster(client)
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    staged = {}
    actions = []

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

        member = FILES[dataset]
        source_label = f"{source_path.name}#{member}; SHA-256={source_hash}"
        operations = []
        for row in rows:
            document = dict(row)
            previous_source = document.get("source")
            document["source"] = source_label
            if previous_source:
                document["source"] += f"; mapping basis={previous_source}"
            document["observed_at"] = timestamp
            document["time_granularity"] = "snapshot"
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
        actions.append({"add": {"index": index, "alias": alias}})

    receipt = client.indices.update_aliases(actions=actions)
    require(receipt.get("acknowledged"), "Atomic alias update was not acknowledged.")

    try:
        for dataset, index in staged.items():
            alias = ALIASES[dataset]
            targets = client.indices.get_alias(name=alias)
            require(set(targets) == {index}, f"{alias}: unexpected alias target")
            require(client.count(index=alias)["count"] == EXPECTED_COUNTS[dataset],
                    f"{alias}: published count mismatch")
    except Exception:
        rollback = []
        for dataset, index in staged.items():
            rollback.append({"remove": {
                "index": index, "alias": ALIASES[dataset], "must_exist": True,
            }})
            rollback.append({"add": {"index": dataset, "alias": ALIASES[dataset]}})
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
        "source_sha256": source_hash,
        "observed_at": timestamp,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("preflight", "publish"))
    parser.add_argument("source", type=Path, help="Original synthetic education v2 ZIP")
    args = parser.parse_args()

    manifest, source_hash, rows = load_bundle(args.source)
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
            print(json.dumps(
                publish(client, args.source, manifest, source_hash, rows),
                ensure_ascii=False,
                indent=2,
            ))
    finally:
        client.close()


if __name__ == "__main__":
    main()