"""Read-only inventory and field coverage audit for NexusOps Elasticsearch."""
import argparse
import base64
import getpass
import json
import ssl
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen


TARGETS = (
    "university_graduates",
    "course_graduate_records",
    "university_courses",
    "labor_market",
    "skill_mapping",
    "job_postings_real",
    "curriculum_catalog_real",
    "course_skill_evidence_real",
)


class MissingTarget(Exception):
    pass


class Elasticsearch:
    def __init__(self, username, ca):
        password = getpass.getpass("Elasticsearch password: ")
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        self.authorization = f"Basic {token}"
        self.context = ssl.create_default_context(cafile=ca) if ca else ssl._create_unverified_context()

    def request(self, method, path, value=None):
        headers = {"Authorization": self.authorization, "Content-Type": "application/json"}
        if value is not None:
            value = json.dumps(value, ensure_ascii=False).encode()
        request = Request("https://127.0.0.1:9200/" + path, value, headers, method=method)
        try:
            with urlopen(request, context=self.context, timeout=180) as response:
                return json.load(response)
        except HTTPError as error:
            detail = error.read().decode(errors="replace")
            if error.code == 404:
                raise MissingTarget(detail[:1000]) from error
            raise RuntimeError(f"{method} {path}: HTTP {error.code}: {detail[:1500]}") from error


def flatten_properties(properties, prefix=""):
    leaves = {}
    containers = {}
    for name, definition in properties.items():
        path = f"{prefix}.{name}" if prefix else name
        field_type = definition.get("type")
        subproperties = definition.get("properties")
        if field_type in ("object", "nested") or subproperties:
            containers[path] = field_type or "object"
            if subproperties:
                subleaves, subcontainers = flatten_properties(subproperties, path)
                leaves.update(subleaves)
                containers.update(subcontainers)
        else:
            leaves[path] = field_type or "unknown"
    return leaves, containers


def alias_or_index(es, target):
    try:
        aliases = es.request("GET", "_alias/" + target)
        concrete = sorted(aliases)
        return concrete, aliases
    except MissingTarget:
        mappings = es.request("GET", target + "/_mapping")
        if target not in mappings:
            raise RuntimeError(f"Could not resolve direct index {target}")
        return [target], mappings


def audit_target(es, target):
    concrete, mapping_response = alias_or_index(es, target)
    mapping_response = es.request("GET", target + "/_mapping")
    mapping_sets = [entry.get("mappings", {}) for entry in mapping_response.values()]
    field_types = {}
    containers = {}
    for mapping in mapping_sets:
        leaves, nested = flatten_properties(mapping.get("properties", {}))
        field_types.update(leaves)
        containers.update(nested)

    count_result = es.request("GET", target + "/_count")
    if count_result.get("_shards", {}).get("failed"):
        raise RuntimeError(f"Shard failures while counting {target}")
    count = count_result["count"]

    coverage = {}
    names = list(field_types)
    for start in range(0, len(names), 100):
        fields = names[start:start + 100]
        aggs = {}
        for offset, field in enumerate(fields, start=start):
            filters = {
                "present": {"exists": {"field": field}},
                "missing_or_null_or_unindexed": {
                    "bool": {"must_not": [{"exists": {"field": field}}]}
                },
            }
            if field_types[field] == "keyword":
                filters["empty_string"] = {"term": {field: ""}}
            aggs[f"f{offset}"] = {
                "filters": {"filters": filters}
            }
        response = es.request("POST", target + "/_search", {
            "size": 0,
            "track_total_hits": True,
            "query": {"match_all": {}},
            "aggs": aggs,
        })
        if response.get("timed_out") or response.get("_shards", {}).get("failed"):
            raise RuntimeError(f"Coverage aggregation incomplete for {target}")
        for offset, field in enumerate(fields, start=start):
            buckets = response["aggregations"][f"f{offset}"]["buckets"]
            present = buckets["present"]["doc_count"]
            missing = buckets["missing_or_null_or_unindexed"]["doc_count"]
            field_coverage = {
                "type": field_types[field],
                "present_documents": present,
                "missing_null_or_unindexed_documents": missing,
                "present_percent": round(100 * present / count, 3) if count else None,
            }
            if field_types[field] == "keyword":
                field_coverage["empty_string_documents"] = buckets["empty_string"]["doc_count"]
            coverage[field] = field_coverage

    return {
        "target": target,
        "concrete_indices": concrete,
        "document_count": count,
        "fields": coverage,
        "object_or_nested_containers_not_individually_counted": containers,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--username", default="elastic")
    parser.add_argument("--ca")
    parser.add_argument("--output")
    parser.add_argument("--targets", nargs="*", default=TARGETS)
    args = parser.parse_args()

    es = Elasticsearch(args.username, args.ca)
    report = {
        "audit_time_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "read_only": True,
        "cluster_health": es.request("GET", "_cluster/health"),
        "targets": [],
        "errors": [],
    }
    for target in args.targets:
        try:
            result = audit_target(es, target)
            report["targets"].append(result)
            print(f"{target}: {result['document_count']} docs; {len(result['fields'])} mapped leaf fields", flush=True)
        except MissingTarget:
            report["errors"].append({"target": target, "error": "not_found"})
            print(f"{target}: not found", flush=True)
        except Exception as error:
            report["errors"].append({"target": target, "error": str(error)})
            print(f"{target}: audit error: {error}", flush=True)

    encoded = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as stream:
            stream.write(encoded + "\n")
        print(f"Report: {args.output}")
    else:
        print(encoded)


if __name__ == "__main__":
    main()
