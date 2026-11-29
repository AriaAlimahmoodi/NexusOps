"""Stage and atomically publish source-backed JobVision field repairs."""
import argparse
import base64
import copy
import csv
import getpass
import json
import re
import ssl
import uuid
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen


ALIAS = "job_postings_real"
SOURCE_NAME = "JobVision job postings"
REQUIRED_COLUMNS = {
    "RowNumber",
    "Jobpost_RawTitle",
    "Jobpost_ActivationTime_YEAR_MONTH",
    "Jobpost_SoftwareSkills",
}
MONTH_PATTERN = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")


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
        if result.get("_shards", {}).get("failed"):
            raise ValueError(f"Shard failures while counting {target}")
        return result["count"]

    def present_count(self, target, field):
        result = self.request("POST", target + "/_search", {
            "size": 0,
            "track_total_hits": True,
            "aggs": {"present": {"filter": {"exists": {"field": field}}}},
            "query": {"match_all": {}},
        })
        if result.get("timed_out") or result.get("_shards", {}).get("failed"):
            raise ValueError(f"Field coverage query failed for {target}.{field}")
        return result["aggregations"]["present"]["doc_count"]


def fetch_existing_ids(es, alias, expected_count):
    """Separate JobVision rows from hardware candidates that must be preserved."""
    preserved_source = "JobVision hardware role candidates"
    response = es.request("POST", alias + "/_search?scroll=2m", {
        "size": 1000,
        "track_total_hits": True,
        "_source": ["source", "time_granularity", "raw_skill_labels"],
        "sort": ["_doc"],
        "query": {"match_all": {}},
    })
    total_info = response["hits"]["total"]
    total = total_info["value"] if isinstance(total_info, dict) else total_info
    if total != expected_count or response.get("_shards", {}).get("failed"):
        raise ValueError(f"Could not enumerate {alias}: count={expected_count}, returned={total}")

    by_row = {}
    preserved_rows = set()
    seen_target_rows = set()
    seen_preserved_rows = set()
    preserved_counts = {"time_granularity": 0, "raw_skill_labels": 0}
    scroll_id = response.get("_scroll_id")
    try:
        while True:
            for hit in response["hits"]["hits"]:
                doc_id = hit["_id"]
                _, sep, suffix = doc_id.rpartition("::")
                if not sep or not suffix.isdigit():
                    raise ValueError(f"Unexpected JobVision document ID: {doc_id}")
                row_number = str(int(suffix))
                source = hit.get("_source", {}).get("source")
                document = hit.get("_source", {})
                if source == SOURCE_NAME:
                    if row_number in seen_target_rows:
                        raise ValueError(
                            f"Duplicate target-source row suffix: {row_number}"
                        )
                    seen_target_rows.add(row_number)
                    by_row[row_number] = doc_id
                elif source == preserved_source:
                    if row_number in seen_preserved_rows:
                        raise ValueError(
                            f"Duplicate preserved-source row suffix: {row_number}"
                        )
                    seen_preserved_rows.add(row_number)
                    preserved_rows.add(row_number)
                    if document.get("time_granularity") is not None:
                        preserved_counts["time_granularity"] += 1
                    if document.get("raw_skill_labels"):
                        preserved_counts["raw_skill_labels"] += 1
                else:
                    raise ValueError(f"Unexpected source for document {doc_id}: {source!r}")

            if not response["hits"]["hits"]:
                break
            response = es.request(
                "POST", "_search/scroll",
                {"scroll": "2m", "scroll_id": scroll_id},
            )
            scroll_id = response.get("_scroll_id", scroll_id)
            if not response["hits"]["hits"]:
                break
    finally:
        if scroll_id:
            try:
                es.request("DELETE", "_search/scroll", {"scroll_id": [scroll_id]})
            except Exception:
                pass

    enumerated_documents = len(seen_target_rows) + len(seen_preserved_rows)
    if enumerated_documents != expected_count:
        raise ValueError(
            f"Expected {expected_count} documents; enumerated {enumerated_documents}"
        )
    return by_row, preserved_rows, preserved_counts


def parse_software_skills(raw_value, row_number):
    raw_value = (raw_value or "").strip()
    if not raw_value:
        return []
    try:
        items = json.loads(raw_value)
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid Jobpost_SoftwareSkills JSON at RowNumber={row_number}") from error
    if not isinstance(items, list):
        raise ValueError(f"Expected a JSON list in Jobpost_SoftwareSkills at RowNumber={row_number}")
    labels = []
    for item in items:
        if not isinstance(item, dict):
            raise ValueError(f"Unexpected skill value at RowNumber={row_number}")
        for key in ("TitleFa", "TitleEn"):
            label = str(item.get(key) or "").strip()
            if label:
                labels.append(label)
    return labels


