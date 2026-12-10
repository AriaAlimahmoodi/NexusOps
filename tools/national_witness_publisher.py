"""Stage the reviewed SCI-107 addition and CSE-331 citation correction."""

from collections import Counter
from copy import deepcopy
from datetime import datetime
import hashlib
import json
from pathlib import Path
from uuid import uuid4

from elasticsearch.helpers import scan

from tools.atomic_data_publisher import _PUBLISH_LOCK, _body, _flush_actions
from tools.retained_sources import validate_record

ALIAS = "course_skill_evidence_real"
CATALOG = "curriculum_catalog_national_real"
PROGRAM = "iran_national_computer_engineering_bsc"
ADD = (PROGRAM, "SCI-107", "oscilloscope_operation")
CORRECT = (PROGRAM, "CSE-331", "unity")
CORRECT_ID = "4b0573bac2ecd2dbbe8703d64bbd5e6b974700911beb732dc2a5870a748ea882"
ADD_ID = "::".join(ADD)
FIELDS = ("program_id", "course_id", "skill_id")
CITATION_FIELDS = {"source_phrase", "matched_literal", "pdf_page_start", "pdf_page_end",
                   "syllabus_source_pages"}
BASELINE, AFTER = 853, 854
COVERAGE_BEFORE, COVERAGE_AFTER = 317, 318


def _require(condition, message):
    if not condition:
        raise RuntimeError(message)


def _key(source):
    return tuple(source.get(field) for field in FIELDS)


def _version(hit):
    return {field: hit[field] for field in ("_index", "_id", "_seq_no", "_primary_term")}


def _alias_state(client, alias):
    targets = _body(client.indices.get_alias(name=alias))
    _require(len(targets) == 1, f"{alias} must resolve to one backing index.")
    index, metadata = next(iter(targets.items()))
    options = metadata["aliases"][alias]
    _require(not options or (set(options) == {"is_write_index"}
                             and options["is_write_index"] is False),
             f"{alias} has unexpected options.")
    return index, dict(options)


def _snapshot(client, index, expected):
    docs = {}
    for hit in scan(client, index=index,
                    query={"query": {"match_all": {}}, "seq_no_primary_term": True,
                           "stored_fields": ["_routing"], "_source": True},
                    size=200, allow_partial_search_results=False):
        _require(hit["_id"] not in docs, "Duplicate physical ID in snapshot.")
        _require(not (hit.get("_routing") or hit.get("fields", {}).get("_routing")),
                 "Custom-routed records require a routing-aware publisher.")
        docs[hit["_id"]] = (_version(hit), hit["_source"])
        _require(len(docs) <= expected, "Snapshot exceeds the approved count.")
    _require(len(docs) == expected, "Snapshot count differs from the approved count.")
    return docs


def _same_json(left, right):
    return json.dumps(left, sort_keys=True) == json.dumps(right, sort_keys=True)


def _sources(snapshot):
    return {doc_id: source for doc_id, (_, source) in snapshot.items()}


def _coverage(records, catalog):
    return len({_key(source)[:2] for source in records.values()} & catalog.keys())


def _normalized_text(value):
    return " ".join(value.split())


def _plan(manifest, collection_batch, observed_at):
    _require(manifest["target_alias"] == ALIAS
             and manifest["baseline_count"] == BASELINE
             and manifest["expected_after_approved_addition_and_correction"] == AFTER,
             "Unexpected destination or document counts.")
    _require(manifest["expected_course_pairs"] == {
        "before": COVERAGE_BEFORE, "after": COVERAGE_AFTER, "national_catalog_total": 336,
    }, "Unexpected national course coverage baseline.")
    addition = manifest["addition"]
    _require(_key(addition["key"]) == ADD and addition["proposed_id"] == ADD_ID
             and addition["current_values"] is None, "Unexpected addition.")
    correction, = manifest["corrections"]
    _require(_key(correction["key"]) == CORRECT and correction["identity"]["_id"] == CORRECT_ID,
             "Unexpected correction.")
    patch = correction["proposed_values"]
    _require(set(patch) == set(correction["current_values"]) == CITATION_FIELDS
             and patch["pdf_page_start"] == patch["pdf_page_end"] == 191
             and patch["syllabus_source_pages"] == [191]
             and patch["matched_literal"] in patch["source_phrase"], "Unexpected citation patch.")
    source = dict(addition["proposed_values"])
    _require(_key(source) == ADD and source["data_classification"] == "real"
             and source["source_document"] == "bs-cse.pdf"
             and source["pdf_page_start"] == source["pdf_page_end"] == 38
             and source["syllabus_source_pages"] == [38]
             and "با توجه به امکانات موجود" in addition["scope_constraint"], "Unexpected lab evidence.")
    _require(bool(collection_batch.strip()) and datetime.fromisoformat(observed_at).tzinfo is not None,
             "Approval batch and timezone-aware observation time are required.")
    # These are separate exact quotations from the same PDF page.
    source.update(source_phrase=f'{addition["scope_constraint"]} […] {source["source_phrase"]}',
                  collection_batch=collection_batch, observed_at=observed_at, review_status="approved",
                  time_granularity="document", source="Iranian national curriculum | bs-cse.pdf")
    validate_record(source)
    return addition, correction, source


