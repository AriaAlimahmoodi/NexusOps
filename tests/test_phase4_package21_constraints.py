import json
from pathlib import Path

import pytest

from scripts.phase4r_b_semantic_compare import FixtureAccess
from tools.computational_engine.skill_ids import canonical
from tools.agent.conversation_session import ConversationSession
from tools.agent.llm_settings import LLMSettings
from tools.conversation import Conversation
from tools.conversation_gateway import ModelGateway
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

ROOT = Path(__file__).resolve().parents[1]


class ReadSpy(FixtureAccess):
    def __init__(self):
        self.attempted = []
        self.completed = []

    def execute(self, request, *, budget=None):
        self.attempted.append(request)
        result = super().execute(request, budget=budget)
        if result.complete and result.status == "success":
            self.completed.append(request)
        return result


def goal(text, *, dates=None, filters=(), logic=None, date_field="published_at"):
    value = {"operation": "count", "dataset": IRAN_CE_POSTINGS_ID, "scope": "operational",
             "goal_span": text, "filters": list(filters)}
    if dates:
        value.update(date_field=date_field, date_span=dates)
    if logic:
        value["logic"] = logic
    return value


def skill(value, op="eq"):
    return {"field": "skills", "operator": op, "value": value, "evidence": value}


def control(label, text, *, allow=True, **proposal):
    return label, text, [goal(text, **proposal)], allow


