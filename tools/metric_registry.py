"""Versioned contracts for the retained operational calculations."""

from dataclasses import dataclass, replace
from types import MappingProxyType

from tools.computational_engine.metric_definition import MetricDefinition
from tools.dataset_registry import get_operational_alias, get_unified_market_sources
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.datasets.student_outcomes import DATASET_ID as OUTCOMES
from tools.semantic_relationships import CATALOG, EVIDENCE

V1 = "1.0.0"
MONTHLY_VERSION = "2.0.0"
_SCENARIO = "Synthetic scenario; results cannot estimate the observed national market."
_OUTCOME = "Synthetic scenario; results cannot estimate actual student outcomes."
_MENTION = "Documented syllabus mentions cannot establish teaching or proficiency."


@dataclass(frozen=True)
class MetricContract:
    definition: MetricDefinition
    required_fields: tuple[tuple[str, tuple[str, ...]], ...]
    denominator: str | None
    limitation: str
    implementation: str
    kind: str = "indicator"
    depends_on: tuple[tuple[str, str], ...] = ()
    reference_sources: tuple[str, ...] = ()

    @property
    def scope(self) -> str:
        return "reference" if self.reference_sources else "operational"

    @property
    def source_aliases(self) -> tuple[str, ...]:
        if self.reference_sources:
            return self.reference_sources
        return tuple(get_operational_alias(dataset) for dataset, _ in self.required_fields)


def _input(dataset, fields):
    return dataset, tuple(fields.split())


def _metric(unit, formula, inputs, denominator, limitation, implementation, version=V1, *,
            kind="indicator", depends_on=(), reference_sources=()):
    return MetricContract(
        MetricDefinition(version, unit, formula), inputs, denominator, limitation, implementation,
        kind=kind, depends_on=depends_on, reference_sources=reference_sources,
    )


_MARKET = (_input(MARKET, "data_classification posting_id skills"),)
_ANNUAL = (_input(MARKET, "data_classification published_at"),)
_POOL = get_unified_market_sources()
_POOL_INPUTS = tuple(dict.fromkeys((source["dataset_id"], tuple(source["fields"])) for source in _POOL))
_POOL_TARGETS = tuple(source["index"] for source in _POOL)
_POOL_CALCULATOR = "tools.computational_engine.reference_metrics.read_reference_metric"
_POOL_LIMITATION = "Explicit pooled reference scope with mixed sources and grains; results cannot estimate national vacancies."
_MONTHLY = (_input(MARKET, "data_classification posting_id published_at skills"),)
_COURSES = (
    _input(CATALOG, "program_id course_id record_type"),
    _input(EVIDENCE, "program_id course_id skill_id term_status review_status"),
)
_FOLLOWUP = (_input(OUTCOMES, "record_type person_id graduated_on horizon_months first_job_state"),)
_MARKET_CHAT = "tools.persian_ui.market_chat"
_OP_METRICS = "tools.operational_chat_metrics"
_OUTCOMES_CHAT = "tools.persian_ui.student_outcomes_chat"

