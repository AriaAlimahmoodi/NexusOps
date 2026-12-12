"""Versioned contracts for the retained operational calculations."""

from dataclasses import dataclass
from types import MappingProxyType

from tools.computational_engine.metric_definition import MetricDefinition
from tools.dataset_registry import get_operational_alias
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

    @property
    def source_aliases(self) -> tuple[str, ...]:
        return tuple(get_operational_alias(dataset) for dataset, _ in self.required_fields)


def _input(dataset, fields):
    return dataset, tuple(fields.split())


def _metric(unit, formula, inputs, denominator, limitation, implementation, version=V1):
    return MetricContract(MetricDefinition(version, unit, formula), inputs, denominator, limitation, implementation)


_MARKET = (_input(MARKET, "data_classification posting_id skills"),)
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
    "demand_growth": _metric("percent", "100 × (current share - previous share) / previous share",
                             (_input(MARKET, "data_classification published_at skills skill_count"),),
                             "Earlier month's all-posting demand share.",
                             _SCENARIO + " Empty months or a zero earlier share are undefined.",
                             _OP_METRICS + ".trend_report"),
    "demand_score": _metric("percent", "100 × distinct matching postings / distinct postings with recorded skills",
                            _MONTHLY, "Unique postings with recorded skills in that publication month.",
                            _SCENARIO, "tools.computational_engine.monthly_demand.monthly_demand", MONTHLY_VERSION),
    "average_demand_score": _metric("percent", "arithmetic mean of unrounded monthly demand scores with nonzero denominators",
                                    _MONTHLY, "Number of computable months; equal weight per month.",
                                    _SCENARIO, "tools.computational_engine.monthly_demand.monthly_demand", MONTHLY_VERSION),
    "posting_frequency": _metric("postings", "count scoped postings containing skill", _MARKET,
                                 None, _SCENARIO, _MARKET_CHAT + "._answer_named_skill"),
    "row_count": _metric("postings", "count scoped posting documents",
                             (_input(MARKET, "data_classification"),), None, _SCENARIO,
                             _MARKET_CHAT + ".answer_scenario"),
    "publication_years": _metric("postings per year", "count scoped posting documents by publication year",
                                 (_input(MARKET, "data_classification published_at"),), None, _SCENARIO,
                                 _MARKET_CHAT + ".answer_scenario"),
    "skill_frequency_ranking": _metric("postings per skill", "count each canonical skill once per posting; rank by descending count then skill ID",
                                       _MARKET, None, _SCENARIO, _MARKET_CHAT + ".answer_scenario"),
    "top_pair": _metric("postings per pair", "count unordered distinct skill pairs once per posting; keep the leading pair by count then ID",
                        _MARKET, None, _SCENARIO, _MARKET_CHAT + ".answer_scenario"),
    "market_frequency_share": _metric("percent", "100 × skill occurrences / all skill occurrences",
                                      _MARKET, "All deduplicated posting-skill occurrences.",
                                      _SCENARIO + " The denominator counts occurrences, which can exceed posting count.",
                                      _OP_METRICS + ".answer_metric"),
    "documented_course_coverage": _metric("percent", "100 × matched program-course pairs / program-course pairs",
                                          _COURSES, "Distinct national course memberships.",
                                          _MENTION, "tools.computational_engine.skill_comparison._curriculum"),
    "documented_market_curriculum_gap": _metric("percentage points", "market frequency share minus documented course coverage",
                                                 _MARKET + _COURSES,
                                                 "All posting-skill occurrences and all curriculum pairs, respectively.",
                                                 _SCENARIO + " " + _MENTION, _OP_METRICS + ".answer_metric"),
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

METRIC_REGISTRY = MappingProxyType({
    (name, contract.definition.version): contract for name, contract in _METRICS.items()
})


def get_metric(name: str, version: str) -> MetricContract:
    try:
        return METRIC_REGISTRY[name, version]
    except KeyError:
        raise ValueError(f"Unknown metric '{name}' or version '{version}'.") from None
