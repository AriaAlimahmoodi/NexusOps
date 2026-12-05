"""Validate and publish IranITJobs2021 into its own local Elasticsearch alias.

The source workbook is never committed by this importer. Dry-run is the default.
Repeated date/title/location combinations are preserved; only exact duplicate
source rows are rejected. Invalid dates remain in ad_date_raw and are excluded
from ad_posted_at rather than guessed or corrected.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

from elasticsearch.helpers import bulk
from openpyxl import load_workbook

from tools.dataset_registry import canonical_mapping
from tools.datasets.alias_migration import build_alias_swap_actions
from tools.runtime.config import get_elasticsearch_client

EXPECTED_SHA256 = "4f3bcd1f1663a64e656c218eacfce61503803efe287a8118b234b1831be482db"
EXPECTED_ROW_COUNT = 1300
ALIAS = "iranitjobs2021_market_real"
SOURCE_URL = "https://github.com/niktaakbarpour/IranITJobs2021"
HEADERS = (
    "Company name",
    "Company type",
    "Ad date",
    "Ad title",
    "Remote work",
    "Location",
    "Knowledge enterprise",
    "Part-time",
    "Gender",
    "Project-based",
    "Military service",
    "Ad text",
    "Keywords",
)
SOURCE_LICENSE = "not stated by source repository"
LICENSE_STATUS = "unverified"


def _text(value, *, trim: bool = True) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        result = "true" if value else "false"
    elif isinstance(value, (datetime, date)):
        result = value.isoformat()
    else:
        result = str(value)
    return result.strip() if trim else result


def _date_values(value) -> tuple[str | None, str | None, str]:
    raw = _text(value)
    if raw is None:
        return None, None, "unparsed"

    parsed = value if isinstance(value, (datetime, date)) else None
    if parsed is None:
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            try:
                parsed = date.fromisoformat(raw)
            except ValueError:
                return raw, None, "unparsed"

    year = parsed.year
    if year < 1900 or year > datetime.now(timezone.utc).year:
        return raw, None, "out_of_range"

    if isinstance(parsed, datetime):
        published = parsed.date().isoformat()
    else:
        published = parsed.isoformat()
    return raw, published, "valid"


def _alias_targets(client) -> list[str]:
    if client.indices.exists_alias(name=ALIAS):
        return sorted(client.indices.get_alias(name=ALIAS))
    if client.indices.exists(index=ALIAS):
        raise ValueError(f"{ALIAS} exists as a concrete index; refusing to replace it.")
    return []


def load_and_validate(path: Path) -> tuple[str, list[dict], dict]:
    payload = path.read_bytes()
    source_sha = hashlib.sha256(payload).hexdigest()
    if source_sha != EXPECTED_SHA256:
        raise ValueError(f"Workbook SHA-256 mismatch: {source_sha}")
    if not payload:
        raise ValueError("Workbook is empty.")

    workbook = load_workbook(path, read_only=True, data_only=True)
    try:
        if not workbook.worksheets:
            raise ValueError("Workbook has no worksheets.")
        sheet = workbook.worksheets[0]
        rows = sheet.iter_rows(values_only=True)
        headers = tuple(_text(value) for value in next(rows, ()))
        if headers != HEADERS:
            raise ValueError(f"Unexpected workbook headers: {headers}")

        raw_rows = []
        exact_signatures = Counter()
        for excel_row, values in enumerate(rows, start=2):
            values = tuple(values[:len(HEADERS)])
            if not any(value is not None for value in values):
                continue
            if len(values) != len(HEADERS):
                raise ValueError(f"Unexpected column count at Excel row {excel_row}.")
            source_row = dict(zip(HEADERS, values))
            signature = json.dumps(
                {
                    key: _text(value, trim=False)
                    for key, value in source_row.items()
                },
                ensure_ascii=False,
                sort_keys=True,
            )
            exact_signatures[signature] += 1
            raw_rows.append((excel_row, source_row))
    finally:
        workbook.close()

    if len(raw_rows) != EXPECTED_ROW_COUNT:
        raise ValueError(f"Expected {EXPECTED_ROW_COUNT} records; found {len(raw_rows)}.")
    exact_duplicate_groups = sum(count > 1 for count in exact_signatures.values())
    if exact_duplicate_groups:
        raise ValueError(
            f"Found {exact_duplicate_groups} exact duplicate groups; "
            "review before publication."
        )

    records = []
    date_years = Counter()
    duplicate_key_groups: dict[tuple, int] = defaultdict(int)
    out_of_range_dates = []
    observed_at = datetime.now(timezone.utc).isoformat()
    batch = f"iranitjobs2021-{source_sha[:16]}"

    for excel_row, source_row in raw_rows:
        ad_date_raw, ad_posted_at, date_status = _date_values(source_row["Ad date"])
        if ad_posted_at:
            date_years[ad_posted_at[:4]] += 1
        elif date_status == "out_of_range":
            out_of_range_dates.append({
                "source_row_number": excel_row,
                "ad_date_raw": ad_date_raw,
            })

        duplicate_key = (
            ad_date_raw or "",
            (_text(source_row["Ad title"]) or "").casefold(),
            (_text(source_row["Location"]) or "").casefold(),
        )
        duplicate_key_groups[duplicate_key] += 1

        posting_id = hashlib.sha256(
            f"{source_sha}:{excel_row}".encode("utf-8")
        ).hexdigest()
        records.append({
            "posting_id": posting_id,
            "source_row_number": excel_row,
            "source_document_sha256": source_sha,
            "source_file": path.name,
            "company_name": _text(source_row["Company name"]),
            "company_type": _text(source_row["Company type"]),
            "ad_posted_at": ad_posted_at,
            "ad_date_raw": ad_date_raw,
            "date_quality_status": date_status,
            "ad_title": _text(source_row["Ad title"]),
            "remote_work": _text(source_row["Remote work"]),
            "location": _text(source_row["Location"]),
            "knowledge_enterprise": _text(source_row["Knowledge enterprise"]),
            "part_time": _text(source_row["Part-time"]),
            "gender": _text(source_row["Gender"]),
            "project_based": _text(source_row["Project-based"]),
            "military_service": _text(source_row["Military service"]),
            "ad_text": _text(source_row["Ad text"], trim=False),
            "keywords_raw": _text(source_row["Keywords"], trim=False),
            "source_license": SOURCE_LICENSE,
            "license_status": LICENSE_STATUS,
            "source": SOURCE_URL,
            "source_url": SOURCE_URL,
            "observed_at": observed_at,
            "collection_batch": batch,
            "time_granularity": "daily",
            "data_classification": "real",
        })

    repeated_key_groups = {
        key: count for key, count in duplicate_key_groups.items() if count > 1
    }
    report = {
        "source_sha256": source_sha,
        "row_count": len(records),
        "exact_duplicate_groups": exact_duplicate_groups,
        "date_title_location_duplicate_groups": len(repeated_key_groups),
        "rows_in_date_title_location_duplicate_groups": sum(repeated_key_groups.values()),
        "published_year_counts": dict(sorted(date_years.items())),
        "unparsed_or_out_of_range_dates": out_of_range_dates,
        "source_license": SOURCE_LICENSE,
        "license_status": LICENSE_STATUS,
        "destination_alias": ALIAS,
        "collection_batch": batch,
    }
    return source_sha, records, report


def _document_id(record: dict) -> str:
    raw = f"{record['collection_batch']}|{record['posting_id']}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _new_index(source_sha: str) -> str:
    run = uuid4().hex[:8]
    return f"nexusops_migration_iranitjobs2021_{source_sha[:12]}_{run}__idx__{ALIAS}"


def publish(client, records: list[dict], report: dict, *, replace_existing: bool) -> dict:
    old_targets = _alias_targets(client)
    if old_targets and not replace_existing:
        raise ValueError(
            f"{ALIAS} already exists; pass --replace-existing to publish a new "
            "version while preserving the previous physical index."
        )

    index = _new_index(report["source_sha256"])
    client.indices.create(index=index, mappings=canonical_mapping("iranitjobs2021_market"))
    actions = (
        {"_index": index, "_id": _document_id(record), "_source": record}
        for record in records
    )
    bulk(client, actions, raise_on_error=True, raise_on_exception=True)
    client.indices.refresh(index=index)

    count = client.count(index=index)["count"]
    real_count = client.count(
        index=index, query={"term": {"data_classification": "real"}}
    )["count"]
    missing_source_hash = client.count(
        index=index, query={"bool": {"must_not": [{"exists": {"field": "source_document_sha256"}}]}}
    )["count"]
    if count != len(records) or real_count != count or missing_source_hash:
        raise RuntimeError(
            f"Staged index validation failed: count={count}, real={real_count}, "
            f"missing_source_hash={missing_source_hash}"
        )

    client.indices.update_aliases(actions=build_alias_swap_actions(
        {ALIAS: old_targets},
        {ALIAS: index},
    ))
    return {
        "status": "PUBLISHED",
        "alias": ALIAS,
        "index": index,
        "document_count": count,
        "preserved_old_indices": old_targets,
        "collection_batch": report["collection_batch"],
        "source_sha256": report["source_sha256"],
        "license_status": LICENSE_STATUS,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("--publish", action="store_true", help="Publish; default is read-only dry-run.")
    parser.add_argument(
        "--replace-existing",
        action="store_true",
        help="Atomically move the alias; previous physical indices remain preserved.",
    )
    args = parser.parse_args()

    source_sha, records, report = load_and_validate(args.input)
    client = get_elasticsearch_client()
    try:
        old_targets = _alias_targets(client)
        report["existing_alias_targets"] = old_targets
        report["old_indices_will_be_preserved"] = True

        if not args.publish:
            print(json.dumps({"status": "DRY_RUN_VALIDATED", **report}, ensure_ascii=False, indent=2))
            if old_targets and not args.replace_existing:
                raise SystemExit(
                    f"{ALIAS} already exists; rerun dry-run with --replace-existing "
                    "to review alias replacement before publishing."
                )
            return

        print(json.dumps(publish(
            client, records, report, replace_existing=args.replace_existing
        ), ensure_ascii=False, indent=2))
    finally:
        client.close()


if __name__ == "__main__":
    main()
