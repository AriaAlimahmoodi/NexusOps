"""Safely publish reviewed Sharif course rows into curriculum_catalog_real."""
import argparse
import base64
import copy
import getpass
import hashlib
import json
import ssl
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


ALIAS = "curriculum_catalog_real"
EVIDENCE_ALIAS = "course_skill_evidence_real"
EXPECTED_SHARIF_ROWS = 330
SOFTWARE_PROGRAM = "sharif-ms-computer-engineering-software-entry-1393-revision-1398-04-05"
SYLLABI_SHA256 = "a9762f73336c6b4fb0a17d35974fd3fc7e6b89573ea1a01dfbbe24ab49c3b298"
PERSIAN_DIGITS = {
    ord(chr(start + digit)): str(digit)
    for start in (0x06F0, 0x0660)
    for digit in range(10)
}
SHARIF_INSTITUTION = "\u062F\u0627\u0646\u0634\u06af\u0627\u0647 \u0635\u0646\u0639\u062A\u06CC \u0634\u0631\u06CC\u0641"


class Elasticsearch:
    def __init__(self, username, ca):
        password = getpass.getpass("Elasticsearch password: ")
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        self.authorization = f"Basic {token}"
        self.context = ssl.create_default_context(cafile=ca) if ca else ssl._create_unverified_context()

    def request(self, method, path, value=None):
        headers = {"Authorization": self.authorization, "Content-Type": "application/json"}
        if isinstance(value, bytes):
            headers["Content-Type"] = "application/x-ndjson"
        elif value is not None:
            value = json.dumps(value, ensure_ascii=False, allow_nan=False).encode()
        req = Request("https://127.0.0.1:9200/" + path, value, headers, method=method)
        try:
            with urlopen(req, context=self.context, timeout=180) as response:
                return json.load(response)
        except HTTPError as error:
            detail = error.read().decode(errors="replace")
            raise SystemExit(f"{method} {path}: HTTP {error.code}: {detail[:1600]}") from error

    def count(self, target):
        result = self.request("GET", target + "/_count")
        if result["_shards"]["failed"]:
            raise ValueError(f"{target}: shard failures during count")
        return result["count"]


def ascii_course_code(value):
    return str(value or "").translate(PERSIAN_DIGITS).strip()


def load_sharif_rows(path):
    raw = path.read_bytes()
    source_hash = hashlib.sha256(raw).hexdigest()
    data = json.loads(raw.decode("utf-8-sig"))
    if data.get("country") != "Iran" or data.get("dataset_id") != "university_courses_selected_pdfs_and_sharif_catalogs":
        raise ValueError("Unexpected dataset identity or country")
    source_files = {item["file_name"]: item["sha256"] for item in data.get("source_documents", [])}

    selected = [row for row in data.get("records", []) if row.get("institution") == SHARIF_INSTITUTION]
    if len(selected) != EXPECTED_SHARIF_ROWS:
        raise ValueError(f"Expected {EXPECTED_SHARIF_ROWS} Sharif rows; found {len(selected)}")

    output = []
    keys = set()
    record_ids = set()
    batch = "d1-sharif-" + source_hash[:16]
    observed_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
    for row in selected:
        program_id = row.get("program_id")
        course_id = ascii_course_code(row.get("course_code_raw"))
        title_fa = str(row.get("course_title_fa") or "").strip()
        title_en = str(row.get("course_title_en") or "").strip()
        credit = row.get("credits")
        source_file = row.get("source_file")
        source_sha = row.get("source_sha256")
        record_id = row.get("record_id")

        if not program_id or not course_id.isdigit() or not (title_fa or title_en):
            raise ValueError(f"Missing program/course identity or title in record {record_id}")
        if not isinstance(credit, (int, float)) or isinstance(credit, bool) or credit <= 0:
            raise ValueError(f"Invalid credits in record {record_id}: {credit!r}")
        if not source_file or source_files.get(source_file) != source_sha or len(source_sha or "") != 64:
            raise ValueError(f"Source filename/hash mismatch in record {record_id}")
        if not record_id or record_id in record_ids:
            raise ValueError(f"Missing or duplicate extraction record_id: {record_id!r}")

        key = (program_id, course_id)
        if key in keys:
            raise ValueError(f"Duplicate program/course pair: {key}")
        keys.add(key)
        record_ids.add(record_id)

        name = " \u2014 ".join(title for title in (title_fa, title_en) if title)
        doc = {
            "collection_batch": batch,
            "course_id": course_id,
            "course_name": name,
            "credits": float(credit),
            "data_classification": "real",
            "major": str(row.get("track") or ""),
            "observed_at": observed_at,
            "program_id": program_id,
            "source": (
                f"Sharif University of Technology | {source_file} | SHA-256={source_sha} | "
                f"record_id={record_id} | review={row.get('review_status', 'unspecified')}"
            ),
            "study_level": str(row.get("degree_level") or ""),
        }
        if not doc["major"] or not doc["study_level"]:
            raise ValueError(f"Missing track or study level in record {record_id}")
        output.append((key, record_id, doc))

    return source_hash, output