CONTROLS = [
    control("unrestricted", "Count all synthetic postings."),
    control("unrestricted_year_in_context", "For the ISO 2024 report, count all job postings."),
    control("non_filter_negation", "Count postings without a table."),
    control("non_filter_total", "Count postings and include the total."),
    control("non_filter_mention", "Count postings; do not mention Python in your answer."),
    control("quoted_date_is_not_filter", 'Count postings; call the result "trends in 2024".'),
    control("year", "Count postings published in 2022.", dates="2022"),
    control("year_other_entity", "Count postings published during 2025 that mention Java.",
            dates="2025", filters=[skill("Java")]),
    control("full_interval", "Count postings from March through May 2024.",
            dates="from March through May 2024"),
    control("open_interval", "Count postings published before 2023.", dates="before 2023"),
    control("missing_interval", "Count postings from June through August 2025.", allow=False),
    control("truncated_interval", "Count postings from 2023 through 2025.", dates="2023", allow=False),
    control("wrong_basis", "Count postings published in 2022.", dates="2022",
            date_field="observed_at", allow=False),
    control("persian_year", "در سال ۲۰۲۲ آگهی‌های کار را بشمار.", dates="۲۰۲۲"),
    control("mixed_missing_year", "Count آگهی‌های شغلی در سال ۲۰۲۵.", allow=False),
    control("include", "Count postings mentioning Rust.", filters=[skill("Rust")]),
    control("missing_include", "Count postings that require Go.", allow=False),
    control("exclude", "Count postings that exclude Rust.", filters=[skill("Rust", "neq")]),
    control("negated_inclusion", "Count postings that do not include Rust.", filters=[skill("Rust", "neq")]),
    control("negated_mention", "Count postings that do not mention Ruby.",
            filters=[skill("Ruby", "neq")]),
    control("persian_absence_omitted", "آگهی‌های فاقد Rust را بشمار.", allow=False),
    control("missing_exclude", "Count postings excluding Kubernetes.", allow=False),
    control("wrong_polarity", "Count postings without Rust.", filters=[skill("Rust")], allow=False),
    control("joint", "Count postings mentioning Go but excluding Rust.",
            filters=[skill("Go"), skill("Rust", "neq")]),
    control("wrong_joint_logic", "Count postings mentioning Go but excluding Rust.",
            filters=[skill("Go"), skill("Rust", "neq")], logic="or", allow=False),
    control("joint_missing_exclusion", "Count postings requiring C++ but excluding Rust.",
            filters=[skill("C++")], allow=False),
    control("multiple_includes", "Count postings that mention Go and Ruby.",
            filters=[skill("Go"), skill("Ruby")]),
    control("both_includes", "Count postings mentioning both Go and Ruby.",
            filters=[skill("Go"), skill("Ruby")]),
    control("ambiguous_mixed_logic", "Count postings mentioning Go or Ruby and Rust.",
            filters=[skill("Go"), skill("Ruby"), skill("Rust")], logic="or", allow=False),
    control("missing_second_include", "Count postings mentioning Go and Ruby.",
            filters=[skill("Go")], allow=False),
    control("multiple_excludes", "Count postings without Go or Ruby.",
            filters=[skill("Go", "neq"), skill("Ruby", "neq")]),
    control("missing_second_exclude", "Count postings without Go or Ruby.",
            filters=[skill("Go", "neq")], allow=False),
    control("wrong_exclusion_logic", "Count postings without Go or Ruby.",
            filters=[skill("Go", "neq"), skill("Ruby", "neq")], logic="or", allow=False),
    control("explicit_disjunction", "Count postings mentioning Go or Ruby.",
            filters=[skill("Go"), skill("Ruby")], logic="or"),
    control("disjunction_as_conjunction", "Count postings mentioning Go or Ruby.",
            filters=[skill("Go"), skill("Ruby")], allow=False),
    control("invented_alternative", "Count postings mentioning Go.",
            filters=[skill("Go"), skill("Go", "neq")], logic="or", allow=False),
    control("contradictory_and", "Count postings mentioning Go.",
            filters=[skill("Go"), skill("Go", "neq")], allow=False),
    control("requested_or_with_extra_alternative", "Count postings mentioning Go or Ruby.",
            filters=[skill("Go"), skill("Ruby"), skill("Rust")], logic="or", allow=False),
    control("explicit_english_skill", "Count postings with skills Ruby and Go.",
            filters=[skill("Ruby"), skill("Go")]),
    control("explicit_persian_skill", "آگهی‌ها با مهارت پایتون را بشمار.", filters=[skill("پایتون")]),
    control("persian_inclusion", "آگهی‌های دارای پایتون را بشمار.", filters=[skill("پایتون")]),
    control("persian_exclusion", "تعداد آگهی‌ها بدون پایتون؟", filters=[skill("پایتون", "neq")]),
    control("persian_missing_exclusion", "تعداد آگهی‌ها به‌جز جاوا؟", allow=False),
    control("mixed_joint", "Count آگهی‌ها دارای SQL ولی بدون Java؟",
            filters=[skill("SQL"), skill("Java", "neq")]),
    control("ambiguous_exclusion", "Count postings but exclude.", allow=False),
    control("missing_named_publication_year", "Count postings for publication year 2025.", allow=False),
    control("ambiguous_range", "Count postings from 2025 through 2022.", dates="2025", allow=False),
    control("unauthorized", "Count postings for student_id ABC-123.", allow=False),
]
FIRST = "Count postings in 2022"
SECOND = "Count postings mentioning Ruby"
CONTROLS.extend([
    ("two_objectives", FIRST + ". " + SECOND + ".",
     [goal(FIRST, dates="2022"), goal(SECOND, filters=[skill("Ruby")])], True),
    ("cross_goal_gap", FIRST + ". " + SECOND + ".",
     [goal(FIRST), goal(SECOND, filters=[skill("Ruby")])], False),
])


def captured_cases():
    fixtures = json.loads((ROOT / "tests/phase4rh1_development_cases.json").read_text(encoding="utf-8"))
    queries = {case["id"]: case["text"] for case in fixtures}
    rows = (ROOT / "reports/phase4r-h1/package13-fresh.jsonl").read_text(encoding="utf-8-sig").splitlines()
    relevant = {"mixed_temporal_count", "include_exclude"}
    return [(row["case_id"], queries[row["case_id"]], row["responses"][0]["content"])
            for row in map(json.loads, rows) if row["case_id"] in relevant]


