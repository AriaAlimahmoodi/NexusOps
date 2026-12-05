"""Import an explicitly approved candidate batch of national course-skill evidence.

This importer consumes a reviewed batch manifest rather than regenerating matches.
It stores literal objective/syllabus mentions only; records remain candidates and
are not claims of student proficiency, teaching depth, or labor-market demand.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path
from uuid import uuid4

from elasticsearch.helpers import bulk, scan

from tools.dataset_registry import canonical_mapping
from tools.datasets.alias_migration import build_alias_swap_actions
from tools.runtime.config import get_elasticsearch_client

SOURCE_ALIAS = "curriculum_catalog_national_real"
DESTINATION_ALIAS = "course_skill_evidence_real"
EXPECTED_COURSE_COUNT = 336
EXPECTED_SOURCE_HASHES = {
    "bs-cse.pdf": "4408feb09daf981e6006e1f10f7c690678fc91831c8a80a58361f894892e5a67",
    "grad-cse.pdf": "e890eedc2e85eef33c4a9352a0e01d2cc8340e14df4d87b923cf835c2d0c75bd",
}
REQUIRED_RECORD_FIELDS = {
    "program_id", "course_id", "course_name_fa", "study_level", "specialization",
    "term", "term_status", "skill_id", "skill_name_fa", "source_phrase",
    "matched_literal", "source_url", "source_document", "source_document_sha256",
    "pdf_page_start", "pdf_page_end", "syllabus_source_pages", "evidence_type",
    "review_status", "alignment_status", "taxonomy_version", "source",
    "observed_at", "collection_batch", "time_granularity", "data_classification",
}
_TRANSLATION = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه"})


def _normalize(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).translate(_TRANSLATION)
    value = value.replace("\u200c", " ")
    return re.sub(r"\s+", " ", value).casefold().strip()


def _compact(value: str) -> str:
    return re.sub(r"\s+", "", _normalize(value))


def _source_records(client) -> dict[tuple[str, str], dict]:
    if not client.indices.exists_alias(name=SOURCE_ALIAS):
        raise RuntimeError(f"Required source alias is missing: {SOURCE_ALIAS}")
    records = [
        hit["_source"]
        for hit in scan(
            client,
            index=SOURCE_ALIAS,
            query={"query": {"term": {"record_type": "course_membership"}}},
            _source=[
                "record_type", "program_id", "course_id", "course_name_fa",
                "study_level", "specialization", "specialization_fa", "syllabus_text_fa",
                "source_document", "source_document_sha256", "source_url",
                "pdf_page_start", "pdf_page_end", "syllabus_source_pages",
            ],
        )
    ]
    if len(records) != EXPECTED_COURSE_COUNT:
        raise RuntimeError(
            f"Expected {EXPECTED_COURSE_COUNT} national course records; found {len(records)}."
        )
    by_identity = {}
    for record in records:
        source_name = record.get("source_document")
        if EXPECTED_SOURCE_HASHES.get(source_name) != record.get("source_document_sha256"):
            raise RuntimeError(f"Unexpected source document hash for {record.get('course_id')}.")
        identity = (record.get("program_id"), record.get("course_id"))
        if not all(identity) or identity in by_identity:
            raise RuntimeError(f"Duplicate or missing source course identity: {identity}.")
        by_identity[identity] = record
    return by_identity


def _load_manifest(path: Path, source_courses: dict) -> tuple[list[dict], dict]:
    manifest = json.loads(path.read_text(encoding="utf-8"))
    if manifest.get("format_version") != 1:
        raise RuntimeError("Unsupported review-batch manifest format.")
    if manifest.get("approval_scope") != "approved_for_candidate_evidence_ingestion":
        raise RuntimeError("Manifest does not carry the approved ingestion scope.")
    if manifest.get("source_alias") != SOURCE_ALIAS:
        raise RuntimeError(f"Manifest must use source alias {SOURCE_ALIAS}.")
    if manifest.get("destination_alias") != DESTINATION_ALIAS:
        raise RuntimeError(f"Manifest must use destination alias {DESTINATION_ALIAS}.")
    if manifest.get("source_course_count_expected") != EXPECTED_COURSE_COUNT:
        raise RuntimeError("Manifest has an unexpected source catalog count.")
    if manifest.get("source_pdf_hashes") != EXPECTED_SOURCE_HASHES:
        raise RuntimeError("Manifest source PDF hashes do not match the reviewed catalog.")
    batch = manifest.get("collection_batch")
    taxonomy = manifest.get("taxonomy_version")
    if not batch or not taxonomy:
        raise RuntimeError("Manifest is missing its batch or taxonomy version.")

    records = manifest.get("evidence")
    if not isinstance(records, list) or len(records) != manifest.get("candidate_count"):
        raise RuntimeError("Manifest evidence rows and candidate_count do not agree.")
    allowed_fields = set(canonical_mapping("course_skill_evidence")["properties"])
    identities = set()
    for number, item in enumerate(records, start=1):
        missing = REQUIRED_RECORD_FIELDS - set(item)
        unexpected = set(item) - allowed_fields
        if missing or unexpected:
            raise RuntimeError(
                f"Manifest row {number} has missing fields {sorted(missing)} "
                f"or unsupported fields {sorted(unexpected)}."
            )
        if item["collection_batch"] != batch or item["taxonomy_version"] != taxonomy:
            raise RuntimeError(f"Manifest row {number} has inconsistent batch metadata.")
        if item["data_classification"] != "real":
            raise RuntimeError(f"Manifest row {number} is not classified as real source evidence.")
        if item["review_status"] != "needs_human_review":
            raise RuntimeError(f"Manifest row {number} must remain marked needs_human_review.")
        if item["alignment_status"] != "not_yet_market_aligned":
            raise RuntimeError(f"Manifest row {number} has an unsupported alignment status.")
        if item["evidence_type"] != "objective_or_syllabus_literal_mention":
            raise RuntimeError(f"Manifest row {number} has an unsupported evidence type.")
        if item["term_status"] != "explicit_textual_mention":
            raise RuntimeError(f"Manifest row {number} has an unsupported term status.")
        if item["time_granularity"] != "undated":
            raise RuntimeError(f"Manifest row {number} must be undated.")
        identity = (item["program_id"], item["course_id"], item["skill_id"])
        if identity in identities:
            raise RuntimeError(f"Duplicate candidate identity in manifest: {identity}.")
        identities.add(identity)

        course = source_courses.get((item["program_id"], item["course_id"]))
        if course is None:
            raise RuntimeError(f"Manifest row {number} does not match a source course.")
        if item["source_document"] != course.get("source_document"):
            raise RuntimeError(f"Manifest row {number} source document differs from catalog.")
        if item["source_document_sha256"] != course.get("source_document_sha256"):
            raise RuntimeError(f"Manifest row {number} source hash differs from catalog.")
        if item["source_url"] != course.get("source_url") or item["source"] != course.get("source_url"):
            raise RuntimeError(f"Manifest row {number} source URL differs from catalog.")
        syllabus = _compact(course.get("syllabus_text_fa") or "")
        literal = _compact(item["matched_literal"])
        if not literal or literal not in syllabus:
            raise RuntimeError(f"Manifest row {number} literal is absent from source syllabus.")
        if literal not in _compact(item["source_phrase"]):
            raise RuntimeError(f"Manifest row {number} phrase lacks the matched literal.")
        if item["pdf_page_start"] != course.get("pdf_page_start") or item["pdf_page_end"] != course.get("pdf_page_end"):
            raise RuntimeError(f"Manifest row {number} page range differs from catalog.")
    return records, manifest


def _existing(client) -> tuple[list[str], list[tuple[str, dict]]]:
    if client.indices.exists_alias(name=DESTINATION_ALIAS):
        targets = sorted(client.indices.get_alias(name=DESTINATION_ALIAS))
    elif client.indices.exists(index=DESTINATION_ALIAS):
        raise RuntimeError(f"{DESTINATION_ALIAS} exists as a concrete index; refusing migration.")
    else:
        targets = []
    docs = []
    allowed_fields = set(canonical_mapping("course_skill_evidence")["properties"])
    if targets:
        for hit in scan(client, index=DESTINATION_ALIAS, query={"query": {"match_all": {}}}):
            source = hit["_source"]
            unexpected = set(source) - allowed_fields
            if unexpected:
                raise RuntimeError(
                    "Existing evidence has fields absent from strict mapping: "
                    f"{sorted(unexpected)}; preserve and inspect before migration."
                )
            docs.append((hit["_id"], source))
    return targets, docs


def _publish(client, records: list[dict], old_docs: list[tuple[str, dict]], targets: list[str], batch: str) -> dict:
    index = f"nexusops_migration_nce_skill_v3_{uuid4().hex[:8]}__idx__{DESTINATION_ALIAS}"
    client.indices.create(index=index, mappings=canonical_mapping("course_skill_evidence"))
    actions = []
    used_ids = set()
    for doc_id, source in old_docs:
        if doc_id in used_ids:
            raise RuntimeError(f"Duplicate existing Elasticsearch document ID: {doc_id}")
        used_ids.add(doc_id)
        actions.append({"_index": index, "_id": doc_id, "_source": source})
    for item in records:
        identity = "|".join((item["program_id"], item["course_id"], item["skill_id"]))
        doc_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        if doc_id in used_ids:
            raise RuntimeError(f"Candidate duplicates an existing evidence record: {identity}")
        used_ids.add(doc_id)
        actions.append({"_index": index, "_id": doc_id, "_source": item})
    bulk(client, actions, raise_on_error=True, raise_on_exception=True)
    client.indices.refresh(index=index)
    expected = len(old_docs) + len(records)
    count = client.count(index=index)["count"]
    real_count = client.count(index=index, query={"term": {"data_classification": "real"}})["count"]
    phrase_count = client.count(index=index, query={"exists": {"field": "source_phrase"}})["count"]
    batch_count = client.count(index=index, query={"term": {"collection_batch": batch}})["count"]
    if count != expected or real_count != count or phrase_count != count or batch_count != len(records):
        raise RuntimeError(
            f"Staged index validation failed: total={count}/{expected}, real={real_count}, "
            f"source_phrase={phrase_count}, batch={batch_count}/{len(records)}."
        )
    client.indices.update_aliases(actions=build_alias_swap_actions(
        {DESTINATION_ALIAS: targets}, {DESTINATION_ALIAS: index},
    ))
    return {
        "status": "PUBLISHED",
        "alias": DESTINATION_ALIAS,
        "index": index,
        "document_count": count,
        "new_batch_count": len(records),
        "retained_existing_document_count": len(old_docs),
        "preserved_old_indices": targets,
        "collection_batch": batch,
        "review_status": "needs_human_review",
        "alignment_status": "not_yet_market_aligned",
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--input",
        default="data/staging/national-course-skill-evidence-v3-approved-batch.json",
        help="Path to the approved candidate-batch manifest.",
    )
    parser.add_argument("--publish", action="store_true", help="Publish; otherwise run read-only validation.")
    parser.add_argument(
        "--replace-existing", action="store_true",
        help="Atomically move the alias while preserving previous physical indices.",
    )
    args = parser.parse_args()

    client = get_elasticsearch_client()
    try:
        source_courses = _source_records(client)
        records, manifest = _load_manifest(Path(args.input), source_courses)
        targets, old_docs = _existing(client)
        existing_identity = {
            (doc.get("program_id"), doc.get("course_id"), doc.get("skill_id"))
            for _, doc in old_docs
        }
        duplicates = [
            (doc["program_id"], doc["course_id"], doc["skill_id"])
            for doc in records
            if (doc["program_id"], doc["course_id"], doc["skill_id"]) in existing_identity
        ]
        if duplicates:
            raise RuntimeError(f"Batch contains already-published identities: {duplicates[:10]}.")

        by_skill = Counter(doc["skill_id"] for doc in records)
        report = {
            "status": "DRY_RUN_VALIDATED",
            "source_alias": SOURCE_ALIAS,
            "source_course_count": len(source_courses),
            "destination_alias": DESTINATION_ALIAS,
            "candidate_count": len(records),
            "candidate_counts_by_skill": dict(sorted(by_skill.items())),
            "existing_alias_targets": targets,
            "existing_document_count": len(old_docs),
            "expected_total_after_publish": len(old_docs) + len(records),
            "old_indices_will_be_preserved": True,
            "collection_batch": manifest["collection_batch"],
            "review_status": "needs_human_review",
            "alignment_status": "not_yet_market_aligned",
            "user_approval_scope": manifest["approval_scope"],
        }
        if not args.publish:
            print(json.dumps(report, ensure_ascii=False, indent=2))
            if targets and not args.replace_existing:
                raise SystemExit(
                    f"{DESTINATION_ALIAS} exists; add --replace-existing after reviewing this dry-run."
                )
            return
        if targets and not args.replace_existing:
            raise RuntimeError(f"{DESTINATION_ALIAS} exists; use --replace-existing after dry-run.")
        print(json.dumps(
            _publish(client, records, old_docs, targets, manifest["collection_batch"]),
            ensure_ascii=False,
            indent=2,
        ))
    finally:
        client.close()


if __name__ == "__main__":
    main()
