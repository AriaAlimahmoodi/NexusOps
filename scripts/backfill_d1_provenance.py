"""Backfill explicitly attested provenance and unspecified catalog granularity."""
import argparse
from datetime import datetime, timezone
import getpass
import json
import os
from pathlib import Path
import tempfile
import uuid

if not os.getenv("ELASTICSEARCH_PASSWORD"):
    os.environ["ELASTICSEARCH_PASSWORD"] = getpass.getpass("Elasticsearch password: ")

from config import get_elasticsearch_client
from elasticsearch.helpers import bulk, scan

MARKET_INDEX = "labor_market"
CATALOG_ALIAS = "curriculum_catalog_real"
EXPECTED_MARKET_ROWS = 60
EXPECTED_CATALOG_ROWS = 380
UNKNOWN_GRANULARITY = "unspecified"
MARKET_SOURCE = (
    "User-created synthetic labor-market fixture; values manually assigned by "
    "the dataset owner; no model calculations; provenance attested 2026-11-30."
)


def all_docs(client, index):
    return list(scan(
        client,
        index=index,
        allow_partial_search_results=False,
        query={"query": {"match_all": {}}},
    ))


def inspect(client):
    market_docs = all_docs(client, MARKET_INDEX)
    if len(market_docs) != EXPECTED_MARKET_ROWS:
        raise ValueError(
            f"{MARKET_INDEX}: expected {EXPECTED_MARKET_ROWS} rows, found {len(market_docs)}"
        )
    for hit in market_docs:
        source = hit["_source"]
        if str(source.get("source_type", "")).casefold() != "synthetic":
            raise ValueError(
                f"{MARKET_INDEX}/{hit['_id']}: source_type is not Synthetic"
            )
        if source.get("data_classification") not in (None, "synthetic"):
            raise ValueError(
                f"{MARKET_INDEX}/{hit['_id']}: unexpected classification"
            )

    aliases = client.indices.get_alias(name=CATALOG_ALIAS)
    if len(aliases) != 1:
        raise ValueError(
            f"{CATALOG_ALIAS}: expected one alias target, found {len(aliases)}"
        )
    old_index, definition = next(iter(aliases.items()))
    alias_settings = definition.get("aliases", {}).get(CATALOG_ALIAS, {})
    if any(key in alias_settings for key in ("filter", "routing", "index_routing", "search_routing")):
        raise ValueError(f"{CATALOG_ALIAS}: refusing filtered or routed alias")

    catalog_count = client.count(index=CATALOG_ALIAS)["count"]
    if catalog_count != EXPECTED_CATALOG_ROWS:
        raise ValueError(
            f"{CATALOG_ALIAS}: expected {EXPECTED_CATALOG_ROWS} rows, found {catalog_count}"
        )
    missing_granularity = client.count(
        index=CATALOG_ALIAS,
        query={"bool": {"must_not": [{"exists": {"field": "time_granularity"}}]}},
    )["count"]

    return {
        "market_documents": len(market_docs),
        "market_source_type": "Synthetic",
        "market_values_modified": False,
        "catalog_alias_target": old_index,
        "catalog_documents": catalog_count,
        "catalog_missing_time_granularity": missing_granularity,
        "catalog_backfill_value": UNKNOWN_GRANULARITY,
        "elasticsearch_written": False,
    }


def backup_market_rows(docs):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = Path(tempfile.gettempdir()) / f"nexusops-labor-market-backup-{stamp}.jsonl"
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        for hit in docs:
            stream.write(json.dumps({
                "_id": hit["_id"],
                "_source": hit["_source"],
            }, ensure_ascii=False) + "\n")
    return path


def update_market(client, docs, observed_at, batch):
    backup = backup_market_rows(docs)
    metadata = {
        "data_classification": "synthetic",
        "source": MARKET_SOURCE,
        "observed_at": observed_at,
        "collection_batch": batch,
        "time_granularity": UNKNOWN_GRANULARITY,
    }
    actions = [
        {
            "_op_type": "update",
            "_index": MARKET_INDEX,
            "_id": hit["_id"],
            "doc": metadata,
        }
        for hit in docs
    ]
    success, errors = bulk(
        client, actions, raise_on_error=False, raise_on_exception=False
    )
    if errors or success != len(docs):
        restore = [
            {
                "_op_type": "index",
                "_index": MARKET_INDEX,
                "_id": hit["_id"],
                "_source": hit["_source"],
            }
            for hit in docs
        ]
        bulk(client, restore, raise_on_error=False, raise_on_exception=False)
        raise RuntimeError(
            f"Could not update synthetic market provenance; backup={backup}; "
            f"success={success}; errors={errors[:3] if isinstance(errors, list) else errors}"
        )
    client.indices.refresh(index=MARKET_INDEX)
    checked = all_docs(client, MARKET_INDEX)
    if len(checked) != len(docs) or any(
        any(hit["_source"].get(key) != value for key, value in metadata.items())
        for hit in checked
    ):
        restore = [
            {
                "_op_type": "index",
                "_index": MARKET_INDEX,
                "_id": hit["_id"],
                "_source": hit["_source"],
            }
            for hit in docs
        ]
        bulk(client, restore, raise_on_error=False, raise_on_exception=False)
        raise RuntimeError(
            f"Synthetic market verification failed; original rows restored from {backup}"
        )
    return backup