_METRICS = {
    "demand_count": _metric("postings", "count scoped postings containing skill", _MARKET,
                            None, _SCENARIO, _MARKET_CHAT + "._answer_named_skill"),
    "demand_share": _metric("percent", "100 × matching postings / scoped postings", _MARKET,
                            "All scoped postings.", _SCENARIO, _MARKET_CHAT + "._answer_named_skill"),
    "recorded_share": _metric("percent", "100 × matching postings / postings with recorded skills", _MARKET,
                              "Scoped postings with indexed skills.", _SCENARIO, _MARKET_CHAT + "._answer_named_skill"),
    "total_frequency": _metric("weighted occurrences",
                               "round(matching posting occurrences + sum of eligible fixture frequency weights, 2)",
                               _POOL_INPUTS, None, _POOL_LIMITATION, _POOL_CALCULATOR,
                               reference_sources=_POOL_TARGETS),
    "record_count": _metric("contributing source records",
                            "matching posting records + count of eligible fixture observations for the skill",
                            _POOL_INPUTS, None, _POOL_LIMITATION, _POOL_CALCULATOR,
                            reference_sources=_POOL_TARGETS),
    "demand_growth": _metric("percent", "100 × (current share - previous share) / previous share",
                             (_input(MARKET, "data_classification published_at skills skill_count"),),
                             "Earlier month's all-posting demand share.",
                             _SCENARIO + " Empty months or a zero earlier share are undefined.",
                             "tools.computational_engine.service.read_demand_growth"),
    "demand_score": _metric("percent", "100 × distinct matching postings / distinct postings with recorded skills",
                            _MONTHLY, "Unique postings with recorded skills in that publication month.",
                            _SCENARIO + " A zero recorded denominator gives no monthly score.",
                            "tools.computational_engine.service.read_monthly_demand", MONTHLY_VERSION,
                            kind="component"),
    "average_demand_score": _metric("percent", "arithmetic mean of unrounded monthly demand scores with nonzero denominators",
                                    _MONTHLY, "Number of computable months; equal weight per month.",
                                    _SCENARIO + " An empty set of computable months gives no average.",
                                    "tools.computational_engine.service.read_monthly_demand", MONTHLY_VERSION,
                                    depends_on=(("demand_score", MONTHLY_VERSION),)),
    "row_count": _metric("postings", "count scoped posting documents",
                         (_input(MARKET, "data_classification"),), None, _SCENARIO,
                         _MARKET_CHAT + ".answer_scenario", kind="supporting"),
    "publication_years": _metric("postings per year", "count scoped posting documents by publication year",
                                 _ANNUAL, None, _SCENARIO,
                                 "tools.computational_engine.service.read_publication_years"),
    "peak_year": _metric("publication year",
                         "year with the largest posting count; choose the earliest year on ties",
                         _ANNUAL, None, _SCENARIO + " Empty results have no peak year.",
                         "tools.computational_engine.service.read_peak_year", depends_on=(("publication_years", V1),)),
    "skill_frequency_ranking": _metric("postings per skill", "count each canonical skill once per posting; rank by descending count then skill ID",
                                       _MARKET, None, _SCENARIO,
                                       "tools.computational_engine.service.read_skill_frequency_ranking"),
    "top_pair": _metric("postings per pair", "count unordered distinct skill pairs once per posting; keep the leading pair by count then ID",
                        _MARKET, None, _SCENARIO, _MARKET_CHAT + ".answer_scenario"),
    "market_frequency_share": _metric("percent", "100 × skill occurrences / all skill occurrences",
                                      _MARKET, "All deduplicated posting-skill occurrences.",
                                      _SCENARIO + " The denominator counts occurrences, which can exceed posting count.",
                                      "tools.computational_engine.service.read_market_frequency_share"),
    "documented_course_coverage": _metric("percent", "100 × matched program-course pairs / program-course pairs",
                                          _COURSES, "Distinct national course memberships.",
                                          _MENTION, "tools.computational_engine.service.read_documented_course_coverage"),
    "documented_market_curriculum_gap": _metric("percentage points", "market frequency share minus documented course coverage",
                                                 _MARKET + _COURSES,
                                                 "All posting-skill occurrences and all curriculum pairs, respectively.",
                                                 _SCENARIO + " " + _MENTION,
                                                 "tools.computational_engine.service.read_documented_market_curriculum_gap"),
    "documented_content_alignment": _metric("percent", "100 * matched documented skills / documented skills",
                                             (_input(CATALOG, "program_id course_id major course_name collection_batch record_type"),
                                              _input(EVIDENCE, "program_id course_id skill_id term_status source_phrase review_status"),
                                              _input(MARKET, "collection_batch skills posting_title data_classification")),
                                             "Distinct documented skills for one program-course pair.",
                                             _MENTION + " Missing course or market skills make alignment undefined.",
                                             "tools.computational_engine.course_alignment.evaluate"),
    "distinct_people": _metric("people", "count people by degree and status using last observed status as of date",
                               (_input(OUTCOMES, "record_type person_id observed_on record_id degree status"),),
                               None, _OUTCOME, _OUTCOMES_CHAT + "._status"),
    "mean_satisfaction_1_to_5": _metric("score out of 5", "sum latest course feedback scores / unique respondents",
                                        (_input(OUTCOMES, "record_type program_id course_id person_id observed_on record_id satisfaction_score"),
                                         _input(CATALOG, "program_id course_id")), "People with eligible recorded feedback.",
                                        _OUTCOME + " Feedback is self-reported.", _OUTCOMES_CHAT + "._feedback"),
    "employment": _metric("people per category", "count eligible, observed, employed, no job observed and missing per horizon; pending = cohort size minus eligible",
                                    _FOLLOWUP, None, _OUTCOME + " Missing follow-up is separate from no job observed.",
                                    _OUTCOMES_CHAT + "._employment"),
    "employment_rate_pct_among_observed": _metric("percent", "100 × observed employed / observed follow-ups",
                                                  _FOLLOWUP, "Observed follow-ups at the selected horizon.",
                                                  _OUTCOME + " First-job persistence is assumed by the simulation.",
                                                  _OUTCOMES_CHAT + "._employment"),
}

# Ranking uses the same approved per-item formulas and source contracts.
_METRICS["documented_content_alignment_ranking"] = replace(
    _METRICS["documented_content_alignment"],
    implementation="tools.computational_engine.metric_scroll.read_legacy_metric")
_METRICS["documented_market_curriculum_gap_ranking"] = replace(
    _METRICS["documented_market_curriculum_gap"],
    implementation="tools.computational_engine.service.read_documented_market_curriculum_gap_ranking")

METRIC_REGISTRY = MappingProxyType({
    (name, contract.definition.version): contract for name, contract in _METRICS.items()
})


METRIC_ALIASES = MappingProxyType({("posting_frequency", V1): ("demand_count", V1)})


def get_metric(name: str, version: str) -> MetricContract:
    key = (name, version)
    try:
        return METRIC_REGISTRY[METRIC_ALIASES.get(key, key)]
    except KeyError:
        raise ValueError(f"Unknown metric '{name}' or version '{version}'.") from None