def read_source(path, existing_ids, preserved_rows):
    updates = []
    seen = set()
    seen_preserved = set()
    empty_titles = 0
    empty_months = 0
    empty_skill_rows = 0
    unmatched_source_rows = 0
    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            raise ValueError(f"Source CSV lacks required columns: {sorted(missing)}")
        for row in reader:
            row_number = str(row.get("RowNumber") or "").strip()
            if not row_number.isdigit():
                raise ValueError(f"Invalid RowNumber in source: {row_number!r}")
            row_key = str(int(row_number))
            if row_key in seen:
                raise ValueError(f"Duplicate RowNumber in JobVision CSV: {row_key}")
            seen.add(row_key)

            if row_key in preserved_rows:
                seen_preserved.add(row_key)

            doc_id = existing_ids.get(row_key)
            if not doc_id:
                unmatched_source_rows += 1
                continue

            title = str(row.get("Jobpost_RawTitle") or "").strip()
            if not title:
                empty_titles += 1
            month = str(row.get("Jobpost_ActivationTime_YEAR_MONTH") or "").strip()
            granularity = None
            if month:
                if not MONTH_PATTERN.fullmatch(month):
                    raise ValueError(
                        f"Invalid activation month at RowNumber={row_key}: {month!r}"
                    )
                granularity = "month"
            else:
                empty_months += 1

            labels = parse_software_skills(
                row.get("Jobpost_SoftwareSkills"), row_key
            )
            if not labels:
                empty_skill_rows += 1
            updates.append((doc_id, {
                "posting_title": title,
                "raw_skill_labels": labels,
                "valid_from": None,
                "time_granularity": granularity,
            }))

    missing_target = set(existing_ids) - seen
    missing_preserved = preserved_rows - seen_preserved
    if missing_target or missing_preserved:
        raise ValueError(
            "CSV/live row mismatch: "
            f"missing source rows={len(missing_target)}, "
            f"missing preserved rows={len(missing_preserved)}"
        )
    if len(updates) != len(existing_ids):
        raise ValueError(
            f"Source/live target count mismatch: source={len(updates)}, "
            f"live={len(existing_ids)}"
        )
    return updates, {
        "source_rows": len(updates),
        "preserved_source_rows": len(preserved_rows),
        "unmatched_source_rows": unmatched_source_rows,
        "blank_source_titles": empty_titles,
        "blank_source_activation_months": empty_months,
        "blank_source_software_skill_lists": empty_skill_rows,
    }


def check_mapping(es, old_index):
    mapping_result = es.request("GET", old_index + "/_mapping")
    mapping = copy.deepcopy(mapping_result[old_index]["mappings"])
    properties = mapping.get("properties", {})
    expected = {
        "posting_title": {"keyword", "text"},
        "raw_skill_labels": {"keyword", "text"},
        "valid_from": {"date"},
        "time_granularity": {"keyword"},
    }
    for field, allowed_types in expected.items():
        actual_type = properties.get(field, {}).get("type")
        if actual_type not in allowed_types:
            raise ValueError(f"Mapping type for {field} is {actual_type!r}; expected one of {sorted(allowed_types)}")
    return mapping


def create_settings(es, old_index):
    response = es.request("GET", old_index + "/_settings?include_defaults=false")
    index_settings = response[old_index]["settings"].get("index", {})
    result = {}
    for key in ("number_of_shards", "number_of_replicas", "refresh_interval", "codec", "analysis"):
        if key in index_settings:
            result[key] = index_settings[key]
    return result