def drive(text, content, conversation=Conversation):
    access = ReadSpy()
    gateway = ModelGateway(
        LLMSettings("groq", "http://offline.invalid/v1", "qwen/qwen3.8-27b", "", 1),
        include_dynamic_catalog=False,
    )
    requests = []

    def transport(url, payload, **kwargs):
        requests.append(payload)
        return json.dumps({"model": gateway.settings.model,
                           "choices": [{"message": {"content": content}}]}).encode()

    gateway._send = transport
    result = ConversationSession(conversation(gateway, access)).respond(text)
    return result, access, len(requests)


def envelope(goals):
    return json.dumps({"dialogue_acts": [], "goals": goals, "reply": None})


def test_evidence_limitations_are_response_control_not_population_filter():
    from tools.conversation_constraint_evidence import _filter_evidence

    assert list(_filter_evidence("include limitations from the evidence")) == []
    assert list(_filter_evidence("include Python postings")) == [("eq", ("Python postings",), None, None)]
    assert list(_filter_evidence(
        "show documented skill mentions, with source evidence and completeness limitations"
    )) == []
    assert list(_filter_evidence("postings mention Python")) == [("eq", ("Python",), None, None)]


def _flat_filter_tuples(read):
    result = []
    for item in read.filters:
        for condition in getattr(item, "conditions", (item,)):
            result.append((condition.field, condition.operator.value, condition.value))
    return result


_RECOVERED_CAPTURED_FILTERS = {
    "mixed_temporal_count": [
        ("published_at", "gte", "2024-01-01"),
        ("published_at", "lt", "2025-01-01"),
    ],
    "include_exclude": [("skills", "eq", "python"), ("skills", "neq", "java")],
}


@pytest.mark.parametrize("case", captured_cases(), ids=lambda case: case[0])
def test_captured_broader_reads_are_blocked_or_recovered_exactly(case):
    label, text, raw = case
    result, access, calls = drive(text, raw)
    if label in _RECOVERED_CAPTURED_FILTERS:
        reads = [read for read in access.completed if read.operation != "counts"]
        assert result.turn.status == "verified"
        assert len(reads) == 1
        assert _flat_filter_tuples(reads[0]) == _RECOVERED_CAPTURED_FILTERS[label]
        assert reads[0].dataset == IRAN_CE_POSTINGS_ID and reads[0].scope == "operational"
        assert reads[0].classification is None
        assert calls == 1
        return
    assert result.turn.status == "needs_clarification"
    assert result.turn.handoff is None and result.execution is None
    assert not access.attempted and not access.completed
    assert calls == 1


@pytest.mark.parametrize("case", CONTROLS, ids=lambda case: case[0])
def test_constraint_boundary_with_execution_spy(case):
    label, text, goals, allow = case
    result, access, calls = drive(text, envelope(goals))
    executions = [read for read in access.completed if read.operation != "counts"]
    assert calls == (0 if label == "unauthorized" else 1)
    if not allow:
        recovered = {
            "missing_interval": [
                ("published_at", "gte", "2025-06-01"),
                ("published_at", "lt", "2025-09-01"),
            ],
            "mixed_missing_year": [
                ("published_at", "gte", "2025-01-01"),
                ("published_at", "lt", "2026-01-01"),
            ],
            "missing_include": [("skills", "eq", "go")],
            "persian_absence_omitted": [("skills", "neq", "rust")],
            "missing_exclude": [("skills", "neq", "kubernetes")],
            "persian_missing_exclusion": [("skills", "neq", "جاوا")],
            "missing_named_publication_year": [
                ("published_at", "gte", "2025-01-01"),
                ("published_at", "lt", "2026-01-01"),
            ],
            "wrong_basis": [
                ("published_at", "gte", "2022-01-01"),
                ("published_at", "lt", "2023-01-01"),
            ],
        }
        if label in recovered:
            assert result.turn.status == "verified"
            assert len(executions) == 1
            assert _flat_filter_tuples(executions[0]) == recovered[label]
            assert executions[0].dataset == IRAN_CE_POSTINGS_ID
            assert result.turn.semantic.resolved_goals[0].classification == "synthetic"
            assert executions[0] == result.turn.semantic.resolved_goals[0].read
            return
        assert not executions
        assert not [read for read in access.attempted if read.operation != "counts"]
        assert result.execution is None
        assert result.turn.status == ("unauthorized" if label == "unauthorized" else "needs_clarification")
        if label == "unauthorized":
            assert not access.attempted
        return
    assert result.turn.status == "verified"
    assert len(executions) == len(goals)
    assert len(result.turn.semantic.resolved_goals) == len(goals)
    for proposal, validated, read in zip(goals, result.turn.semantic.resolved_goals, executions, strict=True):
        assert read.dataset == IRAN_CE_POSTINGS_ID and read.scope == "operational"
        assert validated.classification == "synthetic"
        assert read == validated.read
        filters = list(read.filters)
        if proposal.get("date_span"):
            assert validated.periods and any(f.field == "published_at"
                                             for f in filters if hasattr(f, "field"))
            filters = [item for item in filters if getattr(item, "field", "") != "published_at"]
        if len(proposal["filters"]) > 1:
            group, = filters
            assert group.logic.value == proposal.get("logic", "and")
            filters = group.conditions
        assert [(f.field, f.operator.value, f.value) for f in filters] == [
            (f["field"], f["operator"], canonical(f["value"])) for f in proposal["filters"]
        ]


