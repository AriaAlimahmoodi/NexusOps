"""Preflight or atomically publish the synthetic education v2 snapshot."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from zipfile import ZipFile

from tools.synthetic_scenario import (
    GENERATION_VERSION as SCENARIO_VERSION,
    GENERATOR as SCENARIO_GENERATOR,
    build_synthetic_scenario,
)
from tools.synthetic_candidate_records import (
    GENERATION_VERSION as CANDIDATE_VERSION,
    GENERATOR as CANDIDATE_GENERATOR,
    GRADUATION_YEAR_MAX,
    GRADUATION_YEAR_MIN,
    build_synthetic_candidate_records,
)
from tools.synthetic_domain_coverage import JOB_FIELDS, build_domain_coverage_report
from tools.dataset_registry import canonical_mapping, get_dataset_profile

FILES = {
    "university_graduates": "university_graduates.jsonl",
    "university_courses": "university_courses.jsonl",
    "course_graduate_records": "course_graduate_records.jsonl",
    "skill_mapping": "skill_mapping.jsonl",
}
ALIASES = {dataset: dataset + "_synthetic" for dataset in FILES}
ALIASES["job_postings"] = "job_postings_synthetic"
INPUT_COUNTS = {
    "university_graduates": 1000,
    "university_courses": 111,
    "course_graduate_records": 8000,
    "skill_mapping": 121,
}
EXPECTED_COUNTS = {
    "university_graduates": 1256,
    "university_courses": 367,
    "course_graduate_records": 8256,
    "skill_mapping": 633,
    "job_postings": 600,
}
EXPECTED_POSTINGS_PER_FIELD = 100
DOMAIN_COVERAGE_REPORT = (
    Path(__file__).resolve().parents[1]
    / "docs" / "verification" / "synthetic-domain-coverage.json"
)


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
        require(len(rows) == INPUT_COUNTS[dataset],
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

    audit_path = Path(__file__).resolve().parents[1] / "docs" / "verification" / "iran-data-intake-report.json"
    audit_sha256 = sha256_file(audit_path)
    audit_report = json.loads(audit_path.read_text(encoding="utf-8"))
    graduate_candidates = audit_report["curricula"]["graduate_reference"]["records"]
    require(len(graduate_candidates) == 256,
            "Graduate audit report candidate count differs from the reviewed 256-candidate inventory.")
    candidate_extension = build_synthetic_candidate_records(
        len(graduate_candidates),
        {
            skill
            for course in rows_by_dataset["university_courses"]
            for skill in course.get("skills", [])
        },
        rows_by_dataset["job_postings"],
        audit_sha256=audit_sha256,
    )
    for dataset, additions in candidate_extension.items():
        if dataset in rows_by_dataset:
            rows_by_dataset[dataset].extend(additions)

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

    posting_counts = {
        field: sum(row.get("job_field") == field for row in rows_by_dataset["job_postings"])
        for field in JOB_FIELDS
    }
    require(
        all(count == EXPECTED_POSTINGS_PER_FIELD for count in posting_counts.values()),
        f"Synthetic job-field distribution is invalid: {posting_counts}",
    )
    require(
        all(row.get("graduation_year") != 9999
            for row in rows_by_dataset["university_graduates"]),
        "Synthetic university_graduates must not contain the 9999 year sentinel.",
    )
    synthetic_candidate_years = [
        row["graduation_year"]
        for row in rows_by_dataset["university_graduates"]
        if str(row.get("graduate_id", "")).startswith("SYN-GRAD-GRADUATE-")
    ]
    require(
        all(GRADUATION_YEAR_MIN <= year <= GRADUATION_YEAR_MAX
            for year in synthetic_candidate_years),
        "Generated candidate graduation years are outside the registered synthetic range.",
    )

    courses = {row["course_id"]: row for row in rows_by_dataset["university_courses"]}
    graduates = {
        row["graduate_id"]: row for row in rows_by_dataset["university_graduates"]
    }
    link_pairs = set()

    for row in rows_by_dataset["course_graduate_records"]:
        course = courses.get(row["course_id"])
        graduate = graduates.get(row["graduate_id"])
        if course is None:
            raise ValueError(f"Orphan course link {row['record_id']}")
        if graduate is None:
            raise ValueError(f"Orphan graduate link {row['record_id']}")
        require(row["course_name"] == course["course_name"],
                f"Course name mismatch in link {row['record_id']}")
        require(row["program_id"] == course["program_id"] == graduate["program_id"],
                f"Program mismatch in link {row['record_id']}")
        require(set(row["related_skills"]) <= set(course.get("skills", [])),
                f"Link skill mismatch in {row['record_id']}")
        pair = (row["course_id"], row["graduate_id"])
        require(pair not in link_pairs, f"Duplicate course/graduate link {pair!r}")
        link_pairs.add(pair)

    mapping_pairs = set()
    for row in rows_by_dataset["skill_mapping"]:
        course = courses.get(row["course_id"])
        if course is None:
            raise ValueError(f"Orphan skill mapping {row['mapping_id']}")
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

    build_domain_coverage_report(rows_by_dataset)
    return manifest, source_hash, rows_by_dataset


def _validate_mapping(client, index, dataset, *, require_complete=True):
    response = client.indices.get_mapping(index=index)
    returned_mappings = list(response.values())
    require(bool(returned_mappings), f"{index}: Elasticsearch returned no mapping.")
    expected = canonical_mapping(dataset)
    dynamics = set()
    missing_fields = set()
    type_mismatches = set()
    for item in returned_mappings:
        mapping = item.get("mappings", {})
        dynamics.add(mapping.get("dynamic"))
        actual_properties = mapping.get("properties", {})
        for field, expected_spec in expected["properties"].items():
            actual_spec = actual_properties.get(field)
            if actual_spec is None:
                missing_fields.add(field)
            else:
                actual_type = actual_spec.get("type")
                if actual_type is None and "properties" in actual_spec:
                    actual_type = "object"
                if actual_type != expected_spec["type"]:
                    type_mismatches.add(field)
    if require_complete:
        require(not missing_fields,
                f"{index}: mapping is missing registered fields {sorted(missing_fields)}")
        require(not type_mismatches,
                f"{index}: mapping type mismatch for fields {sorted(type_mismatches)}")
    return {
        "dynamic": sorted(str(value) for value in dynamics),
        "registered_fields_verified": len(expected["properties"]),
        "compatible_with_current_registry": not missing_fields and not type_mismatches,
        "missing_registered_fields": sorted(missing_fields),
        "type_mismatches": sorted(type_mismatches),
    }


def inspect_cluster(client):
    health = client.cluster.health()
    require(health.get("status") == "green",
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
        target_mappings = {}
        for target in targets:
            total = client.count(index=target)["count"]
            classified = client.count(
                index=target,
                query={"term": {"data_classification": "synthetic"}},
            )["count"]
            require(total == classified,
                    f"{alias}: existing target {target} contains non-synthetic rows; refusing alias move")
            target_counts[target] = total
            target_mappings[target] = _validate_mapping(
                client, target, dataset, require_complete=False
            )
        real_alias = get_dataset_profile(dataset).get("real_index")
        real_targets = sorted(
            index for index, metadata in visible.items()
            if real_alias and real_alias in metadata.get("aliases", {})
        )
        require(alias != real_alias,
                f"Synthetic alias {alias} collides with real alias {real_alias}.")
        require(not (set(targets) & set(real_targets)),
                f"Synthetic alias {alias} shares a target with real alias {real_alias}.")
        sentinel_count = None
        if dataset == "university_graduates":
            sentinel_count = sum(
                client.count(
                    index=target,
                    query={"term": {"graduation_year": 9999}},
                )["count"]
                for target in targets
            )
        result[dataset] = {
            "legacy_index_present": legacy is not None,
            "legacy_documents": client.count(index=dataset)["count"] if legacy else None,
            "proposed_alias": alias,
            "existing_alias_targets": targets,
            "existing_alias_document_counts": target_counts,
            "existing_alias_targets_synthetic_only": True,
            "existing_alias_target_mappings": target_mappings,
            "real_alias": real_alias,
            "real_alias_targets": real_targets,
            "real_alias_targets_disjoint": not (set(targets) & set(real_targets)),
            "existing_graduation_year_9999_count": sentinel_count,
        }
    return health, result


def publish(client, source_path, manifest, source_hash, rows_by_dataset):
    from tools.retained_sources import validate_synthetic_batch

    validate_synthetic_batch(rows_by_dataset)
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
                    document["source"] = f"{source_label}; synthetic basis={previous_source}"
                document["generation_version"] = (
                    document.get("generation_version")
                    or (SCENARIO_VERSION if dataset == "skill_mapping" else "2.0.0")
                )
                document["generator"] = (
                    document.get("generator")
                    or (SCENARIO_GENERATOR if dataset == "skill_mapping"
                        else "NexusOps synthetic education v2 package")
                )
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
                f"indexed={indexed}; errors={errors[:3] if isinstance(errors, list) else errors}"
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
    audited_documents = {}
    audited_mappings = {}
    audited_counts = {}
    try:
        for dataset, index in staged.items():
            alias = ALIASES[dataset]
            targets = client.indices.get_alias(name=alias)
            require(set(targets) == {index}, f"{alias}: unexpected alias target")
            count = client.count(index=alias)["count"]
            require(count == EXPECTED_COUNTS[dataset],
                    f"{alias}: published count mismatch")
            audited_counts[alias] = count
            audited_mappings[alias] = _validate_mapping(client, alias, dataset)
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
            audited_documents[dataset] = []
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
                audited_documents[dataset].append(document)
                audited += 1
            require(audited == EXPECTED_COUNTS[dataset],
                    f"{alias}: source audit count mismatch ({audited})")

        courses = {
            row["course_id"]: row
            for row in audited_documents["university_courses"]
        }
        graduates = {
            row["graduate_id"]: row
            for row in audited_documents["university_graduates"]
        }
        for row in audited_documents["university_graduates"]:
            require(row.get("graduation_year") != 9999,
                    f"university_graduates: sentinel year in {row.get('graduate_id')}")
            if str(row.get("graduate_id", "")).startswith("SYN-GRAD-GRADUATE-"):
                require(
                    GRADUATION_YEAR_MIN <= row["graduation_year"] <= GRADUATION_YEAR_MAX,
                    f"university_graduates: generated year outside range for {row['graduate_id']}",
                )
                require(
                    not {
                        "employment_months", "career_relevance", "job_title",
                        "job_field", "additional_training", "follow_up_months",
                    }.intersection(row),
                    f"university_graduates: synthetic outcome found for {row['graduate_id']}",
                )
        link_pairs = set()
        for row in audited_documents["course_graduate_records"]:
            course = courses.get(row["course_id"])
            graduate = graduates.get(row["graduate_id"])
            if course is None or graduate is None:
                raise ValueError(f"course_graduate_records: orphan link {row.get('record_id')}")
            require(row["course_name"] == course["course_name"],
                    f"course_graduate_records: course-name mismatch in {row.get('record_id')}")
            require(
                row["program_id"] == course["program_id"] == graduate["program_id"],
                f"course_graduate_records: program mismatch in {row.get('record_id')}",
            )
            require(
                set(row["related_skills"]) <= set(course.get("skills", [])),
                f"course_graduate_records: invalid related skills in {row.get('record_id')}",
            )
            pair = (row["course_id"], row["graduate_id"])
            require(pair not in link_pairs,
                    f"course_graduate_records: duplicate relationship {pair!r}")
            link_pairs.add(pair)
        mapping_pairs = set()
        for row in audited_documents["skill_mapping"]:
            course = courses.get(row["course_id"])
            if course is None or row["skill_id"] not in course["skills"]:
                raise ValueError(f"skill_mapping: invalid course/skill relationship {row.get('mapping_id')}")
            require(course["program_id"] == row["program_id"],
                    f"skill_mapping: program mismatch in {row.get('mapping_id')}")
            pair = (row["program_id"], row["skill_id"], row["course_id"])
            require(pair not in mapping_pairs,
                    f"skill_mapping: duplicate relationship {pair!r}")
            mapping_pairs.add(pair)
        catalog_skills = {
            skill for course in courses.values() for skill in course.get("skills", [])
        }
        for row in audited_documents["job_postings"]:
            require(set(row["skills"]) <= catalog_skills,
                    f"job_postings: unknown skill in {row.get('posting_id')}")
        audited_postings_by_field = {
            field: sum(
                row.get("job_field") == field
                for row in audited_documents["job_postings"]
            )
            for field in JOB_FIELDS
        }
        require(
            all(count == EXPECTED_POSTINGS_PER_FIELD
                for count in audited_postings_by_field.values()),
            f"job_postings: audited job-field distribution is invalid: {audited_postings_by_field}",
        )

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
        "row_counts": EXPECTED_COUNTS,
        "audited_alias_counts": audited_counts,
        "audited_alias_mappings": audited_mappings,
        "audited_relationship_counts": {
            "course_graduate_records": len(link_pairs),
            "skill_mapping_records": len(audited_documents["skill_mapping"]),
            "synthetic_postings_per_field": audited_postings_by_field,
        },
        "audited_domain_coverage": build_domain_coverage_report(audited_documents),
        "graduate_candidate_supplement": {
            "candidate_count": 256,
            "candidate_text_used_as_evidence": False,
            "generation_version": CANDIDATE_VERSION,
            "generator": CANDIDATE_GENERATOR,
            "generated_courses": 256,
            "generated_graduates": 256,
            "generated_course_graduate_links": 256,
            "generated_skill_mappings": 512,
        },
        "source_sha256": source_hash,
        "observed_at": timestamp,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("validate", "preflight", "publish"))
    parser.add_argument("source", type=Path, help="Original synthetic education v2 ZIP")
    args = parser.parse_args()

    manifest, source_hash, rows = load_bundle(args.source)
    repo_root = Path(__file__).resolve().parents[1]
    audit_path = repo_root / "docs" / "verification" / "iran-data-intake-report.json"
    candidate_source = {
        "report": audit_path.relative_to(repo_root).as_posix(),
        "report_sha256": sha256_file(audit_path),
        "candidate_count": 256,
        "candidate_text_used_as_evidence": False,
        "generation_version": CANDIDATE_VERSION,
        "generator": CANDIDATE_GENERATOR,
        "generated_courses": 256,
        "generated_graduates": 256,
        "generated_course_graduate_links": 256,
        "generated_skill_mappings": 512,
    }
    if args.operation == "validate":
        coverage_report = build_domain_coverage_report(rows)
        coverage_report["source_batch"] = manifest["batch"]
        coverage_report["source_sha256"] = source_hash
        coverage_report["snapshot_counts"] = {
            dataset: len(values) for dataset, values in rows.items()
        }
        DOMAIN_COVERAGE_REPORT.write_text(
            json.dumps(coverage_report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        print(json.dumps({
            "status": "local_contracts_passed",
            "source_sha256": source_hash,
            "batch": manifest["batch"],
            "row_counts": {key: len(value) for key, value in rows.items()},
            "classification": "synthetic",
            "generation_version": {
                "education_archive": "2.0.0",
                "scenario_supplement": SCENARIO_VERSION,
                "graduate_candidate_supplement": CANDIDATE_VERSION,
            },
            "graduate_candidate_supplement": candidate_source,
            "domain_coverage_report": DOMAIN_COVERAGE_REPORT.relative_to(repo_root).as_posix(),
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
                "graduate_candidate_supplement": candidate_source,
                "cluster_status": health.get("status"),
                "unassigned_shards": health.get("unassigned_shards"),
                "datasets": inventory,
                "replicas_for_new_indices": 0,
                "elasticsearch_written": False,
            }, ensure_ascii=False, indent=2))
        else:
            receipt = publish(client, args.source, manifest, source_hash, rows)
            coverage_report = receipt["audited_domain_coverage"]
            coverage_report["source_batch"] = manifest["batch"]
            coverage_report["source_sha256"] = source_hash
            coverage_report["snapshot_counts"] = {
                dataset: len(values) for dataset, values in rows.items()
            }
            coverage_report["published_alias_counts"] = receipt["audited_alias_counts"]
            coverage_report["published_aliases"] = receipt["active_aliases"]
            coverage_report["published_relationship_counts"] = (
                receipt["audited_relationship_counts"]
            )
            DOMAIN_COVERAGE_REPORT.write_text(
                json.dumps(coverage_report, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            receipt["domain_coverage_report"] = (
                DOMAIN_COVERAGE_REPORT.relative_to(repo_root).as_posix()
            )
            print(json.dumps(receipt, ensure_ascii=False, indent=2))
    finally:
        client.close()


if __name__ == "__main__":
    main()