def publish(es, source_path, *, preflight_only=False):
    aliases = es.request("GET", "_alias/" + ALIAS)
    if len(aliases) != 1:
        raise ValueError(f"Expected one concrete index behind {ALIAS}; found {len(aliases)}")
    old_index, alias_definition = next(iter(aliases.items()))
    alias_settings = alias_definition.get("aliases", {}).get(ALIAS, {})
    if any(key in alias_settings for key in ("filter", "routing", "index_routing", "search_routing")):
        raise ValueError("Refusing to replace a filtered or routed JobVision alias")

    old_count = es.count(ALIAS)
    existing_ids, preserved_rows, preserved_counts = fetch_existing_ids(
        es, ALIAS, old_count
    )
    updates, source_stats = read_source(
        source_path, existing_ids, preserved_rows
    )
    mapping = check_mapping(es, old_index)
    settings = create_settings(es, old_index)
    normalized_skill_count = es.present_count(ALIAS, "skills")
    print(json.dumps({
        "preflight": source_stats,
        "preserved_field_counts": preserved_counts,
        "active_documents": old_count,
    }, indent=2), flush=True)
    if preflight_only:
        print(json.dumps({
            "status": "preflight_passed",
            "source_rows_to_update": len(updates),
            "preserved_hardware_rows": len(preserved_rows),
            "elasticsearch_written": False,
        }, indent=2), flush=True)
        return

    new_index = ALIAS + "__v_" + uuid.uuid4().hex[:16]
    create_body = {"mappings": mapping}
    if settings:
        create_body["settings"] = settings
    es.request("PUT", new_index, create_body)
    copied = es.request("POST", "_reindex?wait_for_completion=true&refresh=true", {
        "source": {"index": old_index},
        "dest": {"index": new_index, "op_type": "create"},
    })
    if copied.get("failures") or copied.get("created") != old_count:
        raise ValueError(f"Existing JobVision copy failed; staged index retained: {copied}")

    for start in range(0, len(updates), 500):
        lines = []
        for doc_id, fields in updates[start:start + 500]:
            lines.append(json.dumps({"update": {"_id": doc_id}}))
            lines.append(json.dumps({"doc": fields}, ensure_ascii=False, allow_nan=False))
        reply = es.request("POST", new_index + "/_bulk?refresh=wait_for", ("\n".join(lines) + "\n").encode())
        if len(reply.get("items", [])) != len(lines) // 2 or reply.get("errors"):
            failures = [item.get("update", {}).get("error") for item in reply.get("items", [])
                        if item.get("update", {}).get("error")]
            raise ValueError(f"JobVision field repair failed; staged index retained: {failures[:4]}")

    if es.count(new_index) != old_count:
        raise ValueError(f"Staged count mismatch; expected {old_count}; index retained: {new_index}")
    expected_titles = old_count if mapping["properties"]["posting_title"].get("type") == "keyword" \
        else old_count - source_stats["blank_source_titles"]
    expected_dates = (
        preserved_counts["time_granularity"]
        + source_stats["source_rows"]
        - source_stats["blank_source_activation_months"]
    )
    expected_raw_labels = (
        preserved_counts["raw_skill_labels"]
        + source_stats["source_rows"]
        - source_stats["blank_source_software_skill_lists"]
    )
    observed = {
        "posting_title": es.present_count(new_index, "posting_title"),
        "valid_from": es.present_count(new_index, "valid_from"),
        "time_granularity": es.present_count(new_index, "time_granularity"),
        "raw_skill_labels": es.present_count(new_index, "raw_skill_labels"),
        "skills": es.present_count(new_index, "skills"),
    }
    expected = {
        "posting_title": expected_titles,
        "valid_from": 0,
        "time_granularity": expected_dates,
        "raw_skill_labels": expected_raw_labels,
        "skills": normalized_skill_count,
    }
    if observed != expected:
        raise ValueError(f"Staged field coverage mismatch; expected={expected}; observed={observed}; index retained: {new_index}")
    old_alias_settings = alias_settings
    new_alias_settings = {}
    if "is_write_index" in old_alias_settings:
        new_alias_settings["is_write_index"] = old_alias_settings["is_write_index"]
    actions = [{"remove": {"index": old_index, "alias": ALIAS, "must_exist": True}}]
    add_action = {"index": new_index, "alias": ALIAS, **new_alias_settings}
    actions.append({"add": add_action})
    receipt = es.request("POST", "_aliases", {"actions": actions})
    if not receipt.get("acknowledged") or receipt.get("errors"):
        raise ValueError(f"JobVision alias publication needs inspection; old={old_index}; new={new_index}")
    active = es.request("GET", "_alias/" + ALIAS)
    active_count = es.count(ALIAS)
    if set(active) != {new_index} or active_count != old_count:
        raise ValueError(f"Post-publication check failed; old={old_index}; new={new_index}; count={active_count}")
    print(f"Published source-backed field repairs for {len(updates)} JobVision documents.")
    print(f"Active alias: {ALIAS}; active index: {new_index}; documents: {active_count}")
    print(f"Previous index retained for rollback: {old_index}")
    print("Activation month remains in activation_month; no validity window was inferred.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="JobVision_Jobposts_Dataset.csv")
    parser.add_argument("--username", default="elastic")
    parser.add_argument("--ca")
    parser.add_argument("--preflight", action="store_true",
                        help="Validate without writing to Elasticsearch")
    args = parser.parse_args()
    if not args.input.is_file():
        raise SystemExit(f"Source CSV not found: {args.input}")
    es = Elasticsearch(args.username, args.ca)
    publish(es, args.input, preflight_only=args.preflight)


if __name__ == "__main__":
    main()
