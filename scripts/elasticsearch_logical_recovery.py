"""Create, restore, verify, and clean up an isolated Elasticsearch recovery copy."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import tempfile
import time
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

from elasticsearch.helpers import bulk, scan

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.dataset_registry import list_registered_datasets


MANIFEST_NAME = "manifest.json"
DOCUMENTS_NAME = "documents.jsonl.gz"
SCHEMA_VERSION = 1
DERIVED_ALIASES = {
    "nexusops_real_fpga_evidence",
    "nexusops_real_shared_course_evidence",
}
STANDALONE_INDICES = {"nexusops_real_dynamic_datasets_v1"}
PROVENANCE_FIELDS = (
    "data_classification",
    "classification",
    "source",
    "collection_batch",
    "time_granularity",
    "generation_version",
    "generator",
    "source_reference",
    "observed_at",
    "published_at",
    "data.source",
    "data.collection_batch",
)
SYSTEM_SETTING_KEYS = {
    "creation_date",
    "provided_name",
    "uuid",
    "version",
    "version.created",
    "version.upgraded",
    "history_uuid",
    "resize",
    "routing.allocation.initial_recovery._id",
}


class RecoveryError(RuntimeError):
    """A recovery operation failed without including secret or document content."""


def _body(response: Any) -> Any:
    return getattr(response, "body", response)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace(
        "+00:00", "Z"
    )


def _canonical_json(value: Any) -> str:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )


def _canonical_document(record_id: str, routing: str | None, source: dict) -> bytes:
    return (
        _canonical_json(
            {"_id": record_id, "_routing": routing, "_source": source}
        )
        + "\n"
    ).encode("utf-8")


def _document_digest(documents: Iterable[tuple[str, str | None, dict]]) -> str:
    ordered = sorted(documents, key=lambda row: (row[0], row[1] or ""))
    digest = hashlib.sha256()
    for record_id, routing, source in ordered:
        digest.update(_canonical_document(record_id, routing, source))
    return digest.hexdigest()


def _publication_version(index_name: str) -> str | None:
    marker = "__v_"
    return index_name.split(marker, 1)[1] if marker in index_name else None


def _nested_value(source: dict, dotted_path: str) -> Any:
    value: Any = source
    for part in dotted_path.split("."):
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def _provenance_coverage(sources: Iterable[dict]) -> dict:
    classification_counts: Counter[str] = Counter()
    field_counts: Counter[str] = Counter()
    total = 0
    for source in sources:
        total += 1
        classification = source.get(
            "data_classification", source.get("classification")
        )
        classification_counts[
            str(classification) if classification is not None else "<missing>"
        ] += 1
        for field in PROVENANCE_FIELDS:
            value = _nested_value(source, field)
            if value is not None and value != "":
                field_counts[field] += 1
    return {
        "document_count": total,
        "classification_counts": dict(sorted(classification_counts.items())),
        "field_presence_counts": dict(sorted(field_counts.items())),
    }


def _setting_body_for_create(flat_settings: dict[str, str]) -> dict:
    index_settings: dict[str, Any] = {}
    for key, value in flat_settings.items():
        if not key.startswith("index."):
            continue
        path = key[len("index.") :]
        if path in SYSTEM_SETTING_KEYS or path.startswith("blocks."):
            continue
        parts = path.split(".")
        current = index_settings
        for part in parts[:-1]:
            current = current.setdefault(part, {})
        current[parts[-1]] = value
    return {"index": index_settings} if index_settings else {}


def _block_settings(flat_settings: dict[str, str]) -> dict[str, str]:
    return {
        key: value
        for key, value in flat_settings.items()
        if key.startswith("index.blocks.")
    }


def _block_settings_body(flat_settings: dict[str, str]) -> dict:
    index_settings: dict[str, Any] = {}
    for key, value in flat_settings.items():
        if not key.startswith("index.blocks."):
            continue
        parts = key[len("index.") :].split(".")
        current = index_settings
        for part in parts[:-1]:
            current = current.setdefault(part, {})
        current[parts[-1]] = value
    return {"index": index_settings} if index_settings else {}


def _comparable_settings(flat_settings: dict[str, str]) -> dict[str, str]:
    comparable = {}
    for key, value in flat_settings.items():
        if not key.startswith("index."):
            continue
        path = key[len("index.") :]
        if path in SYSTEM_SETTING_KEYS:
            continue
        comparable[path] = value
    return dict(sorted(comparable.items()))


def _aliases_and_scope(
    profiles: list[dict],
    index_aliases: dict[str, dict],
) -> dict:
    registered_aliases = {
        name
        for profile in profiles
        for name in (profile.get("index"), profile.get("real_index"))
        if isinstance(name, str) and name
    } | DERIVED_ALIASES
    concrete_names = set(index_aliases)
    aliases: dict[str, list[dict]] = {}
    for index_name, metadata in index_aliases.items():
        for alias_name, options in (metadata.get("aliases") or {}).items():
            if alias_name in registered_aliases:
                aliases.setdefault(alias_name, []).append(
                    {"index": index_name, "options": options}
                )
    for targets in aliases.values():
        targets.sort(key=lambda target: target["index"])

    standalone = {
        profile["dataset_id"]
        for profile in profiles
        if profile["dataset_id"] in concrete_names
        and profile["dataset_id"] not in aliases
    }
    standalone.update(
        index_name for index_name in STANDALONE_INDICES if index_name in concrete_names
    )
    scope = {
        target["index"]
        for targets in aliases.values()
        for target in targets
    } | standalone
    if not scope:
        raise RecoveryError("No registered active project indices were found.")

    missing = sorted(
        name
        for name in registered_aliases
        if name not in aliases and name not in concrete_names
    )
    version_prefixes = tuple(
        sorted(name for name in registered_aliases if name)
    )
    historical = sorted(
        name
        for name in concrete_names - scope
        if any(name.startswith(prefix + "__v_") for prefix in version_prefixes)
    )
    other_indices = sorted(concrete_names - scope - set(historical))
    return {
        "registered_alias_names": sorted(registered_aliases),
        "aliases": dict(sorted(aliases.items())),
        "standalone_indices": sorted(standalone),
        "indices": sorted(scope),
        "missing_registered_targets": missing,
        "historical_indices": historical,
        "other_indices": other_indices,
    }


def _alias_summary(alias_definitions: dict[str, list[dict]]) -> dict[str, list[dict]]:
    summary = {}
    for alias, targets in sorted(alias_definitions.items()):
        summary[alias] = []
        for target in targets:
            options = target["options"]
            filter_hash = None
            if "filter" in options:
                filter_hash = hashlib.sha256(
                    _canonical_json(options["filter"]).encode("utf-8")
                ).hexdigest()
            summary[alias].append(
                {
                    "index": target["index"],
                    "filter_sha256": filter_hash,
                    "index_routing": options.get("index_routing"),
                    "search_routing": options.get("search_routing"),
                    "is_write_index": options.get("is_write_index"),
                    "is_hidden": options.get("is_hidden"),
                }
            )
    return summary


def _alias_state(client: Any, alias_names: list[str]) -> dict[str, list[dict]]:
    if not alias_names:
        return {}
    response = _body(client.indices.get_alias(index="*", name=alias_names))
    state: dict[str, list[dict]] = {}
    for index_name, metadata in response.items():
        for alias_name, options in (metadata.get("aliases") or {}).items():
            if alias_name in alias_names:
                state.setdefault(alias_name, []).append(
                    {"index": index_name, "options": options}
                )
    for targets in state.values():
        targets.sort(key=lambda target: target["index"])
    return dict(sorted(state.items()))


def _index_stats(client: Any, indices: list[str]) -> dict[str, dict]:
    if not indices:
        return {}
    response = _body(
        client.indices.stats(
            index=indices,
            metric=["docs", "indexing"],
        )
    )
    stats = {}
    for index_name in indices:
        item = response["indices"][index_name]
        primary = item["primaries"]
        settings_response = _body(
            client.indices.get_settings(
                index=index_name,
                flat_settings=True,
                include_defaults=False,
            )
        )
        settings = settings_response[index_name]["settings"]
        indexing = primary.get("indexing") or {}
        stats[index_name] = {
            "uuid": settings.get("index.uuid"),
            "document_count": int(primary.get("docs", {}).get("count", 0)),
            "index_total": int(indexing.get("index_total", 0)),
            "delete_total": int(indexing.get("delete_total", 0)),
            "noop_update_total": int(indexing.get("noop_update_total", 0)),
        }
    return stats


def _document_counts(client: Any, indices: list[str]) -> dict[str, int]:
    if not indices:
        return {}
    response = _body(client.indices.stats(index=indices, metric=["docs"]))
    return {
        index_name: int(
            response["indices"][index_name]["primaries"]["docs"]["count"]
        )
        for index_name in indices
    }


def _data_stream_names(client: Any) -> list[str]:
    response = _body(client.perform_request("GET", "/_data_stream"))
    return sorted(
        stream["name"] for stream in response.get("data_streams", [])
    )


def _capture_catalog(client: Any) -> tuple[dict, dict]:
    response = _body(client.indices.get_alias(index="*"))
    project = _aliases_and_scope(list_registered_datasets(), response)
    project["data_streams"] = _data_stream_names(client)
    return project, response


def _capture_index_metadata(client: Any, index_name: str) -> dict:
    mapping = _body(client.indices.get_mapping(index=index_name))[index_name][
        "mappings"
    ]
    settings = _body(
        client.indices.get_settings(
            index=index_name,
            flat_settings=True,
            include_defaults=False,
        )
    )[index_name]["settings"]
    return {"mapping": mapping, "settings": settings}


def _scan_documents(client: Any, index_name: str) -> list[tuple[str, str | None, dict]]:
    documents = []
    for hit in scan(client, index=index_name, query={"query": {"match_all": {}}}):
        source = hit.get("_source")
        record_id = hit.get("_id")
        if not isinstance(source, dict) or not isinstance(record_id, str):
            raise RecoveryError(
                f"Index '{index_name}' returned a document without a JSON source or id."
            )
        documents.append((record_id, hit.get("_routing"), source))
    return documents


def _artifact_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ensure_external_path(path: Path) -> Path:
    resolved = path.expanduser().resolve()
    try:
        resolved.relative_to(ROOT)
    except ValueError:
        return resolved
    raise RecoveryError("The recovery artifact must be outside the repository checkout.")


def _write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = tempfile.NamedTemporaryFile(
        mode="w",
        encoding="utf-8",
        newline="\n",
        prefix=path.name + ".",
        suffix=".tmp",
        dir=path.parent,
        delete=False,
    )
    temp_path = Path(handle.name)
    try:
        with handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2, sort_keys=True)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(str(temp_path), str(path))
    finally:
        if temp_path.exists():
            temp_path.unlink()


def _load_artifact(path: Path) -> tuple[dict, zipfile.ZipFile]:
    external_path = _ensure_external_path(path)
    if not external_path.is_file():
        raise RecoveryError("The recovery artifact does not exist.")
    try:
        archive = zipfile.ZipFile(external_path, "r")
        names = set(archive.namelist())
        if names != {MANIFEST_NAME, DOCUMENTS_NAME}:
            archive.close()
            raise RecoveryError("The recovery artifact has an unexpected file layout.")
        manifest = json.loads(archive.read(MANIFEST_NAME))
    except (OSError, zipfile.BadZipFile, json.JSONDecodeError) as exc:
        raise RecoveryError(
            f"The recovery artifact is unreadable ({type(exc).__name__})."
        ) from None
    if manifest.get("schema_version") != SCHEMA_VERSION:
        archive.close()
        raise RecoveryError("The recovery artifact schema version is unsupported.")
    return manifest, archive


def _source_records_for_index(archive: zipfile.ZipFile, index_name: str):
    with archive.open(DOCUMENTS_NAME, "r") as compressed:
        with gzip.GzipFile(fileobj=compressed, mode="rb") as stream:
            for line in stream:
                record = json.loads(line)
                if record["index"] == index_name:
                    yield record


def _record_from_artifact(record: dict) -> tuple[str, str | None, dict]:
    return record["id"], record.get("routing"), record["source"]


def _restore_index_name(prefix: str, source_index: str) -> str:
    return f"{prefix}__idx__{source_index}"


def _restore_alias_name(prefix: str, source_alias: str) -> str:
    return f"{prefix}__alias__{source_alias}"


def _valid_prefix(prefix: str) -> bool:
    return bool(re.fullmatch(r"[a-z0-9][a-z0-9_-]{2,45}", prefix))


def _check_destination_names(client: Any, index_names: list[str], alias_names: list[str]):
    collisions = []
    for name in index_names:
        if client.indices.exists(index=name) or client.indices.exists_alias(name=name):
            collisions.append(name)
    for name in alias_names:
        if client.indices.exists_alias(name=name) or client.indices.exists(index=name):
            collisions.append(name)
    if collisions:
        raise RecoveryError(
            "Restore destination name collision(s): " + ", ".join(sorted(set(collisions)))
        )


def create_backup(client: Any, output_path: Path, evidence_path: Path | None = None) -> dict:
    output_path = _ensure_external_path(output_path)
    if output_path.exists():
        raise RecoveryError("The requested recovery artifact path already exists.")
    output_path.parent.mkdir(parents=True, exist_ok=True)

    started = time.monotonic()
    health_before = _body(client.cluster.health())
    if health_before.get("status") != "green":
        raise RecoveryError("Elasticsearch must be green before backup acquisition.")
    cluster = _body(client.info())
    project, _ = _capture_catalog(client)
    scope_indices = project["indices"]
    stats_before = _index_stats(client, scope_indices)
    if set(stats_before) != set(scope_indices):
        raise RecoveryError("The active recovery scope changed during preflight.")
    metadata_before = {
        index_name: _capture_index_metadata(client, index_name)
        for index_name in scope_indices
    }

    index_records = []
    artifact_id = f"nexusops-es-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{os.urandom(4).hex()}"
    temp_document_path: Path | None = None
    temp_archive_path = output_path.with_name(output_path.name + ".tmp")
    if temp_archive_path.exists():
        raise RecoveryError("A temporary file already exists beside the requested artifact.")
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            suffix=".jsonl.gz",
            prefix="nexusops-recovery-",
            dir=output_path.parent,
            delete=False,
        ) as raw_documents:
            temp_document_path = Path(raw_documents.name)
            with gzip.GzipFile(fileobj=raw_documents, mode="wb", mtime=0) as compressed:
                for index_name in scope_indices:
                    documents = _scan_documents(client, index_name)
                    documents.sort(key=lambda row: (row[0], row[1] or ""))
                    ids = [(row[0], row[1] or "") for row in documents]
                    if len(ids) != len(set(ids)):
                        raise RecoveryError(
                            f"Index '{index_name}' returned duplicate id/routing pairs."
                        )
                    digest = hashlib.sha256()
                    sources = []
                    for record_id, routing, source in documents:
                        canonical = _canonical_document(record_id, routing, source)
                        digest.update(canonical)
                        sources.append(source)
                        line = {
                            "index": index_name,
                            "id": record_id,
                            "routing": routing,
                            "source": source,
                        }
                        compressed.write((_canonical_json(line) + "\n").encode("utf-8"))
                    metadata = metadata_before[index_name]
                    index_records.append(
                        {
                            "index": index_name,
                            "source_index_uuid": stats_before[index_name]["uuid"],
                            "publication_version": _publication_version(index_name),
                            "elasticsearch_version_created": metadata["settings"].get(
                                "index.version.created"
                            ),
                            "document_count": len(documents),
                            "document_sha256": digest.hexdigest(),
                            "mapping": metadata["mapping"],
                            "settings": metadata["settings"],
                            "mapping_sha256": hashlib.sha256(
                                _canonical_json(metadata["mapping"]).encode("utf-8")
                            ).hexdigest(),
                            "settings_sha256": hashlib.sha256(
                                _canonical_json(
                                    _comparable_settings(metadata["settings"])
                                ).encode("utf-8")
                            ).hexdigest(),
                            "provenance": _provenance_coverage(sources),
                        }
                    )

        alias_counts = {
            alias: int(_body(client.count(index=alias)).get("count", 0))
            for alias in sorted(project["aliases"])
        }
        graduate_alias = "university_graduates_synthetic"
        synthetic_graduate_count = None
        if graduate_alias in project["aliases"]:
            synthetic_graduate_count = int(
                _body(
                    client.count(
                        index=graduate_alias,
                        query={"term": {"data_classification": "synthetic"}},
                    )
                ).get("count", 0)
            )

        stats_after = _index_stats(client, scope_indices)
        metadata_after = {
            index_name: _capture_index_metadata(client, index_name)
            for index_name in scope_indices
        }
        project_after, _ = _capture_catalog(client)
        health_after = _body(client.cluster.health())
        if stats_before != stats_after:
            raise RecoveryError(
                "Source index UUID, document count, or write counters changed during acquisition."
            )
        if metadata_before != metadata_after:
            raise RecoveryError(
                "Source index mappings or explicit settings changed during acquisition."
            )
        if project != project_after:
            raise RecoveryError("Official aliases or active scope changed during acquisition.")
        if health_after.get("status") != "green":
            raise RecoveryError("Elasticsearch was not green after backup acquisition.")
        for record in index_records:
            if record["document_count"] != stats_before[record["index"]]["document_count"]:
                raise RecoveryError(
                    f"Scrolled document count disagreed with the source count for '{record['index']}'."
                )

        index_doc_counts = {
            record["index"]: record["document_count"] for record in index_records
        }
        historical_counts = _document_counts(client, project["historical_indices"])
        manifest = {
            "schema_version": SCHEMA_VERSION,
            "backup_id": artifact_id,
            "acquired_at_utc": _utc_now(),
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "cluster": {
                "name": cluster.get("cluster_name"),
                "uuid": cluster.get("cluster_uuid"),
                "version": cluster.get("version", {}).get("number"),
            },
            "health_before": health_before.get("status"),
            "health_after": health_after.get("status"),
            "scope": {
                "registry_profiles": [
                    {
                        "dataset_id": profile["dataset_id"],
                        "index": profile.get("index"),
                        "real_index": profile.get("real_index"),
                        "data_classification": profile.get("data_classification"),
                    }
                    for profile in list_registered_datasets()
                ],
                "active_indices": index_records,
                "standalone_indices": project["standalone_indices"],
                "official_aliases": project["aliases"],
                "missing_registered_targets": project["missing_registered_targets"],
                "excluded_historical_backing_indices": [
                    {
                        "index": index_name,
                        "document_count": historical_counts[index_name],
                    }
                    for index_name in project["historical_indices"]
                ],
                "excluded_historical_reason": (
                    "Inactive versioned backing indices are not targeted by a current "
                    "registered alias; they are retained for rollback and were not altered."
                ),
                "excluded_other_indices_reason": (
                    "Indices outside the registry, registered aliases, derived alias catalog, "
                    "and documented standalone project-index list are outside this project scope."
                ),
                "excluded_other_indices": [
                    {
                        "index": index_name,
                        "reason": (
                            "Elasticsearch/Kibana system-managed index."
                            if index_name.startswith(".")
                            else "No registered profile, official alias, derived catalog alias, "
                            "or documented standalone project-index reference."
                        ),
                    }
                    for index_name in project["other_indices"]
                ],
                "excluded_data_streams": [
                    {
                        "name": stream_name,
                        "reason": (
                            "Elasticsearch/Kibana-managed data stream outside the project "
                            "registry and official alias catalog."
                        ),
                    }
                    for stream_name in project["data_streams"]
                ],
                "active_index_count": len(index_records),
                "active_document_count": sum(index_doc_counts.values()),
                "active_alias_count": len(project["aliases"]),
                "active_alias_document_counts": alias_counts,
                "synthetic_graduate_count": {
                    "alias": graduate_alias,
                    "filter": {"term": {"data_classification": "synthetic"}},
                    "count": synthetic_graduate_count,
                },
                "alias_summary": _alias_summary(project["aliases"]),
            },
            "consistency": {
                "method": "Elasticsearch scroll snapshot per concrete index, plus before/after UUID, live count, index/delete/noop counters, mappings, explicit settings, official alias catalog, and cluster health checks.",
                "source_mutations_detected": False,
                "catalog_unchanged": True,
            },
        }
        with zipfile.ZipFile(
            temp_archive_path,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=6,
        ) as archive:
            archive.write(temp_document_path, arcname=DOCUMENTS_NAME)
            archive.writestr(
                MANIFEST_NAME,
                json.dumps(
                    manifest,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
            )
        with temp_archive_path.open("r+b") as stream:
            os.fsync(stream.fileno())
        os.replace(temp_archive_path, output_path)
    finally:
        if temp_document_path and temp_document_path.exists():
            temp_document_path.unlink()
        if temp_archive_path.exists():
            temp_archive_path.unlink()

    result = {
        "backup_id": artifact_id,
        "artifact_path": str(output_path),
        "artifact_sha256": _artifact_sha256(output_path),
        "acquired_at_utc": manifest["acquired_at_utc"],
        "elapsed_seconds": manifest["elapsed_seconds"],
        "cluster": manifest["cluster"],
        "health_before": manifest["health_before"],
        "health_after": manifest["health_after"],
        "scope": {
            "active_index_count": manifest["scope"]["active_index_count"],
            "active_document_count": manifest["scope"]["active_document_count"],
            "active_alias_count": manifest["scope"]["active_alias_count"],
            "active_alias_document_counts": alias_counts,
            "synthetic_graduate_count": synthetic_graduate_count,
            "indices": [
                {
                    "index": record["index"],
                    "source_index_uuid": record["source_index_uuid"],
                    "publication_version": record["publication_version"],
                    "elasticsearch_version_created": record[
                        "elasticsearch_version_created"
                    ],
                    "document_count": record["document_count"],
                    "document_sha256": record["document_sha256"],
                    "mapping_sha256": record["mapping_sha256"],
                    "settings_sha256": record["settings_sha256"],
                    "provenance": record["provenance"],
                }
                for record in index_records
            ],
            "standalone_indices": project["standalone_indices"],
            "aliases": _alias_summary(project["aliases"]),
            "missing_registered_targets": project["missing_registered_targets"],
            "excluded_historical_backing_indices": manifest["scope"][
                "excluded_historical_backing_indices"
            ],
            "excluded_historical_reason": manifest["scope"][
                "excluded_historical_reason"
            ],
            "excluded_other_indices_reason": manifest["scope"][
                "excluded_other_indices_reason"
            ],
            "excluded_other_indices": manifest["scope"][
                "excluded_other_indices"
            ],
            "excluded_data_streams": manifest["scope"][
                "excluded_data_streams"
            ],
        },
        "consistency": manifest["consistency"],
    }
    result["scope"]["excluded_historical_index_count"] = len(
        manifest["scope"]["excluded_historical_backing_indices"]
    )
    result["scope"]["excluded_historical_document_count"] = sum(
        item["document_count"]
        for item in manifest["scope"]["excluded_historical_backing_indices"]
    )
    result["scope"]["excluded_other_index_count"] = len(
        manifest["scope"]["excluded_other_indices"]
    )
    result["scope"]["excluded_data_stream_count"] = len(
        manifest["scope"]["excluded_data_streams"]
    )
    if evidence_path:
        result["evidence_created_at_utc"] = _utc_now()
        _write_json(evidence_path, result)
    return result


def _validate_recovery_lineage(client, archive, index_records):
    from tools.retained_sources import validate_record

    def validate(source):
        try:
            validate_record(source)
        except ValueError as exc:
            raise RecoveryError(str(exc)) from exc

    graduates = set()
    links = set()
    for record in index_records:
        index = record["index"]
        for artifact_record in _source_records_for_index(archive, index):
            _, _, source = _record_from_artifact(artifact_record)
            validate(source)
            graduate_id = source.get("graduate_id")
            if "course_graduate_records" in index:
                if not isinstance(graduate_id, str) or not graduate_id:
                    raise RecoveryError("Recovery link is missing its graduate_id.")
                links.add(graduate_id)
            elif "university_graduates" in index and graduate_id:
                graduates.add(graduate_id)

    # A linked graduate may also exist in the active, trusted graduate alias.
    # Check that source even when an archived copy supplies the same ID.
    linked = sorted(links)
    for start in range(0, len(linked), 250):
        batch = linked[start:start + 250]
        try:
            live = _body(client.search(
                index="university_graduates_synthetic",
                query={"terms": {"graduate_id": batch}},
                size=1000,
                track_total_hits=True,
                allow_partial_search_results=False,
                source_includes=["graduate_id", "program_id"],
            ))
        except Exception as exc:
            if getattr(exc, "status_code", None) == 404 and set(batch) <= graduates:
                continue
            raise RecoveryError("Cannot verify recovery link ownership against the active graduate alias.") from exc
        hits = live["hits"]["hits"]
        if live.get("timed_out") or live["hits"]["total"]["value"] != len(hits):
            raise RecoveryError("Active graduate lookup was incomplete.")
        resolved = set(graduates)
        for hit in hits:
            source = hit["_source"]
            validate(source)
            resolved.add(source["graduate_id"])
        missing = set(batch) - resolved
        if missing:
            raise RecoveryError(f"Recovery cannot resolve {len(missing)} linked graduate IDs from archive or active alias.")


def restore_backup(
    client: Any,
    artifact_path: Path,
    prefix: str,
    restore_report_path: Path | None = None,
) -> dict:
    if not _valid_prefix(prefix):
        raise RecoveryError(
            "Restore prefix must be 3-46 lowercase letters, digits, underscores, or hyphens."
        )
    manifest, archive = _load_artifact(artifact_path)
    started = time.monotonic()
    created_indices: list[str] = []
    created_aliases: list[str] = []
    index_records = manifest["scope"]["active_indices"]
    aliases = manifest["scope"]["official_aliases"]
    destination_indices = {
        record["index"]: _restore_index_name(prefix, record["index"])
        for record in index_records
    }
    destination_aliases = {
        alias: _restore_alias_name(prefix, alias) for alias in aliases
    }
    if any(len(name) > 255 for name in destination_indices.values()) or any(
        len(name) > 255 for name in destination_aliases.values()
    ):
        archive.close()
        raise RecoveryError("A generated restore resource name exceeds Elasticsearch limits.")
    try:
        _validate_recovery_lineage(client, archive, index_records)
        _check_destination_names(
            client,
            list(destination_indices.values()),
            list(destination_aliases.values()),
        )
        health_before = _body(client.cluster.health())
        official_before, _ = _capture_catalog(client)
        if health_before.get("status") != "green":
            raise RecoveryError(
                "Elasticsearch must be green before restoring the artifact."
            )
        deferred_block_settings = {}
        for record in index_records:
            source_index = record["index"]
            target_index = destination_indices[source_index]
            settings = _setting_body_for_create(record["settings"])
            client.indices.create(
                index=target_index,
                settings=settings,
                mappings=record["mapping"],
            )
            created_indices.append(target_index)
            pending = []
            count = 0
            digest = hashlib.sha256()
            for artifact_record in _source_records_for_index(archive, source_index):
                record_id, routing, source = _record_from_artifact(artifact_record)
                digest.update(_canonical_document(record_id, routing, source))
                action = {
                    "_op_type": "index",
                    "_index": target_index,
                    "_id": record_id,
                    "_source": source,
                }
                if routing is not None:
                    action["_routing"] = routing
                pending.append(action)
                count += 1
                if len(pending) >= 500:
                    _bulk_restore(client, pending, target_index)
                    pending.clear()
            if pending:
                _bulk_restore(client, pending, target_index)
            if count != record["document_count"] or digest.hexdigest() != record[
                "document_sha256"
            ]:
                raise RecoveryError(
                    f"Artifact count or digest failed integrity validation for '{source_index}'."
                )
            client.indices.refresh(index=target_index)
            block_settings = _block_settings(record["settings"])
            if block_settings:
                deferred_block_settings[target_index] = block_settings

        alias_actions = []
        for source_alias, targets in aliases.items():
            for target in targets:
                alias_actions.append(
                    {
                        "add": {
                            "index": destination_indices[target["index"]],
                            "alias": destination_aliases[source_alias],
                            **target["options"],
                        }
                    }
                )
        if alias_actions:
            client.indices.update_aliases(actions=alias_actions)
            created_aliases.extend(destination_aliases.values())

        for target_index, block_settings in deferred_block_settings.items():
            client.indices.put_settings(
                index=target_index,
                settings=_block_settings_body(block_settings),
            )

        current_catalog, _ = _capture_catalog(client)
        health_after = _body(client.cluster.health())
        if official_before["aliases"] != current_catalog["aliases"]:
            raise RecoveryError("Official alias definitions changed during restore.")
        if health_after.get("status") != "green":
            raise RecoveryError("Elasticsearch was not green after restore.")

        restored_uuids = {}
        for index_name in created_indices:
            settings_response = _body(
                client.indices.get_settings(
                    index=index_name,
                    flat_settings=True,
                    include_defaults=False,
                )
            )
            restored_uuids[index_name] = settings_response[index_name]["settings"][
                "index.uuid"
            ]
        report = {
            "restore_id": f"{prefix}-{os.urandom(4).hex()}",
            "created_at_utc": _utc_now(),
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "backup_id": manifest["backup_id"],
            "artifact_path": str(_ensure_external_path(artifact_path)),
            "artifact_sha256": _artifact_sha256(_ensure_external_path(artifact_path)),
            "prefix": prefix,
            "cluster": manifest["cluster"],
            "health_before": health_before.get("status"),
            "health_after": health_after.get("status"),
            "official_aliases_unchanged": True,
            "created_indices": [
                {
                    "source_index": source,
                    "restore_index": target,
                    "uuid": restored_uuids[target],
                }
                for source, target in destination_indices.items()
            ],
            "created_aliases": [
                {
                    "source_alias": source,
                    "restore_alias": target,
                    "targets": [
                        destination_indices[item["index"]]
                        for item in aliases[source]
                    ],
                }
                for source, target in destination_aliases.items()
            ],
            "created_by_this_restore": True,
        }
        if restore_report_path:
            _write_json(restore_report_path, report)
        return report
    except Exception as exc:
        _cleanup_exact_resources(
            client,
            created_indices,
            created_aliases,
            expected_uuids=None,
        )
        if isinstance(exc, RecoveryError):
            raise
        status = getattr(getattr(exc, "meta", None), "status", None)
        detail = f" ({type(exc).__name__}, HTTP {status})" if status else f" ({type(exc).__name__})"
        raise RecoveryError(
            "Restore failed; resources created by this invocation were removed" + detail + "."
        ) from None
    finally:
        archive.close()


def _bulk_restore(client: Any, actions: list[dict], index_name: str) -> None:
    _, errors = bulk(
        client,
        actions,
        raise_on_error=False,
        stats_only=False,
        refresh=False,
    )
    if errors:
        first = errors[0] if isinstance(errors, list) else errors
        operation = next(iter(first.values())) if isinstance(first, dict) and first else {}
        error = operation.get("error") or {}
        raise RecoveryError(
                f"Bulk restore into '{index_name}' failed for {len(errors) if isinstance(errors, list) else errors} document(s); "
            f"first status={operation.get('status')}, type={error.get('type', 'unknown')}."
        )


def _scan_digest_and_provenance(client: Any, index_name: str) -> tuple[int, str, dict]:
    documents = _scan_documents(client, index_name)
    return (
        len(documents),
        _document_digest(documents),
        _provenance_coverage(row[2] for row in documents),
    )


def verify_restore(
    client: Any,
    artifact_path: Path,
    restore_report_path: Path,
    evidence_path: Path | None = None,
) -> dict:
    restore_report = json.loads(restore_report_path.read_text(encoding="utf-8"))
    if restore_report.get("created_by_this_restore") is not True:
        raise RecoveryError("Restore report does not identify resources created by this tool.")
    manifest, archive = _load_artifact(artifact_path)
    if restore_report.get("backup_id") != manifest.get("backup_id"):
        archive.close()
        raise RecoveryError("Restore report and backup artifact identifiers do not match.")
    artifact_sha = _artifact_sha256(_ensure_external_path(artifact_path))
    if restore_report.get("artifact_sha256") != artifact_sha:
        archive.close()
        raise RecoveryError("The recovery artifact digest differs from the restored artifact.")
    started = time.monotonic()
    mismatches = []
    index_results = []
    aliases = manifest["scope"]["official_aliases"]
    alias_name_map = {
        row["source_alias"]: row["restore_alias"]
        for row in restore_report["created_aliases"]
    }
    index_name_map = {
        row["source_index"]: row["restore_index"]
        for row in restore_report["created_indices"]
    }
    prefix = restore_report["prefix"]
    expected_index_names = {
        record["index"]: _restore_index_name(prefix, record["index"])
        for record in manifest["scope"]["active_indices"]
    }
    expected_alias_names = {
        alias: _restore_alias_name(prefix, alias) for alias in aliases
    }
    if index_name_map != expected_index_names or alias_name_map != expected_alias_names:
        archive.close()
        raise RecoveryError(
            "Restore report destination names do not match the artifact scope and prefix."
        )
    health_before = _body(client.cluster.health())
    official_before, _ = _capture_catalog(client)
    try:
        for record in manifest["scope"]["active_indices"]:
            source_index = record["index"]
            target_index = index_name_map[source_index]
            count, digest, provenance = _scan_digest_and_provenance(
                client, target_index
            )
            mapping = _body(client.indices.get_mapping(index=target_index))[
                target_index
            ]["mappings"]
            settings = _body(
                client.indices.get_settings(
                    index=target_index,
                    flat_settings=True,
                    include_defaults=False,
                )
            )[target_index]["settings"]
            comparisons = {
                "document_count": count == record["document_count"],
                "document_id_content_digest": digest == record["document_sha256"],
                "mapping": mapping == record["mapping"],
                "settings": _comparable_settings(settings)
                == _comparable_settings(record["settings"]),
                "provenance_coverage": provenance == record["provenance"],
            }
            if not all(comparisons.values()):
                mismatches.append(
                    {
                        "resource": target_index,
                        "failed_comparisons": [
                            key for key, passed in comparisons.items() if not passed
                        ],
                    }
                )
            index_results.append(
                {
                    "source_index": source_index,
                    "restore_index": target_index,
                    "expected_document_count": record["document_count"],
                    "actual_document_count": count,
                    "expected_document_sha256": record["document_sha256"],
                    "actual_document_sha256": digest,
                    "expected_mapping_sha256": record["mapping_sha256"],
                    "actual_mapping_sha256": hashlib.sha256(
                        _canonical_json(mapping).encode("utf-8")
                    ).hexdigest(),
                    "expected_settings_sha256": record["settings_sha256"],
                    "actual_settings_sha256": hashlib.sha256(
                        _canonical_json(_comparable_settings(settings)).encode(
                            "utf-8"
                        )
                    ).hexdigest(),
                    "comparisons": comparisons,
                }
            )

        alias_results = []
        actual_aliases = _alias_state(client, list(alias_name_map.values()))
        expected_aliases = {
            alias_name_map[source_alias]: [
                {
                    "index": index_name_map[target["index"]],
                    "options": target["options"],
                }
                for target in targets
            ]
            for source_alias, targets in aliases.items()
        }
        alias_definitions_match = actual_aliases == expected_aliases
        if not alias_definitions_match:
            mismatches.append(
                {
                    "resource": "namespaced_alias_definitions",
                    "failed_comparisons": ["targets_or_filter_routing_write_options"],
                }
            )
        for source_alias, restored_alias in alias_name_map.items():
            expected_count = manifest["scope"]["active_alias_document_counts"][
                source_alias
            ]
            actual_count = int(
                _body(client.count(index=restored_alias)).get("count", 0)
            )
            passed = expected_count == actual_count
            if not passed:
                mismatches.append(
                    {
                        "resource": restored_alias,
                        "failed_comparisons": ["alias_query_count"],
                    }
                )
            alias_results.append(
                {
                    "source_alias": source_alias,
                    "restore_alias": restored_alias,
                    "expected_count": expected_count,
                    "actual_count": actual_count,
                    "count_match": passed,
                }
            )

        expected_graduate_count = manifest["scope"]["synthetic_graduate_count"][
            "count"
        ]
        graduate_alias = alias_name_map.get("university_graduates_synthetic")
        actual_graduate_count = None
        graduate_count_match = None
        if graduate_alias is not None and expected_graduate_count is not None:
            actual_graduate_count = int(
                _body(
                    client.count(
                        index=graduate_alias,
                        query={"term": {"data_classification": "synthetic"}},
                    )
                ).get("count", 0)
            )
            graduate_count_match = actual_graduate_count == expected_graduate_count
            if not graduate_count_match:
                mismatches.append(
                    {
                        "resource": graduate_alias,
                        "failed_comparisons": ["synthetic_graduate_count"],
                    }
                )

        official_after, _ = _capture_catalog(client)
        health_after = _body(client.cluster.health())
        official_aliases_unchanged = (
            official_before["aliases"] == official_after["aliases"]
        )
        if not official_aliases_unchanged:
            mismatches.append(
                {
                    "resource": "official_aliases",
                    "failed_comparisons": ["targets_or_options_changed"],
                }
            )
        if health_after.get("status") != "green":
            mismatches.append(
                {
                    "resource": "elasticsearch_cluster",
                    "failed_comparisons": ["health_not_green"],
                }
            )

        result = {
            "verified_at_utc": _utc_now(),
            "elapsed_seconds": round(time.monotonic() - started, 3),
            "backup_id": manifest["backup_id"],
            "restore_id": restore_report["restore_id"],
            "artifact_path": restore_report["artifact_path"],
            "artifact_sha256": restore_report["artifact_sha256"],
            "restore_prefix": restore_report["prefix"],
            "restore_elapsed_seconds": restore_report["elapsed_seconds"],
            "health_before": health_before.get("status"),
            "health_after": health_after.get("status"),
            "active_index_count": len(index_results),
            "active_document_count": sum(
                row["actual_document_count"] for row in index_results
            ),
            "indices": index_results,
            "aliases": alias_results,
            "alias_definitions_match": alias_definitions_match,
            "synthetic_graduate_count": {
                "alias": graduate_alias,
                "filter": {"term": {"data_classification": "synthetic"}},
                "expected": expected_graduate_count,
                "actual": actual_graduate_count,
                "match": graduate_count_match,
            },
            "official_aliases_unchanged": official_aliases_unchanged,
            "mismatches": mismatches,
            "overall": "PASS" if not mismatches else "FAIL",
            "cleanup": {"status": "PENDING"},
        }
        if evidence_path:
            _write_json(evidence_path, result)
        return result
    finally:
        archive.close()


def _cleanup_exact_resources(
    client: Any,
    index_names: list[str],
    alias_names: list[str],
    expected_uuids: dict[str, str] | None,
    expected_alias_targets: dict[str, list[str]] | None = None,
) -> dict:
    deleted_aliases = []
    for alias_name in alias_names:
        if client.indices.exists_alias(name=alias_name):
            state = _alias_state(client, [alias_name]).get(alias_name, [])
            target_indices = [target["index"] for target in state]
            allowed = set(index_names)
            expected_targets = (
                expected_alias_targets.get(alias_name)
                if expected_alias_targets is not None
                else None
            )
            if (
                not target_indices
                or any(index not in allowed for index in target_indices)
                or (
                    expected_targets is not None
                    and set(target_indices) != set(expected_targets)
                )
            ):
                raise RecoveryError(
                    f"Refusing cleanup because alias '{alias_name}' no longer matches the restore report."
                )
            client.indices.delete_alias(index=target_indices, name=alias_name)
            deleted_aliases.append(alias_name)
    deleted_indices = []
    for index_name in index_names:
        if not client.indices.exists(index=index_name):
            continue
        if expected_uuids and index_name in expected_uuids:
            actual = _index_stats(client, [index_name])[index_name]["uuid"]
            if actual != expected_uuids[index_name]:
                raise RecoveryError(
                    f"Refusing cleanup because restore index '{index_name}' was replaced."
                )
        client.indices.delete(index=index_name)
        deleted_indices.append(index_name)
    remaining = [
        name
        for name in index_names
        if client.indices.exists(index=name)
    ] + [
        name for name in alias_names if client.indices.exists_alias(name=name)
    ]
    if remaining:
        raise RecoveryError("Cleanup did not remove all exact restore resources.")
    return {
        "deleted_index_count": len(deleted_indices),
        "deleted_alias_count": len(deleted_aliases),
        "expected_index_count": len(index_names),
        "expected_alias_count": len(alias_names),
        "remaining_resources": [],
    }


def cleanup_restore(
    client: Any,
    restore_report_path: Path,
    verification_evidence_path: Path | None = None,
) -> dict:
    restore_report = json.loads(restore_report_path.read_text(encoding="utf-8"))
    if restore_report.get("created_by_this_restore") is not True:
        raise RecoveryError("Restore report does not identify resources created by this tool.")
    prefix = restore_report.get("prefix")
    if not isinstance(prefix, str) or not _valid_prefix(prefix):
        raise RecoveryError("Restore report contains an invalid namespace prefix.")
    index_rows = restore_report["created_indices"]
    alias_rows = restore_report["created_aliases"]
    if any(
        row["restore_index"] != _restore_index_name(prefix, row["source_index"])
        for row in index_rows
    ) or any(
        row["restore_alias"] != _restore_alias_name(prefix, row["source_alias"])
        for row in alias_rows
    ):
        raise RecoveryError(
            "Restore report resource names do not match its namespace prefix."
        )
    index_names = [row["restore_index"] for row in index_rows]
    alias_names = [row["restore_alias"] for row in alias_rows]
    expected_uuids = {
        row["restore_index"]: row["uuid"] for row in index_rows
    }
    expected_alias_targets = {
        row["restore_alias"]: row["targets"] for row in alias_rows
    }
    health_before = _body(client.cluster.health())
    official_before, _ = _capture_catalog(client)
    cleanup = _cleanup_exact_resources(
        client,
        index_names,
        alias_names,
        expected_uuids,
        expected_alias_targets,
    )
    official_after, _ = _capture_catalog(client)
    health_after = _body(client.cluster.health())
    unchanged = official_before["aliases"] == official_after["aliases"]
    health_green = (
        health_before.get("status") == "green"
        and health_after.get("status") == "green"
    )
    result = {
        "cleaned_at_utc": _utc_now(),
        **cleanup,
        "official_aliases_unchanged": unchanged,
        "official_aliases_before": _alias_summary(official_before["aliases"]),
        "official_aliases_after": _alias_summary(official_after["aliases"]),
        "cluster_health_before": health_before.get("status"),
        "cluster_health_after": health_after.get("status"),
        "status": "PASS" if unchanged and health_green else "FAIL",
    }
    if verification_evidence_path:
        evidence = json.loads(
            verification_evidence_path.read_text(encoding="utf-8")
        )
        evidence["cleanup"] = {"status": "PASS", **result}
        _write_json(verification_evidence_path, evidence)
    if not unchanged:
        raise RecoveryError("Official alias definitions changed during isolated cleanup.")
    if not health_green:
        raise RecoveryError("Elasticsearch was not green after isolated cleanup.")
    return result


def _client():
    from config import get_elasticsearch_client

    return get_elasticsearch_client()


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    backup = commands.add_parser("backup", help="Create a full logical project backup.")
    backup.add_argument("--output", type=Path, required=True)
    backup.add_argument("--evidence", type=Path)

    restore = commands.add_parser("restore", help="Restore an artifact into isolated names.")
    restore.add_argument("--artifact", type=Path, required=True)
    restore.add_argument("--prefix", required=True)
    restore.add_argument("--report", type=Path, required=True)

    verify = commands.add_parser("verify", help="Compare an isolated restore to its artifact.")
    verify.add_argument("--artifact", type=Path, required=True)
    verify.add_argument("--restore-report", type=Path, required=True)
    verify.add_argument("--evidence", type=Path, required=True)

    cleanup = commands.add_parser("cleanup", help="Delete only resources in a restore report.")
    cleanup.add_argument("--restore-report", type=Path, required=True)
    cleanup.add_argument("--verification-evidence", type=Path)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    client = _client()
    try:
        if args.command == "backup":
            result = create_backup(client, args.output, args.evidence)
        elif args.command == "restore":
            result = restore_backup(
                client,
                args.artifact,
                args.prefix,
                args.report,
            )
        elif args.command == "verify":
            result = verify_restore(
                client,
                args.artifact,
                args.restore_report,
                args.evidence,
            )
        else:
            result = cleanup_restore(
                client,
                args.restore_report,
                args.verification_evidence,
            )
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
        if args.command == "verify" and result["overall"] != "PASS":
            return 1
        return 0
    except Exception as exc:
        status = getattr(getattr(exc, "meta", None), "status", None)
        suffix = f", HTTP {status}" if status else ""
        print(
            json.dumps(
                {
                    "command": args.command,
                    "status": "FAIL",
                    "error_type": type(exc).__name__,
                    "error": (
                        str(exc)
                        if isinstance(exc, RecoveryError)
                        else "Operation failed; response details omitted."
                    ),
                    "http_status": status,
                    "detail": suffix,
                },
                ensure_ascii=False,
            )
        )
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
