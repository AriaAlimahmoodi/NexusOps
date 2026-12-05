"""Validate and publish the official national curriculum into isolated aliases.

Dry-run is the default. Publishing creates versioned, strict-mapping indexes and
adds new aliases only after both datasets have passed count and provenance checks.
It never changes the existing curriculum_catalog_real alias.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from elasticsearch.helpers import bulk

from tools.dataset_registry import canonical_mapping
from tools.datasets.alias_migration import build_alias_swap_actions
from tools.datasets.text_normalization import normalize_official_text, normalize_search_key
from tools.runtime.config import get_elasticsearch_client

EXPECTED_SOURCE_HASHES = {
    "bachelor": "4408feb09daf981e6006e1f10f7c690678fc91831c8a80a58361f894892e5a67",
    "graduate": "e890eedc2e85eef33c4a9352a0e01d2cc8340e14df4d87b923cf835c2d0c75bd",
}
EXPECTED_TRACK_COUNTS = {
    "software": 51,
    "artificial_intelligence": 35,
    "computer_architecture": 32,
    "algorithms_computation": 27,
    "computer_networks": 29,
    "secure_computing": 27,
    "data_science": 32,
    "internet_of_things": 23,
}
COURSE_ALIAS = "curriculum_catalog_national_real"
RULES_ALIAS = "curriculum_program_rules_national_real"


def _existing_alias_targets(client, alias: str) -> list[str]:
    if client.indices.exists_alias(name=alias):
        return sorted(client.indices.get_alias(name=alias))
    if client.indices.exists(index=alias):
        raise ValueError(f"Destination {alias} exists as a concrete index; refusing to replace it.")
    return []


def load_and_validate(path: Path) -> tuple[dict, list[dict], list[dict]]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if payload.get("dataset_id") != "iran_national_computer_engineering_curriculum":
        raise ValueError("Unexpected national curriculum dataset_id.")
    batch = payload.get("collection_batch")
    if not isinstance(batch, str) or not batch.strip():
        raise ValueError("collection_batch is required.")

    sources = payload.get("sources", {})
    for name, expected in EXPECTED_SOURCE_HASHES.items():
        source = sources.get(name, {})
        if source.get("sha256") != expected:
            raise ValueError(f"Source SHA-256 mismatch for {name}.")
        if not source.get("official_url") or not source.get("file"):
            raise ValueError(f"Source reference is incomplete for {name}.")

    records = payload.get("records")
    if not isinstance(records, list) or len(records) != 336:
        raise ValueError("Expected 336 course-membership records.")
    levels = Counter(row.get("study_level") for row in records)
    if levels != Counter({"master": 256, "bachelor": 80}):
        raise ValueError(f"Unexpected degree record counts: {dict(levels)}")
    tracks = Counter(
        row.get("specialization") for row in records if row.get("study_level") == "master"
    )
    if dict(tracks) != EXPECTED_TRACK_COUNTS:
        raise ValueError(f"Unexpected MSc track counts: {dict(tracks)}")
    course_ids = [row.get("course_id") for row in records]
    if any(not isinstance(value, str) or not value.strip() for value in course_ids):
        raise ValueError("Every course record must have a course_id.")
    if len(set(course_ids)) != len(course_ids):
        raise ValueError("Course IDs must be unique within the extracted membership set.")

    courses = []
    observed_at = datetime.now(timezone.utc).isoformat()
    for row in records:
        source_key = "bachelor" if row["study_level"] == "bachelor" else "graduate"
        source = sources[source_key]
        if row.get("source_document_sha256") != source["sha256"]:
            raise ValueError(f"Record source hash mismatch for {row['course_id']}.")
        if not row.get("syllabus_text_fa", "").strip():
            raise ValueError(f"Missing syllabus text for {row['course_id']}.")
        category = row.get("course_category")
        if category not in {"foundation", "core_required", "specialized_elective", "employability"}:
            raise ValueError(f"Unrecognized course category for {row['course_id']}.")
        courses.append({
            "record_type": "course_membership",
            "program_id": row["program_id"],
            "program_name_fa": normalize_official_text(row["program_name_fa"]),
            "major": normalize_official_text(row["major"]),
            "study_level": row["study_level"],
            "level": row["level"],
            "course_id": row["course_id"],
            "course_id_type": row["course_id_type"],
            "course_name": normalize_official_text(row["course_name_fa"]),
            "course_name_fa": normalize_official_text(row["course_name_fa"]),
            "course_name_search": normalize_search_key(row["course_name_fa"]),
            "course_name_en": row["course_name_en"],
            "course_type": category,
            "course_category": category,
            "specialization": row.get("specialization"),
            "specialization_fa": normalize_official_text(row["specialization_fa"]) if row.get("specialization_fa") else None,
            "credits": row["credits"],
            "teaching_hours": row.get("teaching_hours"),
            "syllabus_text_fa": normalize_official_text(row["syllabus_text_fa"]),
            "syllabus_source_pages": row["syllabus_source_pages"],
            "pdf_page_start": row["pdf_page_start"],
            "pdf_page_end": row["pdf_page_end"],
            "source_document": source["file"],
            "source_document_sha256": source["sha256"],
            "source_url": source["official_url"],
            "source_license": row["source_license"],
            "source": source["official_url"],
            "observed_at": observed_at,
            "collection_batch": batch,
            "time_granularity": "undated",
            "data_classification": "real",
        })

    rules_source = sources["graduate"]
    rules = []
    masters = payload["masters_program_structure"]
    rules.append({
        "record_type": "program_structure",
        "program_id": "iran_national_computer_engineering_msc",
        "program_name_fa": "برنامهٔ ملی کارشناسی ارشد مهندسی و علم کامپیوتر",
        "degree_level": masters["degree_level"],
        "specialization_model": "eight_tracks",
        "fixed_course_catalog": True,
        "credits_note": payload["masters_structure_note"],
        "interpretation_status": masters["interpretation_status"],
        "total_credits": masters["stated_total_credits"],
        "required_credits": masters["required_credits"],
        "elective_credits": masters["elective_credits"],
        "thesis_credits": masters["thesis_credits"],
        "seminar_credits_stated_separately": masters["seminar_credits_stated_separately"],
        "requirements_source_pdf_pages": [masters["source_pdf_page"]],
        "source_document": rules_source["file"],
        "source_document_sha256": rules_source["sha256"],
        "source_url": rules_source["official_url"],
        "source": rules_source["official_url"],
        "observed_at": observed_at,
        "collection_batch": batch,
        "time_granularity": "undated",
        "data_classification": "real",
    })

    doctoral = payload["doctoral_program"]
    rules.append({
        "record_type": "program_rules",
        "program_id": doctoral["program_id"],
        "program_name_fa": doctoral["program_name_fa"],
        "degree_level": "doctoral",
        "specialization_model": doctoral["specialization_model"],
        "fixed_course_catalog": doctoral["fixed_course_catalog"],
        "course_selection_rule": doctoral["course_selection_rule"],
        "stated_course_selection_reference": doctoral["stated_course_selection_reference"],
        "credits_note": doctoral["credits_note"],
        "total_credits": doctoral["total_credits"],
        "minimum_specialized_courses": doctoral["minimum_specialized_courses"],
        "specialized_course_credits_each": doctoral["specialized_course_credits_each"],
        "maximum_thesis_credits": doctoral["maximum_thesis_credits"],
        "requirements_source_pdf_pages": doctoral["requirements_source_pdf_pages"],
        "source_document": rules_source["file"],
        "source_document_sha256": rules_source["sha256"],
        "source_url": rules_source["official_url"],
        "source": rules_source["official_url"],
        "observed_at": observed_at,
        "collection_batch": batch,
        "time_granularity": "undated",
        "data_classification": "real",
    })

    return payload, courses, rules


def _document_id(document: dict) -> str:
    fields = ("collection_batch", "program_id", "course_id", "record_type")
    raw = "|".join(str(document.get(field, "")) for field in fields)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _targets(batch: str) -> tuple[str, str]:
    token = re.sub(r"[^a-z0-9]+", "", batch.lower())[-12:]
    run = uuid4().hex[:8]
    prefix = f"nexusops_migration_{token}_{run}"
    return (
        f"{prefix}__idx__curriculum_catalog_national_real",
        f"{prefix}__idx__curriculum_program_rules_national_real",
    )


def publish(
    client, payload: dict, courses: list[dict], rules: list[dict], *, replace_existing: bool = False
) -> dict:
    aliases = (COURSE_ALIAS, RULES_ALIAS)
    old_targets = {alias: _existing_alias_targets(client, alias) for alias in aliases}
    if any(old_targets.values()) and not replace_existing:
        raise ValueError(
            "A destination alias already exists; pass --replace-existing to atomically "
            "rebind it while preserving its old physical index."
        )

    course_index, rules_index = _targets(payload["collection_batch"])
    created = []
    try:
        for index, dataset_id in (
            (course_index, "national_curriculum_catalog"),
            (rules_index, "national_curriculum_program_rules"),
        ):
            client.indices.create(index=index, mappings=canonical_mapping(dataset_id))
            created.append(index)

        for index, documents in ((course_index, courses), (rules_index, rules)):
            actions = (
                {"_index": index, "_id": _document_id(document), "_source": document}
                for document in documents
            )
            bulk(client, actions, raise_on_error=True, raise_on_exception=True)
            client.indices.refresh(index=index)
            count = client.count(index=index)["count"]
            if count != len(documents):
                raise RuntimeError(f"Count mismatch for staged index {index}: {count}")

        for index, documents in ((course_index, courses), (rules_index, rules)):
            check = client.count(
                index=index,
                query={"term": {"data_classification": "real"}},
            )["count"]
            if check != len(documents):
                raise RuntimeError(f"Classification check failed for {index}")

        client.indices.update_aliases(actions=build_alias_swap_actions(
            old_targets,
            {COURSE_ALIAS: course_index, RULES_ALIAS: rules_index},
        ))
    except Exception:
        # Keep any staged indexes for inspection; never delete or overwrite data automatically.
        raise

    return {
        "status": "PUBLISHED",
        "course_alias": COURSE_ALIAS,
        "course_index": course_index,
        "course_count": len(courses),
        "program_rules_alias": RULES_ALIAS,
        "program_rules_index": rules_index,
        "program_rules_count": len(rules),
        "collection_batch": payload["collection_batch"],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Create versioned indexes and publish new aliases. Default is read-only dry-run.",
    )
    parser.add_argument(
        "--replace-existing",
        action="store_true",
        help=(
            "Atomically move existing national aliases to new validated indexes. "
            "Old physical indexes are preserved and never deleted."
        ),
    )
    args = parser.parse_args()
    payload, courses, rules = load_and_validate(args.input)

    client = get_elasticsearch_client()
    try:
        existing_targets = {
            name: _existing_alias_targets(client, name)
            for name in (COURSE_ALIAS, RULES_ALIAS)
        }
        aliases = {name: bool(targets) for name, targets in existing_targets.items()}
        if not args.publish:
            print(json.dumps({
                "status": "DRY_RUN_VALIDATED",
                "course_records": len(courses),
                "course_counts_by_level": dict(Counter(r["study_level"] for r in courses)),
                "course_counts_by_track": dict(Counter(r["specialization"] for r in courses if r["study_level"] == "master")),
                "program_rules_records": len(rules),
                "existing_destinations": aliases,
                "existing_alias_targets": existing_targets,
                "replace_existing_requested": args.replace_existing,
                "old_indices_will_be_preserved": True,
                "collection_batch": payload["collection_batch"],
            }, ensure_ascii=False, indent=2))
            if any(aliases.values()) and not args.replace_existing:
                raise SystemExit(
                    "A destination alias already exists; rerun dry-run with --replace-existing "
                    "to review the planned atomic alias migration."
                )
            return

        result = publish(
            client, payload, courses, rules, replace_existing=args.replace_existing
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))
    finally:
        client.close()


if __name__ == "__main__":
    main()
