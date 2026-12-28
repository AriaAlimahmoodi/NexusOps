from datetime import date

import pytest

from tools.computational_engine import monthly_demand

from tools.analytics_engine.field_resolver import FieldResolver
from tools.computational_engine.service import compute
from tools.dataset_registry import (
    canonical_mapping,
    get_operational_contract,
    resolve_scope,
    validate_dataset_field,
)
from tools.datasets.student_outcomes import DATASET_ID, academic_v2_mapping, outcomes_mapping
from tools.metric_registry import METRIC_ALIASES, METRIC_REGISTRY, get_metric
from tools.persian_ui import market_chat
from tools.semantic_relationships import (
    entity_key,
    get_relationship,
    glossary_term,
    list_relationships,
    relationship_key,
)


def test_scope_defaults_and_explicit_references():
    assert resolve_scope() == (
        "curriculum_catalog_national_real",
        "curriculum_program_rules_national_real",
        "course_skill_evidence_real",
        "job_postings_synthetic_iran_ce",
        "student_outcomes_synthetic_iran_ce",
    )
    assert resolve_scope("reference", dataset_id="job_postings", classification="real") == (
        "job_postings_real",
    )
    with pytest.raises(ValueError, match="outside operational"):
        resolve_scope(dataset_id="labor_market")
    with pytest.raises(ValueError, match="Unknown scope"):
        resolve_scope("all")
    with pytest.raises(ValueError, match="requires one"):
        resolve_scope("reference")
    with pytest.raises(ValueError, match="Select the operational scope"):
        resolve_scope("reference", dataset_id=DATASET_ID, classification="synthetic")


def test_academic_query_fields_share_the_live_mapping_and_preserve_ingest(monkeypatch):
    contract = get_operational_contract(DATASET_ID)
    assert len(contract["record_types"]) == 10
    properties = academic_v2_mapping()["properties"]
    monkeypatch.setattr("tools.analytics_engine.field_resolver.discover_dataset_schema",
                        lambda *args, **kwargs: {"actual_fields": {
                            name: {"types": [spec["type"]]} for name, spec in properties.items()
                        }})
    resolver = FieldResolver(DATASET_ID)
    for field in ("catalog_program_id", "degree_episode_id", "completed_on", "linked_prior_episode_id"):
        assert resolver.resolve_field(field, "filter").profile_type == properties[field]["type"]
        assert validate_dataset_field(DATASET_ID, field, "filter")
    assert canonical_mapping(DATASET_ID) == outcomes_mapping()
    assert "degree_episode_id" not in canonical_mapping(DATASET_ID)["properties"]
    assert "group_by" not in contract["fields"]["completed_on"]["roles"]
    with pytest.raises(ValueError, match="does not exist"):
        validate_dataset_field(DATASET_ID, "degree_episode_uuid", "filter")
    with pytest.raises(ValueError, match="does not support"):
        validate_dataset_field(DATASET_ID, "completed_on", "metric")
    contract["fields"]["completed_on"]["roles"].clear()
    assert get_operational_contract(DATASET_ID)["fields"]["completed_on"]["roles"]


def test_relationship_endpoints_use_registered_fields_and_require_exact_keys(monkeypatch):
    # This test covers static contracts and must not consult a live registry.
    monkeypatch.setattr("tools.dataset_registry.get_active_dynamic_relationship_contract",
                        lambda *args, **kwargs: None)
    for name in list_relationships():
        contract = get_relationship(name)
        for endpoint in (contract.left, contract.right):
            dataset = get_operational_contract(endpoint.dataset)
            assert endpoint.record_type in dataset["record_types"]
            assert set(endpoint.fields) <= dataset["fields"].keys()
    attempt = {"record_type": "academic_course_attempt", "catalog_program_id": "owning_program",
               "program_id": "enrollment_program", "course_id": "CSE-112"}
    assert relationship_key("attempt_catalog_course", "left", attempt) == ("owning_program", "CSE-112")
    assert entity_key("skill", {"skill_id": "PYTHON Programming"}) == ("python",)
    with pytest.raises(ValueError, match="Incomplete program_course"):
        entity_key("program_course", {"course_id": "CSE-112"})
    with pytest.raises(ValueError, match="Unsupported relationship"):
        get_relationship("posting_to_student")
    with pytest.raises(ValueError, match="side"):
        relationship_key("attempt_catalog_course", "inner", attempt)
    with pytest.raises(ValueError, match="requires record type"):
        relationship_key("attempt_catalog_course", "left", {**attempt, "record_type": "student_status"})
    with pytest.raises(ValueError, match="Incomplete relationship key"):
        relationship_key("episode_prior_path", "left", {"record_type": "academic_path", "person_id": "p"})
    assert glossary_term("missing") != glossary_term("zero")