def canonical_fields(doc):
    return {field: doc.get(field) for field in (
        "course_id", "course_name", "credits", "major", "program_id", "study_level", "data_classification"
    )}


def verify_sharif_evidence(es):
    aliases = es.request("GET", "_alias/" + EVIDENCE_ALIAS)
    if len(aliases) != 1:
        raise ValueError(f"Expected one concrete index behind {EVIDENCE_ALIAS}; found {len(aliases)}")
    concrete = next(iter(aliases))
    settings = aliases[concrete].get("aliases", {}).get(EVIDENCE_ALIAS, {})
    if settings:
        raise ValueError("Refusing filtered or routed Sharif evidence alias")
    result = es.request("POST", EVIDENCE_ALIAS + "/_search", {
        "size": 100,
        "track_total_hits": True,
        "_source": ["program_id", "course_id", "skill_id", "source", "source_phrase", "data_classification"],
        "query": {"term": {"program_id": SOFTWARE_PROGRAM}},
    })
    total_info = result["hits"]["total"]
    total = total_info["value"] if isinstance(total_info, dict) else total_info
    if result["_shards"]["failed"] or total != 2:
        raise ValueError(f"Expected exactly two live Sharif syllabus evidence rows; found {total}")
    found = {}
    for hit in result["hits"]["hits"]:
        doc = hit.get("_source", {})
        key = (doc.get("course_id"), doc.get("skill_id"))
        found[key] = doc
    expected = {
        ("40642", "graph_theory"): "Graph Theory; course 40642; PDF page 8",
        ("40647", "parallel_algorithms"): "Parallel Algorithms; course 40647; PDF page 10",
    }
    if set(found) != set(expected):
        raise ValueError(f"Sharif evidence course/skill pairs differ from the reviewed sources: {sorted(found)}")
    for key, phrase in expected.items():
        doc = found[key]
        source = str(doc.get("source", ""))
        if (doc.get("data_classification") != "real" or doc.get("source_phrase") != phrase
                or "ms-sw-syllabi-93.pdf" not in source or SYLLABI_SHA256 not in source):
            raise ValueError(f"Live evidence provenance or phrase is not verified for {key}")
    print(f"Sharif course-skill evidence verified through {EVIDENCE_ALIAS}: 2 records")


