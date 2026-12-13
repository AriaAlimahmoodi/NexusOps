"""Explicit, compute-only authorization for pooled reference metrics."""
from elasticsearch.helpers import scan

from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter, ElasticsearchAdapterError
from tools.computational_engine.metric_scroll import MetricScroll
from tools.computational_engine.skill_ids import canonical
from tools.dataset_registry import get_dataset_profile, get_unified_market_sources, resolve_scope
from tools.metric_registry import V1, get_metric
from tools.unified_market_analytics import collect_market_skill_metrics


def resolve_reference_sources(selection):
    if (not isinstance(selection, tuple) or not selection
            or any(not isinstance(item, tuple) or len(item) != 2
                   or any(not isinstance(part, str) for part in item) for item in selection)
            or len(set(selection)) != len(selection)):
        raise ValueError("Reference sources must be explicit, distinct dataset/classification pairs.")
    approved = {(row["dataset_id"], row["classification"]): row for row in get_unified_market_sources()}
    sources = []
    for key in selection:
        source = approved.get(key)
        if source is None or resolve_scope("reference", dataset_id=key[0], classification=key[1]) != (source["index"],):
            raise ValueError("Reference source is outside the approved metric pool.")
        sources.append(source)
    if all(source["source_id"] == "iranitjobs2021_real" for source in sources):
        raise ValueError("The text source requires an authorized structured lexicon source.")
    return sources


def read_reference_metric(access, name, skill, selection, *, budget):
    contract = get_metric(name, V1)
    if name not in {"total_frequency", "record_count"} or not isinstance(skill, str) or not skill.strip():
        raise ValueError("A pooled reference metric and explicit skill are required.")
    skill = canonical(skill)
    sources = resolve_reference_sources(selection)
    aliases = tuple(source["index"] for source in sources)
    unavailable = {"status": "unavailable", "result": None, "skill_id": skill,
                   "reference_aliases": aliases}
    adapter = getattr(access, "adapter", None)
    if not isinstance(adapter, ElasticsearchAdapter):
        return {**unavailable, "reason": "metric_scroll_unavailable"}
    transport = MetricScroll(adapter, budget, aliases)
    identities = {}
    targets = {}
    try:
        # Validate all mappings and authorized projections before opening any scan.
        for source in sources:
            alias = source["index"]
            keys = get_dataset_profile(source["dataset_id"])["document_id_fields"]
            mapping = adapter._v1_request(budget, lambda client, _: client.indices.get_mapping(index=alias))
            if len(mapping) != 1:
                return {**unavailable, "reason": "ambiguous_reference_target"}
            target, schema = next(iter(mapping.items()))
            properties = schema["mappings"]["properties"]
            required = {*source["fields"], *keys, "data_classification"}
            if not required <= properties.keys():
                return {**unavailable, "reason": "incomplete_reference_mapping"}
            identities[alias] = keys
            targets[alias] = target

        def read_source(source):
            alias = source["index"]
            keys = identities[alias]
            seen = set()
            projection = list(dict.fromkeys((*source["fields"], *keys, "data_classification")))
            for hit in scan(transport, index=alias, query={"query": {"match_all": {}}, "_source": projection}):
                row = hit["_source"]
                identity = tuple(row.get(field) for field in keys)
                if (row.get("data_classification") != source["classification"]
                        or any(not isinstance(value, str) or not value.strip() for value in identity)
                        or identity in seen or hit.get("_index") != targets[alias]):
                    raise ValueError("Unverified classification, target or record identity.")
                seen.add(identity)
                yield row

        rows, evidence = collect_market_skill_metrics(
            transport, sources=sources, read_source=read_source, selected_skill=skill)
        budget.check()
        for stats, source in zip(evidence, sources, strict=True):
            stats.pop("skill_evidence", None)
            matching = stats.setdefault("matching_records", 0)
            stats["weighted_occurrences"] = (matching if source["grain"] == "posting"
                                             else stats.pop("frequency_weight", 0))
            stats.update(alias=source["index"], target=targets[source["index"]], dataset=source["dataset_id"])
        value = next((row[name] for row in rows if canonical(row["skill"]) == skill), 0)
        return {"status": "computed", "result": value, "skill_id": skill, "evidence": evidence,
                "reference_aliases": aliases, "scope_limitation": contract.limitation}
    except ElasticsearchAdapterError as exc:
        return {**unavailable, "reason": exc.details.get("code", "incomplete_reference_read")}
    except (KeyError, TypeError, ValueError):
        return {**unavailable, "reason": "inconsistent_reference_evidence"}
    finally:
        transport.close()