def test_retained_metric_identities_versions_and_scopes():
    approved_v1 = {
        "demand_count", "demand_share", "recorded_share", "total_frequency", "record_count",
        "skill_frequency_ranking", "top_pair", "publication_years", "peak_year", "demand_growth",
        "market_frequency_share", "documented_course_coverage", "documented_market_curriculum_gap",
        "documented_content_alignment", "distinct_people", "mean_satisfaction_1_to_5",
        "documented_content_alignment_ranking", "documented_market_curriculum_gap_ranking",
        "employment", "employment_rate_pct_among_observed",
    }
    assert {key for key, contract in METRIC_REGISTRY.items() if contract.kind == "indicator"} == {
        (name, "1.0.0") for name in approved_v1
    } | {("average_demand_score", "2.0.0")}
    assert {key: contract.kind for key, contract in METRIC_REGISTRY.items()
            if contract.kind != "indicator"} == {
        ("demand_score", "2.0.0"): "component", ("row_count", "1.0.0"): "supporting",
    }
    reference_targets = (
        "job_postings_real", "job_postings_synthetic", "iranitjobs2021_market_real", "labor_market",
    )
    for (name, version), contract in METRIC_REGISTRY.items():
        assert contract.definition.version == version
        assert contract.definition.formula and contract.definition.unit
        assert contract.limitation and contract.implementation
        for dependency in contract.depends_on:
            assert dependency in METRIC_REGISTRY
        if name in {"total_frequency", "record_count"}:
            assert contract.scope == "reference"
            assert contract.source_aliases == reference_targets
            assert set(contract.source_aliases).isdisjoint(resolve_scope())
            assert ("labor_market", "frequency") in {
                (dataset, field) for dataset, fields in contract.required_fields for field in fields
            }
        else:
            assert contract.scope == "operational"
            assert set(contract.source_aliases) <= set(resolve_scope())
            for dataset, fields in contract.required_fields:
                assert set(fields) <= get_operational_contract(dataset)["fields"].keys()


def test_metric_alias_and_distinct_count_semantics():
    assert dict(METRIC_ALIASES) == {("posting_frequency", "1.0.0"): ("demand_count", "1.0.0")}
    assert get_metric("posting_frequency", "1.0.0") is get_metric("demand_count", "1.0.0")
    assert get_metric("demand_count", "1.0.0").definition.formula == "count scoped postings containing skill"
    assert get_metric("row_count", "1.0.0").definition.formula == "count scoped posting documents"
    weighted = get_metric("total_frequency", "1.0.0").definition
    records = get_metric("record_count", "1.0.0").definition
    assert weighted.unit == "weighted occurrences"
    assert weighted.formula == "round(matching posting occurrences + sum of eligible fixture frequency weights, 2)"
    assert records.unit == "contributing source records"
    assert records.formula == "matching posting records + count of eligible fixture observations for the skill"
    with pytest.raises(ValueError, match="Unknown metric"):
        get_metric("posting_frequency", "2.0.0")