def publish(es, path):
    verify_sharif_evidence(es)
    source_hash, rows = load_sharif_rows(path)
    alias_info = es.request("GET", "_alias/" + ALIAS)
    if len(alias_info) != 1:
        raise ValueError(f"Expected one concrete index behind {ALIAS}; found {len(alias_info)}")
    old_index, alias_definition = next(iter(alias_info.items()))
    settings = alias_definition.get("aliases", {}).get(ALIAS, {})
    if settings:
        raise ValueError("Refusing to replace a filtered or routed curriculum alias")
    mapping_result = es.request("GET", old_index + "/_mapping")
    mapping = copy.deepcopy(mapping_result[old_index]["mappings"])
    properties = mapping.get("properties", {})
    expected_fields = {
        "collection_batch", "course_id", "course_name", "credits", "data_classification",
        "major", "observed_at", "program_id", "source", "study_level"
    }
    if not expected_fields.issubset(properties):
        missing = sorted(expected_fields - properties.keys())
        raise ValueError(f"Live mapping lacks required fields: {missing}")
    mapping["dynamic"] = "strict"
    for key, _, doc in rows:
        unknown = set(doc) - properties.keys()
        if unknown:
            raise ValueError(f"Unexpected fields for {key}: {sorted(unknown)}")

    old_count = es.count(ALIAS)
    result = es.request("POST", ALIAS + "/_search", {
        "size": 10000,
        "track_total_hits": True,
        "_source": ["course_id", "course_name", "credits", "major", "program_id", "study_level", "data_classification"],
        "query": {"match_all": {}},
    })
    total_info = result["hits"]["total"]
    total = total_info["value"] if isinstance(total_info, dict) else total_info
    if total != old_count or total > 10000 or result["_shards"]["failed"]:
        raise ValueError(f"Cannot safely inventory active catalog: count={old_count}, returned={total}")

    existing = {}
    for hit in result["hits"]["hits"]:
        doc = hit.get("_source", {})
        if doc.get("program_id") and doc.get("course_id"):
            existing[(doc["program_id"], ascii_course_code(doc["course_id"]))] = doc

    additions = []
    for key, record_id, doc in rows:
        prior = existing.get(key)
        if prior is None:
            additions.append((key, record_id, doc))
        elif canonical_fields(prior) != canonical_fields(doc):
            raise ValueError(f"Conflicting live course already exists for {key}; refusing overwrite")
    print(f"Sharif source records: {len(rows)}; already identical: {len(rows)-len(additions)}; new: {len(additions)}")
    print(f"Active catalog before publication: {old_count}")
    if not additions:
        print("All Sharif records already exist and match; no alias change made.")
        return

    new_index = ALIAS + "__v_" + uuid.uuid4().hex[:16]
    es.request("PUT", new_index, {"mappings": mapping})
    copied = es.request("POST", "_reindex?wait_for_completion=true&refresh=true", {
        "source": {"index": old_index},
        "dest": {"index": new_index, "op_type": "create"},
    })
    if copied.get("failures") or copied.get("created") != old_count:
        raise ValueError(f"Existing catalog copy failed; staged index retained: {copied}")

    for start in range(0, len(additions), 500):
        lines = []
        for key, record_id, doc in additions[start:start + 500]:
            stable_id = "sharif-" + hashlib.sha256((key[0] + "|" + key[1]).encode()).hexdigest()[:32]
            lines.append(json.dumps({"create": {"_id": stable_id}}))
            lines.append(json.dumps(doc, ensure_ascii=False, allow_nan=False))
        bulk = es.request("POST", new_index + "/_bulk?refresh=wait_for", ("\n".join(lines) + "\n").encode())
        if bulk.get("errors"):
            failures = [item["create"].get("error") for item in bulk["items"] if item["create"].get("error")]
            raise ValueError(f"Bulk course import failed; staged index retained: {failures[:4]}")

    expected_count = old_count + len(additions)
    if es.count(new_index) != expected_count:
        raise ValueError(f"Staged count mismatch; expected {expected_count}; index retained: {new_index}")

    receipt = es.request("POST", "_aliases", {"actions": [
        {"remove": {"index": old_index, "alias": ALIAS, "must_exist": True}},
        {"add": {"index": new_index, "alias": ALIAS}},
    ]})
    if not receipt.get("acknowledged") or receipt.get("errors"):
        raise ValueError(f"Alias publication needs inspection; old={old_index}; new={new_index}")
    active = es.request("GET", "_alias/" + ALIAS)
    active_count = es.count(ALIAS)
    if set(active) != {new_index} or active_count != expected_count:
        raise ValueError(f"Post-publication check failed; old={old_index}; new={new_index}; count={active_count}")
    print(f"Published {len(additions)} Sharif course records from source SHA-256 {source_hash}.")
    print(f"Active alias: {ALIAS}; active index: {new_index}; total documents: {active_count}")
    print(f"Previous index retained for rollback: {old_index}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="NexusOps-university_courses-phase-D1-extracted.json")
    parser.add_argument("--username", default="elastic")
    parser.add_argument("--ca")
    args = parser.parse_args()
    es = Elasticsearch(args.username, args.ca)
    publish(es, args.input)


if __name__ == "__main__":
    main()