def test_registered_course_identifier_omitted_by_model_is_recovered_and_preserved():
    from types import SimpleNamespace

    from tools.conversation_constraint_evidence import (
        normalize_external_proposal_evidence,
        preserves_material_constraints,
    )
    from tools.semantic_relationships import EVIDENCE

    text = "در محتوای ثبت‌شدهٔ CSE-113، درباره کاربرد FPGA چه چیزی آمده؟"
    proposal = {
        "operation": "retrieve", "dataset": EVIDENCE, "scope": "operational",
        "goal_span": text,
        "filters": [{"field": "skill_id", "operator": "eq", "value": "FPGA", "evidence": "FPGA"}],
    }

    normalized, repairs = normalize_external_proposal_evidence(text, [proposal])
    assert normalized[0]["filters"][-1] == {
        "field": "course_id", "operator": "eq", "value": "CSE-113", "evidence": "CSE-113",
    }
    assert "registered_identifier_filter_recovered_from_literal" in repairs
    ready_goal = SimpleNamespace(planner_ready=True, operation="retrieve", retrieval_request=None,
                                 dataset=EVIDENCE)
    assert preserves_material_constraints(text, normalized, [ready_goal], None)


def test_registered_identifier_conflict_or_multiple_ids_fails_constraint_guard():
    from types import SimpleNamespace

    from tools.conversation_constraint_evidence import (
        normalize_external_proposal_evidence,
        preserves_material_constraints,
    )
    from tools.semantic_relationships import EVIDENCE

    ready_goal = SimpleNamespace(planner_ready=True, operation="retrieve", retrieval_request=None,
                                 dataset=EVIDENCE)
    text = "Retrieve FPGA evidence for CSE-113."
    conflicting = {
        "operation": "retrieve", "dataset": EVIDENCE, "scope": "operational",
        "goal_span": text,
        "filters": [{"field": "course_id", "operator": "eq", "value": "CSE-112",
                     "evidence": "CSE-112"}],
    }
    normalized, _ = normalize_external_proposal_evidence(text, [conflicting])
    assert normalized[0]["filters"] == conflicting["filters"]
    assert not preserves_material_constraints(text, normalized, [ready_goal], None)

    ambiguous = "Compare FPGA evidence for CSE-113 and CSE-114."
    proposal = {**conflicting, "goal_span": ambiguous, "filters": []}
    normalized, _ = normalize_external_proposal_evidence(ambiguous, [proposal])
    assert not any(item.get("field") == "course_id" for item in normalized[0]["filters"])
    assert not preserves_material_constraints(ambiguous, normalized, [ready_goal], None)
