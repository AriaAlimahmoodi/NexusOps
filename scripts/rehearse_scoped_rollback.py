"""Replay a scoped rollback export only into a fresh offline Docker container."""
import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True).encode()


def check(condition, message):
    if not condition:
        raise SystemExit(message)


def main(directory, container):
    check(len(container) == 64 and all(c in "0123456789abcdef" for c in container), "Full container ID required.")
    info, = json.loads(subprocess.check_output(["docker", "inspect", container]))
    host = info["HostConfig"]
    check(info["Id"] == container and host["NetworkMode"] == "none"
          and not host["PortBindings"] and not host["Privileged"] and not host["Binds"]
          and all(m["Type"] == "tmpfs" for m in info["Mounts"])
          and "/usr/share/elasticsearch/data" in host["Tmpfs"]
          and info["Config"]["Labels"].get("nexusops.rehearsal") == "vc_oebfm",
          "Container does not meet isolation requirements.")

    def request(method, path, data=None):
        cmd = ["docker", "exec", "-i", container, "curl", "-fsS", "-X", method,
               "http://127.0.0.1:9200/" + path]
        if data is not None:
            cmd += ["-H", "Content-Type: application/x-ndjson", "--data-binary", "@-"]
        return json.loads(subprocess.check_output(cmd, input=data))

    check(not any(not row["index"].startswith(".") for row in request("GET", "_cat/indices?format=json&expand_wildcards=all")), "Target must be empty.")
    manifest = json.loads((directory / "manifest.json").read_bytes())
    total = routed = 0
    with zipfile.ZipFile(directory / "private-rollback.zip") as archive:
        for i, group in enumerate(manifest["groups"]):
            index = f"rollback-rehearsal-{i:02d}"
            raw = archive.read(group["index"] + ".json")
            check(hashlib.sha256(raw).hexdigest() == group["rollback_sha256"], "Export digest mismatch.")
            payload = json.loads(raw)
            mapping = payload["mapping"]["mappings"]
            docs = payload["documents"]
            expected = {d["_id"]: (d.get("_routing"), encoded(d["_source"])) for d in docs}
            check(set(expected) == {d["_id"] for d in group["targets"]}
                  and len(expected) == len(docs) == group["count"], "Manifest ID/count mismatch.")
            request("PUT", index, encoded({"mappings": mapping}))
            for start in range(0, len(docs), 250):
                lines = []
                for doc in docs[start:start + 250]:
                    meta = {"_id": doc["_id"]}
                    if doc.get("_routing") is not None:
                        meta["routing"] = doc["_routing"]
                        routed += 1
                    lines.extend((encoded({"create": meta}), encoded(doc["_source"])))
                check(not request("POST", index + "/_bulk", b"\n".join(lines) + b"\n")["errors"],
                      f"Bulk replay failed for {index}.")
            request("POST", index + "/_refresh")
            response = request("GET", index + "/_search?size=9000&track_total_hits=true")
            hits = response["hits"]["hits"]
            observed = {d["_id"]: (d.get("_routing"), encoded(d["_source"])) for d in hits}
            check(not response["timed_out"] and not response["_shards"]["failed"]
                  and response["hits"]["total"]["value"] == len(hits) == len(expected)
                  and observed == expected, f"ID/count/body/routing mismatch for {index}.")
            check(request("GET", index + "/_mapping")[index]["mappings"] == mapping,
                  f"Mapping mismatch for {index}.")
            check(not request("GET", index + "/_alias")[index]["aliases"], "Unexpected target alias.")
            total += len(hits)
    print(f"Verified {total} documents across {len(manifest['groups'])} indexes, {routed} custom routing values.")


if __name__ == "__main__":
    main(Path(sys.argv[1]), sys.argv[2])

