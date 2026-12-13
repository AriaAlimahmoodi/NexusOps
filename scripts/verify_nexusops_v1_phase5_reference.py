"""Independent read-only closure checks for the two reference metrics."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
import re

from elasticsearch.helpers import scan

from scripts.verify_nexusops_v1_phase3 import _reader
from scripts.verify_nexusops_v1_phase5_market_curriculum import _snapshot
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.agent.semantic_execution import SemanticExecution
from tools.analytical_access import AnalyticalAccess, ReadRequest
from tools.analytics_engine.models import FilterCondition, FilterOperator
from tools.computational_engine.skill_ids import canonical
from tools.conversation_semantics import GroundedEntity, SemanticRequest, ValidatedGoal
from tools.dataset_registry import get_unified_market_sources
from tools.metric_registry import V1, get_metric
from tools.unified_market_analytics import _normalize_match_text


def inventory(client, sources):
    result = {}
    for source in sources:
        name = source["index"]
        mapping = client.indices.get_mapping(index=name)
        reply = client.search(index=name, size=0, track_total_hits=True, allow_partial_search_results=False)
        if reply["timed_out"] or reply["_shards"]["failed"] or reply["hits"]["total"]["relation"] != "eq":
            raise RuntimeError("Independent source inventory incomplete.")
        result[name] = (reply["hits"]["total"]["value"],
                        hashlib.sha256(json.dumps(mapping, sort_keys=True).encode()).hexdigest())
    return result


def independent(client, sources, inventory_before):
    rows = {}
    for source in sources:
        alias = source["index"]
        values = [hit["_source"] for hit in scan(client, index=alias,
                  query={"query": {"match_all": {}}, "_source": source["fields"]},
                  allow_partial_search_results=False)]
        if len(values) != inventory_before[alias][0]:
            raise RuntimeError("Independent scan did not reconcile.")
        rows[alias] = values
    return rows


def expected(group, rows, skill):
    records, weights = Counter(), Counter()
    lexicon = set()
    for source in group:
        alias = source["index"]
        if source["source_id"] == "iranitjobs2021_real":
            continue
        for row in rows[alias]:
            if source["grain"] == "posting":
                labels = row.get("skills") or row.get("raw_skill_labels") or []
                if isinstance(labels, str):
                    labels = [labels]
                matched = [label for label in labels if canonical(label) == skill]
                weight = 1
            else:
                matched = [row["skill"]] if row.get("skill") and canonical(row["skill"]) == skill else []
                weight = row.get("frequency") or 0
                score = row.get("demand_score")
                if not math.isfinite(weight) or weight <= 0 or score is None or not 0 <= score <= 5:
                    continue
            if matched:
                records[alias] += 1
                weights[alias] += weight
                lexicon.update(map(_normalize_match_text, matched))
    patterns = [re.compile(r"(?<!\w)" + re.escape(label) + r"(?!\w)") for label in lexicon if len(label) >= 2]
    for source in group:
        if source["source_id"] != "iranitjobs2021_real":
            continue
        alias = source["index"]
        for row in rows[alias]:
            values = []
            for field in ("keywords_raw", "ad_title", "ad_text"):
                value = row.get(field) or []
                values.extend([value] if isinstance(value, str) else value)
            if any(pattern.search(_normalize_match_text(value)) for value in values for pattern in patterns):
                records[alias] += 1
                weights[alias] += 1
    return round(sum(weights.values()), 2), sum(records.values()), records, weights


def controller_request(group, skill):
    anchor = group[0]
    dataset, classification = anchor["dataset_id"], anchor["classification"]
    field = "skill" if anchor["grain"] == "skill_demand_observation" else "skills"
    selection = tuple((source["dataset_id"], source["classification"]) for source in group)
    goals = []
    for name in ("total_frequency", "record_count"):
        key = (name, V1)
        goals.append(ValidatedGoal(
            "analysis", "metric", dataset, classification, "reference",
            ReadRequest(dataset, "count", scope="reference", classification=classification, limit=25,
                        filters=(FilterCondition(field, FilterOperator.EQ, skill),)),
            entities=(GroundedEntity(skill, skill, dataset, field, "explicit-test-scope"),),
            metrics=(key,), status="deferred", metric_inputs=get_metric(*key).required_fields,
            reference_sources=selection,
        ))
    return SemanticRequest("1.0", "reference-closure", skill, "en", ("analysis",), "deferred",
                           "reference", None, (), (), (), (), (), (), resolved_goals=tuple(goals))


def verify(client):
    sources = get_unified_market_sources()
    before = inventory(client, sources)
    operational_before = _snapshot(client)
    rows = independent(client, sources, before)
    controller = SemanticExecution(AnalyticalAccess(ElasticsearchAdapter(client)))
    real, synthetic, iran, fixture = sources
    frequencies = Counter(canonical(label) for row in rows[real["index"]]
                          for label in set(row.get("skills") or []))
    high = frequencies.most_common(1)[0][0]
    low = min(frequencies, key=lambda skill: (frequencies[skill], skill))
    absent = next(f"acceptance-absent-{n}" for n in range(len(frequencies) + 1)
                  if f"acceptance-absent-{n}" not in frequencies)
    weighted = canonical(rows[fixture["index"]][0]["skill"])
    scenarios = [([real], low), ([synthetic], high), ([fixture], weighted),
                 ([real, iran], high), ([real, synthetic, fixture], high),
                 (sources, high), (sources, weighted), (sources, absent)]
    cases = []
    for group, skill in scenarios:
        frequency, count, source_counts, source_weights = expected(group, rows, skill)
        outcome = controller.execute(controller_request(group, skill))
        data = [step.read.data for step in outcome.steps]
        evidence_ok = len(data) == 2 and all(
            len(item.get("evidence", ())) == len(group) and all(
                row["matching_records"] == source_counts[row["alias"]]
                and math.isclose(row["weighted_occurrences"], source_weights[row["alias"]])
                for row in item["evidence"]
            ) for item in data
        )
        values = [item.get("result") for item in data]
        cases.append({"skill": skill, "sources": [source["index"] for source in group],
                      "expected": [frequency, count], "observed": values,
                      "records": dict(source_counts), "weights": dict(source_weights),
                      "status": outcome.status, "requests": outcome.requests,
                      "reason": data[-1].get("reason") if data else None,
                      "passed": outcome.complete and values == [frequency, count] and evidence_ok})
    operational_after = _snapshot(client)
    parity = {key: value == operational_after[key] and value["matches_accepted_baseline"]
              for key, value in operational_before.items()}
    after = inventory(client, sources)
    reference_parity = {key: value == after[key] for key, value in before.items()}
    return {"cases": cases, "operational_parity": parity, "reference_parity": reference_parity,
            "reference_counts": {alias: value[0] for alias, value in before.items()},
            "passed": all(case["passed"] for case in cases) and all(parity.values()) and all(reference_parity.values())}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--docker-reader", required=True)
    args = parser.parse_args()
    with _reader(args.docker_reader) as client:
        report = verify(client)
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["passed"] else 1)
