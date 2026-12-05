"""Dry-run or publish a deterministic synthetic graduate outcome scenario batch.

All generated rates are authored scenario assumptions for exercising analytics.
They are not survey observations, estimates, or forecasts about real people.
Existing graduate records are copied into a versioned index before the alias
swap; the prior physical index remains intact.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from collections import Counter
from uuid import uuid4

from elasticsearch.helpers import bulk, scan

from tools.dataset_registry import canonical_mapping
from tools.datasets.alias_migration import build_alias_swap_actions
from tools.runtime.config import get_elasticsearch_client
from tools.synthetic_graduate_outcomes import build_synthetic_graduate_outcomes

ALIAS = "university_graduates_synthetic"


def _existing_targets(client) -> list[str]:
    if client.indices.exists_alias(name=ALIAS):
        return sorted(client.indices.get_alias(name=ALIAS))
    if client.indices.exists(index=ALIAS):
        raise RuntimeError(f"{ALIAS} exists as a concrete index; refusing alias migration.")
    return []


def _existing_documents(client) -> list[tuple[str, dict]]:
    if not client.indices.exists_alias(name=ALIAS):
        return []
    allowed_fields = set(canonical_mapping("university_graduates")["properties"])
    existing = []
    for hit in scan(
        client,
        index=ALIAS,
        query={"query": {"match_all": {}}},
    ):
        source = hit["_source"]
        unexpected = set(source) - allowed_fields
        if unexpected:
            raise RuntimeError(
                "Existing graduate records contain fields absent from the expanded "
                f"strict mapping: {sorted(unexpected)}. Preserve and review these "
                "fields before migration."
            )
        existing.append((hit["_id"], source))
    return existing


def _report(existing: list[tuple[str, dict]], generated: dict) -> dict:
    records = generated["records"]
    metadata = generated["metadata"]
    return {
        "status": "DRY_RUN_VALIDATED",
        "destination_alias": ALIAS,
        "existing_document_count": len(existing),
        "new_synthetic_scenario_count": len(records),
        "expected_total_after_publish": len(existing) + len(records),
        "scenario_batch": metadata["collection_batch"],
        "generator": metadata["generator"],
        "generation_version": metadata["generation_version"],
        "random_seed": metadata["seed"],
        "new_scenario_counts": metadata["scenario_counts"],
        "new_status_counts_by_scenario": metadata["status_counts_by_scenario"],
        "new_counts_by_level": metadata["counts_by_level"],
        "new_counts_by_year": metadata["counts_by_year"],
        "new_counts_by_track": metadata["counts_by_scenario_track"],
        "outcome_fields": [
            "employment_status", "follow_up_months", "employment_months",
            "time_to_first_job_months", "career_relevance", "job_title",
            "job_field", "additional_training", "additional_skills",
        ],
        "assumption_note": metadata["assumption_note"],
        "phd_catalog_note": metadata["phd_catalog_note"],
        "existing_records_will_be_retained": True,
        "old_physical_indices_will_be_preserved": True,
    }


def _publish(
    client,
    existing: list[tuple[str, dict]],
    new_records: list[dict],
    metadata: dict,
    *,
    replace_existing: bool,
) -> dict:
    old_targets = _existing_targets(client)
    if old_targets and not replace_existing:
        raise RuntimeError(
            f"{ALIAS} exists; use --replace-existing after reviewing the dry-run. "
            "Existing documents and previous physical indices will be preserved."
        )

    suffix = uuid4().hex[:8]
    index = (
        f"nexusops_migration_grad_outcomes_{metadata['collection_batch'][-12:]}_"
        f"{suffix}__idx__{ALIAS}"
    )
    client.indices.create(
        index=index,
        mappings=canonical_mapping("university_graduates"),
    )

    actions = []
    used_ids = set()
    for old_id, source in existing:
        if old_id in used_ids:
            raise RuntimeError(f"Duplicate existing Elasticsearch document ID: {old_id}")
        used_ids.add(old_id)
        actions.append({"_index": index, "_id": old_id, "_source": source})

    for record in new_records:
        doc_id = record["graduate_id"]
        if doc_id in used_ids:
            raise RuntimeError(f"Synthetic graduate ID collision: {doc_id}")
        used_ids.add(doc_id)
        actions.append({"_index": index, "_id": doc_id, "_source": record})

    bulk(client, actions, raise_on_error=True, raise_on_exception=True)
    client.indices.refresh(index=index)

    expected_total = len(existing) + len(new_records)
    total = client.count(index=index)["count"]
    synthetic_total = client.count(
        index=index, query={"term": {"data_classification": "synthetic"}}
    )["count"]
    new_batch_count = client.count(
        index=index,
        query={"term": {"collection_batch": metadata["collection_batch"]}},
    )["count"]
    missing_ids = client.count(
        index=index, query={"bool": {"must_not": [{"exists": {"field": "graduate_id"}}]}}
    )["count"]
    if (
        total != expected_total
        or synthetic_total != total
        or new_batch_count != len(new_records)
        or missing_ids
    ):
        raise RuntimeError(
            f"Staged graduate index validation failed: total={total}, "
            f"expected={expected_total}, synthetic={synthetic_total}, "
            f"new_batch={new_batch_count}, missing_ids={missing_ids}."
        )

    client.indices.update_aliases(actions=build_alias_swap_actions(
        {ALIAS: old_targets},
        {ALIAS: index},
    ))
    return {
        "status": "PUBLISHED",
        "alias": ALIAS,
        "index": index,
        "document_count": total,
        "new_synthetic_scenario_count": len(new_records),
        "retained_existing_document_count": len(existing),
        "preserved_old_indices": old_targets,
        "collection_batch": metadata["collection_batch"],
        "generation_version": metadata["generation_version"],
        "random_seed": metadata["seed"],
        "scenario_counts": metadata["scenario_counts"],
        "data_classification": "synthetic",
        "assumption_note": metadata["assumption_note"],
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--publish", action="store_true",
        help="Publish; default behavior is read-only dry-run.",
    )
    parser.add_argument(
        "--replace-existing", action="store_true",
        help="Atomically move the alias while retaining its current records and indices.",
    )
    args = parser.parse_args()

    client = get_elasticsearch_client()
    try:
        existing_targets = _existing_targets(client)
        existing = _existing_documents(client)
        generated = build_synthetic_graduate_outcomes()
        report = _report(existing, generated)
        report["existing_alias_targets"] = existing_targets

        if not args.publish:
            print(json.dumps(report, ensure_ascii=False, indent=2))
            if existing_targets and not args.replace_existing:
                raise SystemExit(
                    f"{ALIAS} already exists; review the migration with "
                    "--replace-existing before publishing."
                )
            return

        print(json.dumps(
            _publish(
                client,
                existing,
                generated["records"],
                generated["metadata"],
                replace_existing=args.replace_existing,
            ),
            ensure_ascii=False,
            indent=2,
        ))
    finally:
        client.close()


if __name__ == "__main__":
    main()
