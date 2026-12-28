"""One pooled market-skill calculation over all configured market sources.

Source-specific records are normalized here and then accumulated into the same
skill counters. Classification is retained as provenance and never filters
which records enter the calculation.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any, Iterable

from tools.computational_engine.skill_ids import canonical
from tools.dataset_registry import get_unified_market_sources


class UnifiedMarketAnalyticsError(RuntimeError):
    """The pooled market analysis could not read or normalize its inputs."""


def _values(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, (list, tuple, set)):
        return [item for item in value if isinstance(item, str) and item.strip()]
    return []


def _normalize_match_text(value: str) -> str:
    normalized = unicodedata.normalize("NFKC", value).casefold()
    normalized = normalized.translate(str.maketrans({"ي": "ی", "ى": "ی", "ك": "ک"}))
    normalized = normalized.replace("\u200c", " ").replace("\u200d", " ")
    normalized = re.sub(r"[_\-]+", " ", normalized)
    return " ".join(normalized.split())


def _skill_key(value: str) -> str:
    # Keep canonical punctuation such as hyphens, plus signs, and hash marks.
    return canonical(value.strip())


def _lexicon_pattern(label: str) -> re.Pattern[str] | None:
    normalized = _normalize_match_text(label)
    if len(normalized) < 2:
        return None
    body = re.escape(normalized).replace(r"\ ", r"\s+")
    return re.compile(r"(?<!\w)" + body + r"(?!\w)", re.UNICODE)


_IRAN_EVIDENCE_FIELDS = ("keywords_raw", "ad_title", "ad_text")
_EXPLICIT_DEMAND = re.compile(
    r"^\s+(?:(?:is|are)\s+)?(?P<label>required|preferred|الزامی|مزیت)(?!\w)",
    re.IGNORECASE,
)


def _source_spans(value: str):
    """Normalize source chunks while keeping offsets into the original phrase."""
    parts, offsets = [], []
    for match in re.finditer(r"[^\s_\-\u200c\u200d]+", value):
        normalized = _normalize_match_text(match.group())
        if not normalized:
            continue
        if parts:
            offsets.append((match.start(), match.start()))
        parts.append(normalized)
        for pos, char in enumerate(match.group()):
            # Use prefix lengths to accommodate Unicode expansion and composition.
            start = len(_normalize_match_text(match.group()[:pos]))
            end = len(_normalize_match_text(match.group()[:pos + 1]))
            if start == end and offsets:
                previous_start, _ = offsets[-1]
                offsets[-1] = (previous_start, match.start() + pos + 1)
            offsets.extend([(match.start() + pos, match.start() + pos + 1)] * max(0, end - start))
    return " ".join(parts), offsets


def _iran_skill_evidence(record, patterns):
    evidence = defaultdict(list)
    for field in _IRAN_EVIDENCE_FIELDS:
        for value in _values(record.get(field)):
            normalized, offsets = _source_spans(value)
            for skill, candidates in patterns.items():
                for pattern in candidates:
                    for match in pattern.finditer(normalized):
                        start = offsets[match.start()][0]
                        end = offsets[match.end() - 1][1]
                        kind = {"keywords_raw": "keyword_tag", "ad_title": "title_mention",
                                "ad_text": "unclassified"}[field]
                        if field == "ad_text":
                            explicit = _EXPLICIT_DEMAND.match(value[end:])
                            if explicit:
                                kind = ("required" if explicit["label"].casefold()
                                        in {"required", "الزامی"} else "preferred")
                                end += explicit.end()
                        item = {"source_field": field, "phrase": value[start:end], "kind": kind}
                        if item not in evidence[skill]:
                            evidence[skill].append(item)
    return evidence


def _scan_source(client: Any, source: dict[str, Any]) -> Iterable[dict[str, Any]]:
    from elasticsearch.helpers import scan

    query = {
        "query": {"match_all": {}},
        "_source": source["fields"],
    }
    for hit in scan(
        client,
        index=source["index"],
        query=query,
        allow_partial_search_results=False,
    ):
        row = hit.get("_source") or {}
        if isinstance(row, dict):
            yield row


def _require_sources(client: Any, sources: list[dict[str, Any]]) -> None:
    missing = []
    for source in sources:
        try:
            present = bool(client.indices.exists(index=source["index"]))
        except Exception as exc:
            raise UnifiedMarketAnalyticsError(
                f"Could not inspect configured market source '{source['source_id']}': {exc}"
            ) from exc
        if not present:
            missing.append(source["index"])
    if missing:
        raise UnifiedMarketAnalyticsError(
            "Required unified market inputs are unavailable: " + ", ".join(missing)
        )


def collect_market_skill_metrics(
    client: Any,
    *,
    sources: list[dict[str, Any]] | None = None,
    read_source=None,
    selected_skill: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Read all market inputs, normalize skill labels, and calculate one ranking.

    Posting documents contribute one observation per skill mention. The
    manually authored labor-market fixture contributes its recorded frequency
    as a weight and its recorded 0–5 demand score. Its rows are never counted
    as job advertisements.
    """
    sources = sources or get_unified_market_sources()
    if not sources:
        raise UnifiedMarketAnalyticsError("No unified market sources are configured.")
    if read_source is None:
        _require_sources(client, sources)
        read_source = lambda source: _scan_source(client, source)

    posting_frequency: Counter[str] = Counter()
    posting_records_by_skill: Counter[str] = Counter()
    display_labels: dict[str, Counter[str]] = defaultdict(Counter)
    lexicon_labels: dict[str, set[str]] = defaultdict(set)
    legacy_frequency: defaultdict[str, float] = defaultdict(float)
    legacy_score_mass: defaultdict[str, float] = defaultdict(float)
    legacy_record_count: Counter[str] = Counter()
    source_stats: dict[str, dict[str, Any]] = {}
    total_posting_records = 0

    # First pass reads structured posting skills and the aggregate fixture,
    # establishing the exact vocabulary used to inspect IranITJobs text.
    for source in sources:
        if source["source_id"] == "iranitjobs2021_real":
            continue
        stats = {
            "source": source["source_id"],
            "source_name": source["source_name"],
            "classification": source["classification"],
            "record_grain": source["grain"],
            "records_read": 0,
            "records_with_skill": 0,
        }
        source_stats[source["source_id"]] = stats

        if source["grain"] == "posting":
            for record in read_source(source):
                stats["records_read"] += 1
                total_posting_records += 1
                record_skills: set[str] = set()
                structured = _values(record.get("skills"))
                labels = structured or _values(record.get("raw_skill_labels"))
                for label in labels:
                    key = _skill_key(label)
                    if not key:
                        continue
                    record_skills.add(key)
                    lexicon_labels[key].add(label.strip())
                    display_labels[key][label.strip()] += 1
                if record_skills:
                    stats["records_with_skill"] += 1
                for skill in record_skills:
                    posting_frequency[skill] += 1
                    posting_records_by_skill[skill] += 1
                if selected_skill in record_skills:
                    stats["matching_records"] = stats.get("matching_records", 0) + 1
            continue

        if source["grain"] == "skill_demand_observation":
            for record in read_source(source):
                stats["records_read"] += 1
                labels = _values(record.get("skill"))
                if not labels:
                    continue
                label = labels[0]
                skill = _skill_key(label)
                if not skill:
                    continue
                try:
                    frequency = float(record.get("frequency", 0))
                    raw_score = record.get("demand_score")
                    if raw_score is None:
                        continue
                    score = float(raw_score)
                except (TypeError, ValueError, OverflowError):
                    continue
                if not math.isfinite(frequency) or frequency <= 0:
                    continue
                if not math.isfinite(score) or not 0 <= score <= 5:
                    continue
                legacy_frequency[skill] += frequency
                legacy_score_mass[skill] += score * frequency
                legacy_record_count[skill] += 1
                lexicon_labels[skill].add(label.strip())
                display_labels[skill][label.strip()] += 1
                stats["records_with_skill"] += 1
                if skill == selected_skill:
                    stats["matching_records"] = stats.get("matching_records", 0) + 1
                    stats["frequency_weight"] = stats.get("frequency_weight", 0) + frequency

    # Second pass uses exact normalized label matches over source text. It does
    # not infer synonyms or semantic similarity.
    iran_source = next(
        (source for source in sources if source["source_id"] == "iranitjobs2021_real"),
        None,
    )
    if iran_source is not None:
        stats = {
            "source": iran_source["source_id"],
            "source_name": iran_source["source_name"],
            "classification": iran_source["classification"],
            "record_grain": iran_source["grain"],
            "records_read": 0,
            "records_with_skill": 0,
        }
        stats["skill_evidence"] = []
        source_stats[iran_source["source_id"]] = stats
        patterns = {
            skill: tuple(
                pattern for label in labels
                if (pattern := _lexicon_pattern(label)) is not None
            )
            for skill, labels in lexicon_labels.items()
            if selected_skill is None or skill == selected_skill
        }
        for record in read_source(iran_source):
            stats["records_read"] += 1
            total_posting_records += 1
            matched = _iran_skill_evidence(record, patterns)
            if matched:
                stats["records_with_skill"] += 1
                if selected_skill is not None:
                    stats["matching_records"] = stats.get("matching_records", 0) + 1
            for skill, evidence in matched.items():
                if selected_skill is None:
                    stats["skill_evidence"].append({
                        "posting_id": record.get("posting_id"),
                        "source_row_number": record.get("source_row_number"),
                        "skill_id": skill,
                        "evidence": evidence,
                    })
                posting_frequency[skill] += 1
                posting_records_by_skill[skill] += 1

    # Every posting is a 0/5 observation for a given skill. The legacy fixture
    # contributes its explicit score weighted by its supplied frequency.
    # Both feed one pooled score; no source/classification result tables exist.
    all_skills = set(posting_frequency) | set(legacy_frequency)
    results = []
    for skill in all_skills:
        legacy_weight = legacy_frequency.get(skill, 0)
        denominator = total_posting_records + legacy_weight
        numerator = 5.0 * posting_frequency[skill] + legacy_score_mass.get(skill, 0)
        score = numerator / denominator if denominator else 0.0
        labels = display_labels.get(skill) or Counter({skill: 1})
        display, _ = min(labels.items(), key=lambda item: (-item[1], item[0].casefold()))
        results.append({
            "skill": display,
            "average_demand_score": round(score, 2),
            "total_frequency": round(posting_frequency[skill] + legacy_weight, 2),
            "record_count": posting_records_by_skill[skill] + legacy_record_count[skill],
        })

    results.sort(key=lambda row: (
        -row["average_demand_score"], -row["total_frequency"], row["skill"].casefold()
    ))
    ordered_sources = [source_stats[source["source_id"]] for source in sources]
    return results, ordered_sources


def get_top_market_skills(
    limit: int = 10,
    *,
    client: Any | None = None,
    include_sources: bool = False,
) -> dict[str, Any]:
    """Rank skills from one pooled analysis of real and synthetic inputs."""
    from config import get_elasticsearch_client

    limit = max(1, min(50, int(limit)))
    owns_client = client is None
    if client is None:
        client = get_elasticsearch_client()
    try:
        rows, sources = collect_market_skill_metrics(client)
        result = {
            "analysis": "top_market_skills",
            "limit": limit,
            "ranking_metric": "average_demand_score",
            "method": (
                "Pooled score on a 0-5 scale: posting-level skill mentions contribute 0/5 observations; "
                "recorded aggregate scores contribute weighted by their supplied frequency. "
                "total_frequency combines posting mentions and source-reported frequency values."
            ),
            "results": rows[:limit],
        }
        if include_sources:
            result["source_details"] = sources
        return result
    finally:
        if owns_client:
            client.close()