def publish_national_witness_manifest(client, manifest, *, collection_batch, observed_at):
    """Apply one separately approved manifest using an ID-preserving staged snapshot.

    Run with exclusive coordination of other writers to this alias. Existing
    Elasticsearch aliases support atomic compare of the old target on removal;
    direct writes to the old index are checked again immediately before promotion.
    """
    addition, correction, new_source = _plan(manifest, collection_batch, observed_at)
    previous = manifest["active_index"]
    with _PUBLISH_LOCK:
        alias_state = _alias_state(client, ALIAS)
        _require(alias_state[0] == previous, "Active evidence alias drifted.")
        mapping = _body(client.indices.get_mapping(index=previous))[previous]["mappings"]
        before = _snapshot(client, previous, BASELINE)
        originals = _sources(before)
        counts = Counter(map(_key, originals.values()))
        _require(counts[ADD] == 0 and ADD_ID not in originals, "Proposed witness already exists.")
        _require(counts[CORRECT] == 1 and CORRECT_ID in before, "Correction key is missing or duplicated.")
        version, source = before[CORRECT_ID]
        _require(version == correction["identity"] and _key(source) == CORRECT
                 and all(source.get(k) == v for k, v in correction["current_values"].items()),
                 "Current correction document drifted.")

        catalog_state = _alias_state(client, CATALOG)
        catalog_index = catalog_state[0]
        catalog = _snapshot(client, catalog_index, 336)
        catalog_keys = Counter(_key(s)[:2] for _, s in catalog.values())
        _require(all(n == 1 for n in catalog_keys.values()), "Duplicate catalog key.")
        catalog_version, lab = catalog[addition["catalog_identity"]["_id"]]
        _require(catalog_version == addition["catalog_identity"] and _key(lab)[:2] == ADD[:2],
                 "SCI-107 course source drifted.")
        _, workshop = next((v, s) for v, s in catalog.values() if _key(s)[:2] == CORRECT[:2])
        for record, phrase, page in (
            (lab, addition["proposed_values"]["source_phrase"], 38),
            (lab, addition["scope_constraint"], 38),
            (workshop, correction["proposed_values"]["source_phrase"], 191),
        ):
            _require(record["source_document"] == "bs-cse.pdf"
                     and record["source_document_sha256"] == new_source["source_document_sha256"]
                     and page in record["syllabus_source_pages"]
                     and _normalized_text(phrase) in _normalized_text(record["syllabus_text_fa"]),
                     "Source phrase or page is unavailable in the verified national syllabus.")
        _require(_coverage(originals, catalog_keys) == COVERAGE_BEFORE, "Coverage baseline drifted.")
        expected = deepcopy(originals)
        expected[ADD_ID] = new_source
        expected[CORRECT_ID].update(correction["proposed_values"])
        _require(_coverage(expected, catalog_keys) == COVERAGE_AFTER, "Unexpected staged coverage.")

        staging = f"{ALIAS}__v_{uuid4().hex[:16]}"
        _require(_body(client.indices.create(index=staging, mappings=mapping))["acknowledged"],
                 "Staging index creation was not acknowledged.")
        actions = []
        for doc_id, body in originals.items():
            actions.append({"_index": staging, "_id": doc_id, "_op_type": "create", "_source": body})
            if len(actions) == 200:
                _flush_actions(client, actions)
                actions = []
        _flush_actions(client, actions)
        client.create(index=staging, id=ADD_ID, document=new_source)
        client.update(index=staging, id=CORRECT_ID, doc=correction["proposed_values"])
        client.indices.refresh(index=staging)
        actual = _sources(_snapshot(client, staging, AFTER))
        _require(_same_json(actual, expected) and _coverage(actual, catalog_keys) == COVERAGE_AFTER,
                 "Staged readback mismatch.")
        _require(_body(client.indices.get_mapping(index=previous))[previous]["mappings"] == mapping
                 and _same_json(_snapshot(client, previous, BASELINE), before),
                 "Active evidence source changed during staging.")
        _require(_alias_state(client, CATALOG) == catalog_state
                 and _same_json(_snapshot(client, catalog_index, 336), catalog),
                 "National catalog changed during staging.")
        _require(_alias_state(client, ALIAS) == alias_state, "Active evidence alias or options drifted.")
        result = _body(client.indices.update_aliases(actions=[
            {"remove": {"index": previous, "alias": ALIAS, "must_exist": True}},
            {"add": {"index": staging, "alias": ALIAS, **alias_state[1]}},
        ]))
        _require(result.get("acknowledged") and not result.get("errors"),
                 "Alias promotion response was ambiguous; inspect the alias before retrying.")
        _require(_alias_state(client, ALIAS) == (staging, alias_state[1]), "Promoted alias readback differs.")
        return {"alias": ALIAS, "previous_index": previous, "index": staging,
                "documents": AFTER, "covered_national_courses": COVERAGE_AFTER}


def main():
    from argparse import ArgumentParser

    from config import get_elasticsearch_client

    parser = ArgumentParser(description=__doc__)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--approved-sha256", required=True)
    parser.add_argument("--collection-batch", required=True)
    parser.add_argument("--observed-at", required=True)
    args = parser.parse_args()
    raw = args.manifest.read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == args.approved_sha256,
             "Manifest digest does not match approval.")
    with get_elasticsearch_client() as client:
        print(json.dumps(publish_national_witness_manifest(
            client, json.loads(raw), collection_batch=args.collection_batch,
            observed_at=args.observed_at,
        )))


if __name__ == "__main__":
    main()
