"""Execute one approved manifest with optimistic concurrency and a private journal."""
import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import zipfile

from check_removal_manifest import digest, require


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("manifest", "rollback", "journal"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--container", required=True)
    parser.add_argument("--approve-sha256", required=True)
    args = parser.parse_args()
    raw = args.manifest.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == args.approve_sha256, "manifest digest")
    manifest = json.loads(raw)
    groups = manifest["groups"]
    totals = Counter()
    for group in groups:
        totals[group["active"]] += group["count"]
    require(totals == {True: 9340, False: 10016} and len(groups) == 15
            and len({g["index"] for g in groups}) == 15, "approved scope")
    order = ["synthetic_link", "synthetic_graduate", "real_witness", "real_catalog"]
    require(manifest["order"] == order, "deletion order")
    with zipfile.ZipFile(args.rollback) as archive:
        require(archive.testzip() is None, "rollback archive integrity")
        require(set(archive.namelist()) == {g["index"] + ".json" for g in groups},
                "rollback index coverage")

    def request(method, path, body=None, media="application/json"):
        shell = ('curl -kfSs -u "elastic:$ELASTIC_PASSWORD" -X "$1" '
                 '-H "Content-Type: $2" "$3"')
        if body is not None:
            shell += " --data-binary @-"
        return json.loads(subprocess.check_output(
            ["docker", "exec", "-i", args.container, "sh", "-c", shell, "sh",
             method, media, "https://localhost:9200/" + path], input=body))

    def batches(targets):
        for start in range(0, len(targets), 200):
            yield targets[start:start + 200]

    def count(index, query=None):
        data = request("GET", index + "/_count", json.dumps({"query": query}).encode()
                       if query else None)
        require(not data["_shards"]["failed"], index + " count shards")
        return data["count"]

    confirmed = Counter()
    with args.journal.open("x", encoding="utf-8") as journal:
        def record(**event):
            journal.write(json.dumps(event) + "\n")
            journal.flush()
            os.fsync(journal.fileno())

        def lineage():
            def keys(index):
                data = request("GET", index + "/_search", json.dumps({
                    "size": 0, "allow_partial_search_results": False,
                    "aggs": {"ids": {"terms": {"field": "graduate_id", "size": 20000}}},
                }).encode())
                agg = data["aggregations"]["ids"]
                require(not data["timed_out"] and not data["_shards"]["failed"]
                        and not agg["sum_other_doc_count"]
                        and not agg["doc_count_error_upper_bound"], index + " lineage coverage")
                return {bucket["key"] for bucket in agg["buckets"]}
            return keys("course_graduate_records_synthetic") - keys("university_graduates_synthetic")

        try:
            before_orphans = lineage()
            subprocess.run([sys.executable, "-B", str(Path(__file__).with_name(
                "check_removal_manifest.py")), str(args.manifest), "--container",
                args.container], check=True)
            require(args.manifest.read_bytes() == raw, "manifest changed during preflight")
            record(event="preflight_passed", digest=args.approve_sha256)
            for group in sorted(groups, key=lambda group: order.index(group["category"])):
                index = group["index"]
                for batch in batches(group["targets"]):
                    record(event="submitted", index=index, ids=[t["_id"] for t in batch])
                    body = "".join(json.dumps({"delete": {
                        "_index": index, "_id": t["_id"], "if_seq_no": t["_seq_no"],
                        "if_primary_term": t["_primary_term"],
                    }}) + "\n" for t in batch).encode()
                    items = request("POST", "_bulk?refresh=true", body,
                                    "application/x-ndjson")["items"]
                    bad = len(items) != len(batch)
                    for item, target in zip(items, batch):
                        d = item.get("delete", {})
                        ok = (d.get("_id") == target["_id"] and d.get("_index") == index
                              and d.get("status") == 200 and d.get("result") == "deleted"
                              and d.get("_shards", {}).get("failed") == 0)
                        record(event="deleted" if ok else "unexpected", index=index,
                               id=target["_id"], status=d.get("status"))
                        if ok:
                            confirmed[f'{group["active"]}:{group["category"]}'] += 1
                        bad |= not ok
                    require(not bad, index + " bulk response")
            for group in groups:
                index = group["index"]
                for batch in batches(group["targets"]):
                    docs = request("GET", index + "/_mget", json.dumps({"docs": [
                        {"_id": t["_id"], "_source": False} for t in batch]}).encode())["docs"]
                    require(len(docs) == len(batch) and all(
                        d.get("found") is False and d.get("_index") == index
                        and d.get("_id") == t["_id"] for d, t in zip(docs, batch)),
                        index + " target readback")
                require(digest(request("GET", index + "/_mapping")[index])
                        == group["mapping_sha256"], index + " post-delete mapping")
            for alias, baseline in manifest["aliases"].items():
                require(request("GET", "_alias/" + alias) == baseline["alias"],
                        alias + " post-delete alias")
                require(request("GET", alias + "/_mapping") == baseline["mapping"],
                        alias + " post-delete mapping")
                require(count(alias) == manifest["expected_after"][alias],
                        alias + " post-delete count")
            require(count("curriculum_catalog_real", {"prefix": {
                "program_id": "University-of-Tehran-"}}) == 42, "Tehran catalog")
            require(not (lineage() - before_orphans), "new orphaned graduate IDs")
            record(event="verified", confirmed=confirmed)
        finally:
            print("Confirmed deletions:", dict(confirmed), flush=True)


if __name__ == "__main__":
    main()