def update_catalog(client, old_index, alias_settings, missing_count):
    mapping = client.indices.get_mapping(index=old_index)[old_index]["mappings"]
    new_index = CATALOG_ALIAS + "__v_" + uuid.uuid4().hex[:16]
    client.indices.create(
        index=new_index,
        mappings=mapping,
        settings={"number_of_replicas": 0},
    )
    copied = client.reindex(
        source={"index": old_index},
        dest={"index": new_index, "op_type": "create"},
        script={
            "lang": "painless",
            "source": (
                "if (ctx._source.time_granularity == null || "
                "ctx._source.time_granularity == '') { "
                "ctx._source.time_granularity = params.value; }"
            ),
            "params": {"value": UNKNOWN_GRANULARITY},
        },
        wait_for_completion=True,
        refresh=True,
    )
    if copied.get("failures") or copied.get("created") != EXPECTED_CATALOG_ROWS:
        raise RuntimeError(
            f"Catalog staging copy failed; retained index={new_index}; result={copied}"
        )

    total = client.count(index=new_index)["count"]
    populated = client.count(
        index=new_index, query={"exists": {"field": "time_granularity"}}
    )["count"]
    sentinel = client.count(
        index=new_index, query={"term": {"time_granularity": UNKNOWN_GRANULARITY}}
    )["count"]
    if total != EXPECTED_CATALOG_ROWS or populated != total or sentinel != missing_count:
        raise RuntimeError(
            f"Catalog staging verification failed; retained index={new_index}; "
            f"total={total}; populated={populated}; sentinel={sentinel}"
        )

    add = {"index": new_index, "alias": CATALOG_ALIAS, **alias_settings}
    receipt = client.indices.update_aliases(actions=[
        {"remove": {"index": old_index, "alias": CATALOG_ALIAS, "must_exist": True}},
        {"add": add},
    ])
    if not receipt.get("acknowledged") or receipt.get("errors"):
        raise RuntimeError(
            f"Catalog alias publication needs inspection; old={old_index}; new={new_index}"
        )

    try:
        active = client.indices.get_alias(name=CATALOG_ALIAS)
        active_count = client.count(index=CATALOG_ALIAS)["count"]
        if set(active) != {new_index} or active_count != EXPECTED_CATALOG_ROWS:
            raise RuntimeError("Catalog alias post-publication check failed")
    except Exception:
        client.indices.update_aliases(actions=[
            {"remove": {"index": new_index, "alias": CATALOG_ALIAS, "must_exist": True}},
            {"add": {"index": old_index, "alias": CATALOG_ALIAS, **alias_settings}},
        ])
        raise
    return new_index


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("preflight", "publish"))
    args = parser.parse_args()

    client = get_elasticsearch_client()
    try:
        before = inspect(client)
        if args.operation == "preflight":
            print(json.dumps(before, indent=2))
            return

        market_docs = all_docs(client, MARKET_INDEX)
        observed_at = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        batch = "nexusops-labor-market-user-attestation-" + observed_at[:10]
        backup = update_market(client, market_docs, observed_at, batch)

        aliases = client.indices.get_alias(name=CATALOG_ALIAS)
        old_index, definition = next(iter(aliases.items()))
        alias_settings = definition.get("aliases", {}).get(CATALOG_ALIAS, {})
        new_index = update_catalog(
            client,
            old_index,
            alias_settings,
            before["catalog_missing_time_granularity"],
        )
        print(json.dumps({
            "published": True,
            "labor_market_documents": len(market_docs),
            "labor_market_values_changed": False,
            "labor_market_backup": str(backup),
            "labor_market_observed_at": observed_at,
            "curriculum_catalog_previous_index": old_index,
            "curriculum_catalog_active_index": new_index,
            "curriculum_catalog_unspecified_granularity_rows":
                before["catalog_missing_time_granularity"],
        }, indent=2))
    finally:
        client.close()


if __name__ == "__main__":
    main()