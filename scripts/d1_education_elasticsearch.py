"""Verify synthetic education against live mappings or publish reviewed evidence locally."""
import argparse
import base64
import copy
import getpass
import json
import ssl
import uuid
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

DATASETS = {
    "university_graduates": (1000, "graduate_id"),
    "university_courses": (111, "course_id"),
    "course_graduate_records": (8000, "record_id"),
    "skill_mapping": (121, "mapping_id"),
}
EXTRA_TYPES = {
    "country": "keyword", "data_classification": "keyword",
    "collection_batch": "keyword", "program_id": "keyword",
    "institution": "keyword", "year_calendar": "keyword",
    "employment_status": "keyword", "follow_up_months": "integer",
    "source_reference": "object", "skill_id": "keyword",
    "source_phrase": "keyword", "source": "keyword",
}
EVIDENCE = "course_skill_evidence_real"


class Search:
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
            value = json.dumps(value, allow_nan=False).encode()
        req = Request("https://127.0.0.1:9200/" + path, value, headers, method=method)
        try:
            with urlopen(req, context=self.context, timeout=120) as response:
                return json.load(response)
        except HTTPError as error:
            detail = error.read().decode(errors="replace")
            raise SystemExit(f"{method} {path}: HTTP {error.code}: {detail[:1500]}") from error

    def mapping(self, target):
        result = self.request("GET", target + "/_mapping")
        if len(result) != 1:
            raise ValueError(f"{target}: expected one concrete index")
        index, definition = next(iter(result.items()))
        return index, definition["mappings"]

    def count(self, target):
        result = self.request("GET", target + "/_count")
        if result["_shards"]["failed"]:
            raise ValueError(f"{target}: shard failures during count")
        return result["count"]

    def stage(self, index, mapping, rows):
        self.request("PUT", index, {"mappings": mapping})
        for start in range(0, len(rows), 500):
            lines = []
            for key, row in rows[start:start + 500]:
                lines.append(json.dumps({"create": {"_id": key}}))
                lines.append(json.dumps(row, ensure_ascii=False, allow_nan=False))
            data = ("\n".join(lines) + "\n").encode()
            reply = self.request("POST", index + "/_bulk?refresh=wait_for", data)
            if len(reply["items"]) != len(lines) // 2 or reply["errors"]:
                errors = [item["create"].get("error") for item in reply["items"]
                          if item["create"].get("error")]
                raise ValueError(f"{index}: bulk failed: {errors[:3]}")
        if self.count(index) != len(rows):
            raise ValueError(f"{index}: unexpected document count")
        print(f"{index}: {len(rows)} documents verified", flush=True)


def validate(search, archive):
    run = uuid.uuid4().hex[:12]
    with ZipFile(archive) as package:
        for target, (expected, id_field) in DATASETS.items():
            _, mapping = search.mapping(target)
            mapping = copy.deepcopy(mapping)
            mapping["dynamic"] = "strict"
            properties = mapping["properties"]
            with package.open(target + ".jsonl") as stream:
                docs = [json.loads(line) for line in stream]
            rows = [(row[id_field], row) for row in docs]
            if len(rows) != expected or len({key for key, _ in rows}) != expected:
                raise ValueError(f"{target}: invalid count or duplicate identifiers")
            if any(row.get("data_classification") != "synthetic" for row in docs):
                raise ValueError(f"{target}: expected synthetic classification")
            for name in set().union(*(row.keys() for row in docs)) - properties.keys():
                kind = EXTRA_TYPES[name]
                properties[name] = {"type": kind}
                if kind == "object":
                    properties[name]["enabled"] = False
            search.stage(f"nexusops_d1_test_{target}_{run}", mapping, rows)


def publish(search, path):
    docs = json.loads(path.read_text(encoding="utf-8-sig"))
    old, mapping = search.mapping(EVIDENCE)
    aliases = search.request("GET", "_alias/" + EVIDENCE)
    if set(aliases) != {old} or aliases[old]["aliases"][EVIDENCE]:
        raise ValueError("Expected one unfiltered evidence alias with default settings")
    if not docs or search.count(old):
        raise ValueError("Initial publication requires a nonempty manifest and an empty destination")
    required = ("program_id", "course_id", "skill_id", "source", "source_phrase", "observed_at")
    rows = []
    for doc in docs:
        if doc.get("data_classification") != "real" or not all(doc.get(key) for key in required):
            raise ValueError("Evidence requires real classification and source details")
        key = "::".join(doc[field] for field in required[:3])
        rows.append((key, doc))
    if len({key for key, _ in rows}) != len(rows):
        raise ValueError("Duplicate course and skill evidence")
    new = EVIDENCE + "__v_" + uuid.uuid4().hex[:16]
    search.stage(new, mapping, rows)
    if search.count(old):
        raise ValueError("The old evidence index changed during staging")
    result = search.request("POST", "_aliases", {"actions": [
        {"remove": {"index": old, "alias": EVIDENCE, "must_exist": True}},
        {"add": {"index": new, "alias": EVIDENCE}},
    ]})
    if not result["acknowledged"] or result.get("errors") or search.count(EVIDENCE) != len(rows):
        raise ValueError(f"Alias receipt requires inspection: old={old}, new={new}")
    print(f"Published {len(rows)} evidence records. Previous index: {old}. Active index: {new}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("validate", "publish"))
    parser.add_argument("input", type=Path)
    parser.add_argument("--username", default="elastic")
    parser.add_argument("--ca")
    args = parser.parse_args()
    search = Search(args.username, args.ca)
    if args.operation == "validate":
        validate(search, args.input)
    else:
        publish(search, args.input)


if __name__ == "__main__":
    main()
