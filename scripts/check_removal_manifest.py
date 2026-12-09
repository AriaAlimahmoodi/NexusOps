import argparse
import hashlib
import json
import subprocess
from pathlib import Path


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True).encode()).hexdigest()


def require(condition, label):
    if not condition:
        raise SystemExit(f"Stopped on drift: {label}")


def main():
    parser = argparse.ArgumentParser(description="Read-only preflight for the approved removal manifest.")
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--container", required=True)
    args = parser.parse_args()
    manifest = json.loads(args.manifest.read_bytes())

    def read(path, body=None):
        curl = 'curl -kfSs -u "elastic:$ELASTIC_PASSWORD" -H "Content-Type: application/json" "$1"'
        if body is not None:
            curl += " --data-binary @-"
        return json.loads(subprocess.check_output(
            ["docker", "exec", "-i", args.container, "sh", "-c", curl,
             "sh", "https://localhost:9200/" + path],
            input=json.dumps(body).encode() if body is not None else None,
        ))

    def check_aliases():
        for alias, baseline in manifest["aliases"].items():
            require(read("_alias/" + alias) == baseline["alias"], alias + " alias")
            require(read(alias + "/_mapping") == baseline["mapping"], alias + " mapping")
            count = read(alias + "/_count")
            require(not count["_shards"]["failed"] and count["count"] == baseline["count"],
                    alias + " count")

    check_aliases()
    total = 0
    for group in manifest["groups"]:
        index = group["index"]
        require(digest(read(index + "/_mapping")[index]) == group["mapping_sha256"], index + " mapping")
        targets = group["targets"]
        require(len({target["_id"] for target in targets}) == group["count"] == len(targets),
                index + " manifest count")
        for start in range(0, len(targets), 500):
            batch = targets[start:start + 500]
            docs = read(index + "/_mget", {"docs": [
                {"_id": target["_id"], "_source": False} for target in batch
            ]})["docs"]
            require(len(docs) == len(batch), index + " response count")
            for doc, target in zip(docs, batch):
                require(doc.get("found") and doc["_index"] == index and
                        all(doc.get(key) == value for key, value in target.items()),
                        index + " document identity or version")
        total += len(targets)
    check_aliases()
    print(f"Dry run verified {total} exact targets across {len(manifest['groups'])} indexes.")


if __name__ == "__main__":
    main()