def test_metric_denominators_and_dependencies():
    assert get_metric("demand_share", "1.0.0").denominator == "All scoped postings."
    assert get_metric("recorded_share", "1.0.0").denominator == "Scoped postings with indexed skills."
    assert get_metric("market_frequency_share", "1.0.0").denominator == "All deduplicated posting-skill occurrences."
    assert get_metric("employment_rate_pct_among_observed", "1.0.0").denominator == (
        "Observed follow-ups at the selected horizon."
    )
    peak = get_metric("peak_year", "1.0.0")
    assert peak.definition.unit == "publication year"
    assert peak.depends_on == (("publication_years", "1.0.0"),)
    assert peak.denominator is None
    average = get_metric("average_demand_score", "2.0.0")
    assert average.depends_on == (("demand_score", "2.0.0"),)
    assert get_metric("demand_score", "2.0.0").denominator == (
        "Unique postings with recorded skills in that publication month."
    )

    assert compute("demand_count", 3)["result"] == 3
    assert compute("demand_share", 2, 8)["result"] == 25
    assert compute("recorded_share", 2, 5)["result"] == 40
    assert compute("demand_growth", 10, 20)["result"] == 50
    assert compute("demand_share", 0, 0)["limitation"] == "zero_denominator"
    assert get_metric("average_demand_score", "2.0.0").denominator.startswith("Number of computable months")
    with pytest.raises(ValueError, match="Unknown metric"):
        get_metric("observed_alignment_percent", "1.0.0")
    with pytest.raises(ValueError, match="Unknown metric"):
        get_metric("demand_score", "1.0.0")

@pytest.mark.parametrize(("published", "expected"), [
    (["2024-01-01", "2023-02-01", "2024-03-01"], "2024"),
    (["2024-01-01", "2023-02-01"], "2023"),
    ([], None),
])
def test_peak_publication_year_counts_ties_and_empty_scope(monkeypatch, published, expected):
    def scan(_client, *, index, query, allow_partial_search_results):
        assert index == "job_postings_synthetic_iran_ce"
        assert query["_source"] == ["published_at"]
        assert not allow_partial_search_results
        return ({"_source": {"published_at": day}} for day in published)

    monkeypatch.setattr(market_chat, "scan", scan)
    evidence = market_chat.answer_scenario(object(), "در هر سال چند آگهی ثبت شد؟")["evidence"]
    assert evidence["row_count"] == len(published)
    assert evidence.get("peak_year") == expected
    assert sum(evidence.get("publication_years", {}).values()) == len(published)


def test_ranking_and_cooccurrence_deduplicate_skill_aliases_within_each_posting(monkeypatch):
    labels = [
        ["Python", "Python Programming", "SQL"],
        ["SQL", "python"],
        ["python", "linux"],
        ["Linux", "SQL"],
    ]

    def scan(_client, *, index, query, allow_partial_search_results):
        assert index == "job_postings_synthetic_iran_ce"
        assert query["_source"] == ["skills"]
        assert not allow_partial_search_results
        return ({"_source": {"skills": row}} for row in labels)

    monkeypatch.setattr(market_chat, "scan", scan)
    ranking = market_chat.answer_scenario(object(), "پنج مهارت اول")["evidence"]
    pair = market_chat.answer_scenario(object(), "پرتکرارترین جفت مهارت")["evidence"]
    assert ranking["metric"] == "skill_frequency_ranking"
    assert list(ranking["top_skills"].items()) == [("python", 3), ("sql", 3), ("linux", 2)]
    assert pair["top_pair"] == {"skills": ["python", "sql"], "posting_count": 2}
    assert ranking["row_count"] == pair["row_count"] == 4


def test_monthly_demand_deduplicates_and_weights_only_computable_months(monkeypatch):
    entries = [
        ("A", "2024-01-03", ["python", "python"]),
        ("A", "2024-01-03", ["python"]),
        ("B", "2024-01-09", ["linux"]),
        ("C", "2024-02-01", []),
        ("D", "2024-03-19", ["python"]),
    ]
    monkeypatch.setattr(monthly_demand, "scan", lambda *args, **kwargs: (
        {"_source": {"posting_id": posting, "published_at": published, "skills": skills}}
        for posting, published, skills in entries
    ))
    result = monthly_demand.monthly_demand(object(), "Python", date(2024, 1, 1), date(2024, 3, 1))
    assert [row["demand_score"] for row in result["months"]] == [50, None, 100]
    assert [row["denominator"] for row in result["months"]] == [2, 0, 1]
    assert result["average_demand_score"] == 75
    assert result["frequency"] == 2
