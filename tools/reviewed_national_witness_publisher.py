"""Publish an exact reviewed national witness batch through a staged alias swap.

The input manifest is a reviewer-approved set of positive syllabus mentions and
skill-specific reviewed absences. Existing documents, IDs, bodies, and mapping
are copied unchanged. The live alias is promoted only after exact staged
readback and drift checks.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
from uuid import uuid4

from elasticsearch.helpers import scan, bulk

ALIAS = "course_skill_evidence_real"
CATALOG = "curriculum_catalog_national_real"
PDF_HASHES = {
    "bs-cse.pdf": "4408feb09daf981e6006e1f10f7c690678fc91831c8a80a58361f894892e5a67",
    "grad-cse.pdf": "e890eedc2e85eef33c4a9352a0e01d2cc8340e14df4d87b923cf835c2d0c75bd",
}


def _body(response):
    return getattr(response, "body", response)


def _require(ok, message):
    if not ok:
        raise RuntimeError(message)


def _alias_state(client, name):
    targets = _body(client.indices.get_alias(name=name))
    _require(len(targets) == 1, f"{name} must resolve to one backing index")
    index, metadata = next(iter(targets.items()))
    options = dict(metadata.get("aliases", {}).get(name) or {})
    _require(not options or options == {"is_write_index": False},
             f"Unexpected alias options on {name}")
    return index, options


def _snapshot(client, index):
    docs = {}
    for hit in scan(client, index=index, allow_partial_search_results=False,
                    query={"query": {"match_all": {}}, "seq_no_primary_term": True,
                           "stored_fields": ["_routing"], "_source": True}, size=250):
        _require(hit["_id"] not in docs, "Duplicate ID in source snapshot")
        _require(not (hit.get("_routing") or hit.get("fields", {}).get("_routing")),
                 "Custom-routed source documents are unsupported")
        docs[hit["_id"]] = {
            "version": (hit["_index"], hit["_id"], hit.get("_seq_no"), hit.get("_primary_term")),
            "source": hit["_source"],
        }
    return docs


def _records(client, manifest, observed_at, batch):
    _require(manifest.get("source_pdf_hashes") == PDF_HASHES, "Manifest source PDF hashes differ")
    courses = list(scan(client, index=CATALOG, allow_partial_search_results=False,
                        query={"query": {"term": {"record_type": "course_membership"}},
                               "_source": ["program_id", "course_id", "course_name_fa", "study_level",
                                           "specialization", "specialization_fa", "syllabus_text_fa",
                                           "source_document", "source_document_sha256", "source_url",
                                           "syllabus_source_pages"]}, size=250))
    _require(len(courses) == manifest["source_course_count"], "National catalog count drifted")
    by_key = {}
    for hit in courses:
        row = hit["_source"]
        key = (row.get("program_id"), row.get("course_id"))
        _require(all(key) and key not in by_key, "National catalog keys are missing or duplicated")
        _require(PDF_HASHES.get(row.get("source_document")) == row.get("source_document_sha256"),
                 f"Unexpected source hash for {key}")
        by_key[key] = row

    evidence_snapshot = _snapshot(client, ALIAS)
    current_by_key = Counter((r["source"].get("program_id"), r["source"].get("course_id"),
                              r["source"].get("skill_id")) for r in evidence_snapshot.values())
    versions, names = {}, {}
    for entry in evidence_snapshot.values():
        row = entry["source"]
        skill = row.get("skill_id")
        if row.get("taxonomy_version"):
            versions.setdefault(skill, set()).add(row["taxonomy_version"])
        if row.get("skill_name_fa"):
            names.setdefault(skill, set()).add(row["skill_name_fa"])

    decisions = manifest.get("decisions")
    _require(isinstance(decisions, list) and decisions, "Manifest has no reviewed decisions")
    _require(len(decisions) == manifest.get("expected_new_count"), "Manifest decision count differs")
    keys, docs = set(), []
    allowed_dispositions = {"explicit_textual_mention", "reviewed_absent"}
    for number, item in enumerate(decisions, 1):
        key = (item.get("program_id"), item.get("course_id"), item.get("skill_id"))
        _require(all(key) and key not in keys, f"Duplicate or invalid decision key at row {number}")
        keys.add(key)
        _require(item.get("disposition") in allowed_dispositions, f"Unsupported disposition at row {number}")
        _require(current_by_key[key] == 0, f"Evidence key already exists: {key}")
        course = by_key.get(key[:2])
        if course is None:
            raise RuntimeError(f"Course key is not in the live national catalog: {key[:2]}")
        source = item.get("source_document")
        _require(source == course.get("source_document")
                 and item.get("source_document_sha256") == course.get("source_document_sha256"),
                 f"Source identity drifted for {key[:2]}")
        pages = item.get("source_pages")
        _require(isinstance(pages, list) and pages and set(pages) <= set(course.get("syllabus_source_pages") or []),
                 f"Citation pages do not belong to {key[:2]}")
        _require(bool(item.get("review_rationale")), f"Missing review rationale at row {number}")
        syllabus = re.sub(r"\s+", " ", course.get("syllabus_text_fa") or "")
        disposition = item["disposition"]
        if disposition == "explicit_textual_mention":
            phrase = re.sub(r"\s+", " ", item.get("source_phrase") or "").strip()
            literal = re.sub(r"\s+", " ", item.get("matched_literal") or "").strip()
            _require(phrase and literal and literal in phrase and phrase in syllabus,
                     f"Exact positive phrase is not present in the live syllabus for {key[:2]}")
        else:
            _require(not item.get("matched_literal"), "An absence decision cannot claim a matched literal")
            phrase = ("Reviewed absence: " + item["review_rationale"]).strip()
        taxonomy = item.get("taxonomy_version")
        _require(taxonomy and versions.get(key[2]) == {taxonomy},
                 f"Taxonomy version is not traceable to existing {key[2]} evidence")
        _require(item.get("skill_name_fa") and names.get(key[2]) == {item["skill_name_fa"]},
                 f"Skill label is not traceable to existing {key[2]} evidence")
        page_start, page_end = (min(pages), max(pages))
        docs.append({
            "program_id": key[0], "course_id": key[1], "skill_id": key[2],
            "course_name_fa": course.get("course_name_fa"),
            "study_level": course.get("study_level"),
            "specialization": course.get("specialization") or course.get("specialization_fa"),
            "term": item.get("term") or key[2], "term_status": disposition,
            "skill_name_fa": item["skill_name_fa"], "source_phrase": phrase,
            "matched_literal": item.get("matched_literal") or "",
            "source_url": course.get("source_url"), "source_document": source,
            "source_document_sha256": course.get("source_document_sha256"),
            "pdf_page_start": page_start, "pdf_page_end": page_end,
            "syllabus_source_pages": pages,
            "evidence_type": ("objective_or_syllabus_literal_mention" if disposition == "explicit_textual_mention"
                              else "reviewed_syllabus_absence"),
            "review_status": "approved", "alignment_status": "not_yet_market_aligned",
            "taxonomy_version": taxonomy, "source": f"Iranian national curriculum | {source}",
            "observed_at": observed_at, "collection_batch": batch,
            "time_granularity": "undated", "data_classification": "real",
        })
    return evidence_snapshot, courses, by_key, docs


def publish_reviewed_batch(client, manifest, *, observed_at, collection_batch):
    from datetime import datetime

    _require(datetime.fromisoformat(observed_at).tzinfo is not None, "observed_at must include a timezone")
    _require(collection_batch == manifest.get("collection_batch") and collection_batch,
             "Approval batch does not match manifest")
    _require(manifest.get("source_alias") == CATALOG and manifest.get("target_alias") == ALIAS,
             "Manifest aliases differ from the approved national evidence path")
    old_index, alias_options = _alias_state(client, ALIAS)
    _require(old_index == manifest.get("active_index"), "Evidence alias target drifted")
    catalog_state = _alias_state(client, CATALOG)
    evidence_mapping = _body(client.indices.get_mapping(index=ALIAS))[old_index]["mappings"]
    catalog_before, courses, catalog_by_key, records = _records(client, manifest, observed_at, collection_batch)
    _require(len(catalog_before) == manifest["baseline_count"], "Evidence baseline count drifted")
    allowed_fields = set(evidence_mapping.get("properties", {}))
    for row in records:
        extra = set(row) - allowed_fields
        _require(not extra, f"Evidence record has unmapped fields: {sorted(extra)}")
        _require(row.get("program_id", "").startswith("iran_national_computer_engineering_"),
                 "Only verified Iranian national curriculum program keys are allowed")

    originals = {doc_id: entry["source"] for doc_id, entry in catalog_before.items()}
    previous_source_snapshot = _snapshot(client, CATALOG)
    _require(len(previous_source_snapshot) == manifest["source_course_count"], "Catalog snapshot count drifted")
    expected = deepcopy(originals)
    used = set(expected)
    additions = {}
    for row in records:
        key = (row["program_id"], row["course_id"], row["skill_id"])
        doc_id = hashlib.sha256("|".join(key).encode("utf-8")).hexdigest()
        _require(doc_id not in used, f"Deterministic evidence ID conflict for {key}")
        used.add(doc_id)
        additions[doc_id] = row
        expected[doc_id] = row

    staging = f"{ALIAS}__v_{uuid4().hex[:16]}"
    _require(_body(client.indices.create(index=staging, mappings=evidence_mapping)).get("acknowledged"),
             "Staging index creation failed")
    actions = [{"_op_type": "create", "_index": staging, "_id": doc_id, "_source": source}
               for doc_id, source in originals.items()]
    actions.extend({"_op_type": "create", "_index": staging, "_id": doc_id, "_source": source}
                   for doc_id, source in additions.items())
    for start in range(0, len(actions), 250):
        ok, errors = bulk(client, actions[start:start + 250], raise_on_error=False,
                          raise_on_exception=False, refresh=False)
        _require(not errors and ok == len(actions[start:start + 250]), "Staging write failed")
    client.indices.refresh(index=staging)
    staged = _snapshot(client, staging)
    _require({k: v["source"] for k, v in staged.items()} == expected,
             "Staged readback differs from exact expected evidence documents")
    _require(_body(client.indices.get_mapping(index=staging))[staging]["mappings"] == evidence_mapping,
             "Staged mapping differs from the active mapping")
    _require(_alias_state(client, ALIAS) == (old_index, alias_options), "Evidence alias drifted during staging")
    _require(_alias_state(client, CATALOG) == catalog_state
             and _snapshot(client, CATALOG) == previous_source_snapshot,
             "National catalog changed during staging")
    _require(_snapshot(client, ALIAS) == catalog_before, "Active evidence source changed during staging")

    result = _body(client.indices.update_aliases(actions=[
        {"remove": {"index": old_index, "alias": ALIAS, "must_exist": True}},
        {"add": {"index": staging, "alias": ALIAS, **alias_options}},
    ]))
    _require(result.get("acknowledged") and not result.get("errors"),
             "Promotion response is ambiguous; inspect live alias before retrying")
    _require(_alias_state(client, ALIAS) == (staging, alias_options), "Promoted alias readback differs")
    _require(len(_snapshot(client, staging)) == len(expected), "Promoted record count differs")
    return {"alias": ALIAS, "previous_index": old_index, "new_index": staging,
            "alias_options": alias_options, "before_count": len(originals),
            "after_count": len(expected), "added_count": len(records),
            "positive_count": sum(r["term_status"] == "explicit_textual_mention" for r in records),
            "reviewed_absence_count": sum(r["term_status"] == "reviewed_absent" for r in records),
            "collection_batch": collection_batch}


def validate_reviewed_batch(client, manifest, *, observed_at, collection_batch):
    """Read-only preflight for a manifest; it never creates an index or writes."""
    from datetime import datetime

    _require(datetime.fromisoformat(observed_at).tzinfo is not None, "observed_at must include a timezone")
    _require(collection_batch == manifest.get("collection_batch") and collection_batch,
             "Approval batch does not match manifest")
    _require(manifest.get("source_alias") == CATALOG and manifest.get("target_alias") == ALIAS,
             "Manifest aliases differ from the approved national evidence path")
    old_index, alias_options = _alias_state(client, ALIAS)
    _require(old_index == manifest.get("active_index"), "Evidence alias target drifted")
    catalog_state = _alias_state(client, CATALOG)
    mapping = _body(client.indices.get_mapping(index=ALIAS))[old_index]["mappings"]
    snapshot, _, _, records = _records(client, manifest, observed_at, collection_batch)
    _require(len(snapshot) == manifest["baseline_count"], "Evidence baseline count drifted")
    properties = set(mapping.get("properties", {}))
    for row in records:
        _require(not (set(row) - properties), "Manifest row includes unmapped fields")
        _require(row.get("program_id", "").startswith("iran_national_computer_engineering_"),
                 "Only verified Iranian national curriculum program keys are allowed")
    counts = Counter(row["term_status"] for row in records)
    return {"status": "READY", "write_performed": False, "alias": ALIAS,
            "active_index": old_index, "alias_options": alias_options,
            "catalog_index": catalog_state[0], "baseline_count": len(snapshot),
            "planned_count": len(records), "positive_count": counts["explicit_textual_mention"],
            "reviewed_absence_count": counts["reviewed_absent"],
            "manifest_batch": collection_batch}


def main():
    import argparse
    from config import get_elasticsearch_client

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--sha256", required=True)
    parser.add_argument("--observed-at", required=True)
    parser.add_argument("--collection-batch", required=True)
    parser.add_argument("--dry-run", action="store_true", help="Validate without creating or changing an index")
    args = parser.parse_args()
    raw = args.manifest.read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == args.sha256, "Manifest SHA-256 mismatch")
    with get_elasticsearch_client() as client:
        operation = validate_reviewed_batch if args.dry_run else publish_reviewed_batch
        print(json.dumps(operation(client, json.loads(raw), observed_at=args.observed_at,
                                   collection_batch=args.collection_batch), sort_keys=True))


if __name__ == "__main__":
    main()
