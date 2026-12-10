"""Publish only the verified synthetic Iran CE outcomes pilot after approval."""
from argparse import ArgumentParser
from collections import Counter
import hashlib
import json
from pathlib import Path

from elasticsearch.helpers import scan

from scripts.generate_student_outcomes_iran_ce import load_config, validate
from tools.atomic_data_publisher import _PUBLISH_LOCK, _body, _flush_actions
from tools.datasets.student_outcomes import DATASET_ID, outcomes_mapping

PILOT_SHA256 = "6e0a58abab3640ae8088645a212aa10ccbfc2a3ac6110e093a4dbd8f49366121"
COUNTS = {"student_profile": 120, "student_status": 670,
          "course_feedback": 261, "graduate_outcome": 266}


def load_pilot(path):
    with path.open("rb") as stream:
        raw = stream.read(4 * 1024 * 1024 + 1)
    if len(raw) > 4 * 1024 * 1024 or hashlib.sha256(raw).hexdigest() != PILOT_SHA256:
        raise ValueError("File does not match the approved pilot SHA-256.")
    rows = [json.loads(line) for line in raw.splitlines()]
    validate(rows, load_config(), outcomes_mapping())
    if Counter(r["record_type"] for r in rows) != COUNTS:
        raise ValueError("Pilot record counts changed.")
    return rows


def _target(client):
    if not client.indices.exists_alias(name=DATASET_ID):
        if client.indices.exists(index=DATASET_ID):
            raise RuntimeError("The destination is a concrete index.")
        return None
    targets = _body(client.indices.get_alias(name=DATASET_ID))
    if len(targets) != 1:
        raise RuntimeError("The pilot alias must have one backing index.")
    index, metadata = next(iter(targets.items()))
    if metadata["aliases"][DATASET_ID] != {"is_write_index": False}:
        raise RuntimeError("Unexpected pilot alias options.")
    return index


def _verify(client, index, expected):
    actual = {}
    for hit in scan(client, index=index, size=200, allow_partial_search_results=False):
        if hit["_index"] != index or hit["_id"] in actual or hit["_id"] not in expected:
            raise RuntimeError("Unexpected staged index or document ID.")
        actual[hit["_id"]] = hit["_source"]
    if json.dumps(actual, sort_keys=True) != json.dumps(expected, sort_keys=True):
        raise RuntimeError("Pilot readback differs from the verified file.")
    mapping = _body(client.indices.get_mapping(index=index))[index]["mappings"]
    if mapping != outcomes_mapping():
        raise RuntimeError("Pilot mapping differs from the proposed strict mapping.")


def publish_pilot(client, path):
    rows = load_pilot(path)
    expected = {r["record_id"]: r for r in rows}
    staging = f"{DATASET_ID}__v_{PILOT_SHA256[:16]}"
    with _PUBLISH_LOCK:
        previous = _target(client)
        if previous:
            _verify(client, previous, expected)
            return {"status": "already_present", "index": previous, "records": len(rows)}
        result = _body(client.indices.create(index=staging, mappings=outcomes_mapping()))
        if not result.get("acknowledged"):
            raise RuntimeError("Pilot staging creation was not acknowledged.")
        for start in range(0, len(rows), 200):
            _flush_actions(client, [{"_index": staging, "_id": r["record_id"],
                                     "_op_type": "create", "_source": r}
                                    for r in rows[start:start + 200]])
        client.indices.refresh(index=staging)
        _verify(client, staging, expected)
        if _target(client) is not None:
            raise RuntimeError("Pilot alias appeared during staging.")
        result = _body(client.indices.update_aliases(actions=[
            {"add": {"index": staging, "alias": DATASET_ID, "is_write_index": False}}
        ]))
        if not result.get("acknowledged") or result.get("errors") or _target(client) != staging:
            raise RuntimeError("Pilot promotion response uncertain; inspect the alias before retry.")
        return {"status": "published", "index": staging, "records": len(rows)}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("pilot", type=Path)
    parser.add_argument("--publish", action="store_true", help="Execute only after separate live approval")
    args = parser.parse_args()
    if not args.publish:
        rows = load_pilot(args.pilot)
        print(json.dumps({"sha256": PILOT_SHA256, "counts": dict(Counter(r["record_type"] for r in rows))}))
        return
    from config import get_elasticsearch_client

    with get_elasticsearch_client() as client:
        print(json.dumps(publish_pilot(client, args.pilot)))


if __name__ == "__main__":
    main()
