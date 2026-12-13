"""Review and publish the dedicated Iran CE synthetic postings dataset."""

import hashlib
import json
from datetime import datetime, timezone
from uuid import uuid4
from itertools import islice

from tools.atomic_data_publisher import _current_alias_target, _flush_actions
from tools.computational_engine.skill_ids import canonical
from tools.dataset_registry import canonical_mapping
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

SCHEMA = "synthetic-job-postings-v1"
DATE_FIELDS = ("observed_at", "published_at", "valid_from", "valid_until")


def _timestamp(value):
    # Date-only CSV values represent calendar dates at UTC midnight.
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None and len(value) != 10:
        raise ValueError("timestamps with a time must include a timezone")
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed


def _labels(value):
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, list) or any(
        not isinstance(label, str) or not canonical(label) for label in value
    ):
        raise ValueError("skill fields must be JSON arrays of nonblank strings")
    return value


def review_postings(draft, dataset_id, title):
    if dataset_id != IRAN_CE_POSTINGS_ID:
        raise ValueError(f"Synthetic postings must use dataset ID {IRAN_CE_POSTINGS_ID}.")
    if not title.strip():
        raise ValueError("A dataset title is required.")
    fields = set(canonical_mapping(IRAN_CE_POSTINGS_ID)["properties"])
    records = list(validated_postings(draft["rows"], fields))
    return {"schema": SCHEMA, "classification": "synthetic", "title": title.strip(),
            "row_count": len(records), "data": {"source": draft["source"],
            "mapping": {field: field for field in sorted(fields)}, "records": records}}


def validated_postings(rows, fields):
    import sqlite3

    seen = sqlite3.connect("")
    seen.execute("CREATE TABLE posting_ids (posting_id TEXT PRIMARY KEY)")
    try:
        for number, row in enumerate(rows, 1):
            try:
                if set(row) != fields:
                    raise ValueError("expected exactly the 18 synthetic posting fields")
                for field in fields - {"skills", "raw_skill_labels", "skill_count"}:
                    if not isinstance(row[field], str) or not row[field].strip():
                        raise ValueError(f"{field} must be a nonblank string")
                if row["data_classification"] != "synthetic":
                    raise ValueError("data_classification must be synthetic")
                posting_id = row["posting_id"].strip()
                try:
                    seen.execute("INSERT INTO posting_ids VALUES (?)", (posting_id,))
                except sqlite3.IntegrityError:
                    raise ValueError("duplicate posting_id") from None
                dates = {key: _timestamp(row[key]) for key in DATE_FIELDS}
                if not dates["published_at"] <= dates["valid_from"] < dates["valid_until"]:
                    raise ValueError("expected published_at <= valid_from < valid_until")
                if row["activation_month"] != dates["valid_from"].strftime("%Y-%m"):
                    raise ValueError("activation_month must match valid_from")
                supplied_count = row["skill_count"]
                if (isinstance(supplied_count, bool)
                        or not isinstance(supplied_count, (int, str))
                        or not str(supplied_count).isdigit()):
                    raise ValueError("skill_count must be a nonnegative integer")
                labels = _labels(row["raw_skill_labels"])
                skills = list(dict.fromkeys(map(canonical, _labels(row["skills"]))))
                yield {**row, "posting_id": posting_id, "raw_skill_labels": labels,
                       "skills": skills, "skill_count": len(skills)}
            except ValueError as exc:
                raise ValueError(f"Posting row {number}: {exc}") from exc
    finally:
        seen.close()
def _batches(records):
    records = iter(records)
    while batch := list(islice(records, 200)):
        yield batch


def _posting_alias_target(client, alias):
    if not client.indices.exists_alias(name=alias):
        return _current_alias_target(client, alias)
    aliases = client.indices.get_alias(name=alias)
    if len(aliases) != 1:
        raise RuntimeError("The dedicated alias must have exactly one backing index.")
    index, metadata = next(iter(aliases.items()))
    if metadata["aliases"][alias] not in ({}, {"is_write_index": True}):
        raise RuntimeError("Unexpected dedicated alias filters or routing.")
    return index


def publish_postings(client, dataset_id, document, *, on_candidate_ready=None):
    """Replace only the dedicated alias after exact staging readback."""
    if dataset_id != IRAN_CE_POSTINGS_ID or document["schema"] != SCHEMA:
        raise ValueError("Unexpected posting publication target or schema.")
    previous = _posting_alias_target(client, dataset_id)
    staging = f"{dataset_id}__v_{uuid4().hex[:16]}"
    mapping = canonical_mapping(dataset_id)
    if not client.indices.create(index=staging, mappings=mapping)["acknowledged"]:
        raise RuntimeError("Staging index creation was not acknowledged.")
    data = document["data"]
    def records():
        return data["stage"].records() if "stage" in data else iter(data["records"])

    indexed = 0
    for batch in _batches(records()):
        indexed += len(batch)
        _flush_actions(client, [{"_index": staging, "_op_type": "create",
                                 "_id": _document_id(row), "_source": row} for row in batch])
    client.indices.refresh(index=staging)
    if indexed != document["row_count"] or client.count(index=staging)["count"] != indexed:
        raise RuntimeError("Staging count differs from the reviewed dataset.")
    for batch in _batches(records()):
        expected = {_document_id(row): row for row in batch}
        hits = client.mget(index=staging, ids=list(expected))["docs"]
        if (len(hits) != len(expected) or any(not hit.get("found") for hit in hits)
                or {hit["_id"]: hit["_source"] for hit in hits} != expected):
            raise RuntimeError("Staging readback differs from the reviewed dataset.")
    if _posting_alias_target(client, dataset_id) != previous:
        raise RuntimeError("The dedicated alias changed during staging.")
    if on_candidate_ready is not None:
        on_candidate_ready({
            "dataset_id": dataset_id, "alias": dataset_id,
            "previous_index": previous, "candidate_index": staging,
            "expected_count": indexed, "incoming_count": indexed,
        })
    actions = []
    if previous:
        actions.append({"remove": {"index": previous, "alias": dataset_id, "must_exist": True}})
    actions.append({"add": {"index": staging, "alias": dataset_id, "is_write_index": True}})
    if not client.indices.update_aliases(actions=actions)["acknowledged"]:
        raise RuntimeError("Dedicated alias promotion was not acknowledged.")


def _document_id(row):
    identity = json.dumps([row["collection_batch"], row["posting_id"]], ensure_ascii=False)
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def answer_selected(client, question):
    """Provide posting count and skill frequency for the explicitly selected alias."""
    from collections import Counter
    from elasticsearch.helpers import scan

    counts = Counter()
    total = 0
    for hit in scan(client, index=IRAN_CE_POSTINGS_ID,
                    query={"_source": ["skills"], "query": {"term": {
                        "data_classification": "synthetic"}}},
                    allow_partial_search_results=False):
        total += 1
        counts.update(set(hit["_source"]["skills"]))
    top = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:5]
    summary = f"تعداد آگهی‌های مصنوعی: {total}"
    if top:
        summary += "\nمهارت‌های پرتکرار: " + "، ".join(f"{skill}: {n}" for skill, n in top)
    return {"answer": summary, "dataset_id": IRAN_CE_POSTINGS_ID,
            "evidence": {"row_count": total, "top_skills": dict(top)}}
