import json
import re
from datetime import datetime, timezone
import pytest
from tools.agent.llm_settings import LLMSettings
from tools.conversation_gateway import ModelGateway
from tools.conversation_semantics import interpret_period, resolve_goal
from tools.semantic_relationships import CATALOG, EVIDENCE
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET

NOW = datetime(2026,12,12,tzinfo=timezone.utc)

class Local(ModelGateway):
    def __init__(self, result):
        super().__init__(LLMSettings("ollama","http://localhost/v1","fixture","",1),
                         include_dynamic_catalog=False)
        self.result=result
    def _send(self,url,payload):
        self.payload=payload
        return json.dumps(self.result).encode()

def envelope(content, reason="stop"):
    return {"model":"fixture","done_reason":reason,"message":{"content":content}}


def test_active_dynamic_dataset_contract_is_normalized_before_prompt_construction(monkeypatch):
    import tools.dataset_registry as registry

    original_list = registry.list_registered_datasets
    dynamic = {
        "dataset_id": "nexusops_di7_test_real",
        "index": "nexusops_di7_test_real",
        "description": "Dynamic dataset with grain: one source record",
        "data_classification": "real",
        "fields": {"public_category": {"type": "keyword", "roles": ["filter", "group_by"]}},
        "query_targets": [{"classification": "real", "index": "nexusops_di7_test_real"}],
        "dynamic_contract": True,
        "contract_version": "1.0.0",
        "contract_digest": "a" * 64,
    }

    def list_datasets(*, include_dynamic=False, client=None):
        values = original_list(include_dynamic=False, client=client)
        return values + [dynamic] if include_dynamic else values

    monkeypatch.setattr(registry, "list_registered_datasets", list_datasets)
    gateway = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "fixture", "", 1))

    class StopBeforeProvider(Exception):
        pass

    payloads = []

    def stop_before_provider(_url, payload):
        payloads.append(payload)
        raise StopBeforeProvider

    monkeypatch.setattr(gateway, "_send", stop_before_provider)
    with pytest.raises(StopBeforeProvider):
        gateway.classify("Count records in the registered dynamic dataset")

    assert len(payloads) == 1
    prompt = payloads[0]["messages"][0]["content"]
    assert "nexusops_di7_test_real" in prompt
    assert '"classification":"real"' in prompt
    assert "public_category" in prompt


@pytest.mark.parametrize("text", [
    "How should I choose a learning path when I have limited time?",
    "How should I choose between a university course and a short skills course?",
    "چطور بین دوره دانشگاهی و دوره کوتاه مهارت‌آموزی انتخاب کنم؟",
])
def test_general_decision_advice_stays_dialogue_without_dataset_reads(text):
    from tools.conversation import Conversation

    reply = ("Start with your goal and current level, then compare time, cost, prerequisites, "
             "credibility, and how much practical work each option offers.")
    proposal = {"dialogue_acts": ["general"], "goals": [], "reply": reply}
    model = Local(envelope(json.dumps(proposal)))

    class Access:
        calls = 0

        def execute(self, _request):
            self.calls += 1
            raise AssertionError("General advice must not read a dataset.")

    access = Access()
    turn = Conversation(model, access).respond(text)
    system_prompt = model.payload["messages"][0]["content"]

    assert turn.status == "general"
    assert turn.response != reply
    assert any(cue in turn.response.casefold() for cue in ("but", "اما"))
    assert turn.semantic.resolved_goals == ()
    assert access.calls == 0
    assert "Choice/trade-off/pros-cons/learning-path advice is general" in system_prompt
    assert "A leading greeting is independent" in system_prompt
    assert "never map options to datasets" in system_prompt.casefold()
    assert "Dataset count is one count goal, filters optional" in system_prompt
    assert "One undivided record request uses one best dataset" in system_prompt


def test_general_advice_preserves_a_safe_modelled_tradeoff_without_dataset_evidence():
    from tools.conversation import Conversation

    text = "How should I choose between a university course and a short skills course?"
    reply = "A university course may cover more topics, while a short course focuses on specific skills."
    model = Local(envelope(json.dumps({"dialogue_acts": ["general"], "goals": [], "reply": reply})))
    turn = Conversation(model).respond(text)
    assert turn.status == "general"
    assert turn.response == reply
    assert not re.search(r"\d|[%٪]", turn.response)


def test_general_advice_recovers_from_an_invalid_model_goal_without_reading_data():
    from tools.conversation import Conversation

    text = "How should I choose between a university course and a short skills course?"
    proposal = {"dialogue_acts": [], "goals": [{
        "operation": "select", "dataset": CATALOG, "scope": "operational",
        "goal_span": text, "fields": ["course_name"], "metric": "demand_count",
    }], "reply": None}
    model = Local(envelope(json.dumps(proposal)))

    class Access:
        calls = 0

        def execute(self, _request):
            self.calls += 1
            raise AssertionError("Unrequested data access must not occur.")

    access = Access()
    turn = Conversation(model, access).respond(text)

    assert turn.status == "general"
    assert turn.semantic.resolved_goals == ()
    assert turn.response
    assert not re.search(r"\d|[%٪]", turn.response)
    assert access.calls == 0
    assert "unambiguous_general_advice_routed_without_data_read" in model.last_proposal_repairs


def test_general_advice_guard_keeps_explicit_registered_evidence_requests_analytical():
    from tools.conversation_gateway import _is_unambiguous_general_advice

    text = "How should I choose between courses based on employment rates in the registered data?"
    assert not _is_unambiguous_general_advice(text)

@pytest.mark.parametrize("operation", ["group", "rank"])
def test_grouped_proposals_preserve_temporal_slots(operation):
    text = "Group job postings by job field in 2021."
    goal = {"operation": operation, "dataset": MARKET, "scope": "operational",
            "goal_span": text, "keys": ["job_field"],
            "date_field": "published_at", "date_span": "2021"}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [goal], "reply": None})))
    assert model.classify(text).goals[0]["date_span"] == "2021"


def test_group_key_misplaced_in_duplicate_fields_slot_is_recovered_from_registered_request():
    text = "Group synthetic job postings by job field."
    proposal = {"dialogue_acts": [], "goals": [{
        "operation": "group", "dataset": MARKET, "scope": "operational",
        "goal_span": text, "fields": ["job_field"],
    }], "reply": None}
    model = Local(envelope(json.dumps(proposal)))

    result = model.classify(text)

    assert result.goals[0]["keys"] == ["job_field"]
    assert "fields" not in result.goals[0]
    assert "duplicate_group_key_projection_removed" in model.last_proposal_repairs
    assert model.last_semantic_diagnostics is None


@pytest.mark.parametrize(("fields", "text"), [
    (["job_title"], "Group synthetic job postings by job field."),
    (["job_field"], "Group synthetic job postings by job field and show the fields."),
])
def test_group_key_recovery_keeps_mismatched_or_explicit_projection_strict(fields, text):
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    normalized, repairs = normalize_proposal_evidence(text, [{
        "operation": "group", "dataset": MARKET, "scope": "operational",
        "goal_span": text, "fields": fields,
    }])

    assert normalized[0]["keys"] == ["job_field"]
    assert normalized[0]["fields"] == fields
    assert "duplicate_group_key_projection_removed" not in repairs


def test_date_field_without_period_cannot_become_unfiltered_count():
    text = "Count job postings published in 2021."
    goal = resolve_goal({"operation": "count", "intent": "count", "dataset": MARKET,
                         "scope": "operational", "goal_span": text,
                         "date_field": "published_at"}, text, NOW, None)
    assert not goal.planner_ready
    assert goal.issue == "date_unresolved"


def test_n8n_proposal_recovers_one_explicit_publication_period_before_handoff():
    from tools.conversation import Conversation

    text = "How many synthetic job postings were published in 2024?"
    raw_goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
                "goal_span": text}
    model = ModelGateway(LLMSettings("groq", "https://provider.invalid/openai/v1",
                                     "qwen/qwen3.8-27b", "test-only", 1),
                         include_dynamic_catalog=False)
    turn = Conversation(model, clock=lambda: NOW).respond_with_proposal(
        text, json.dumps({"dialogue_acts": [], "goals": [raw_goal], "reply": None})
    )

    assert turn.status == "ready"
    assert turn.model_call.proposal["goals"] == [{
        **raw_goal, "date_field": "published_at", "date_span": "2024",
    }]
    assert model.last_structured_proposal == [raw_goal]
    assert model.last_constraint_recovery == {"field": "published_at", "span": "2024"}
    assert {(item.field, item.operator.value, item.value) for item in turn.handoff.filters} == {
        ("published_at", "gte", "2024-01-01"), ("published_at", "lt", "2025-01-01"),
    }


@pytest.mark.parametrize("operator,value,ready", [
    ("eq", "2024-01-01 to 2024-12-31", True),
    ("eq", "2024-01-01 to 2024-11-30", False),
    ("neq", "2024-01-01 to 2024-12-31", False),
])
def test_n8n_publication_window_equality_requires_exact_literal_boundaries(operator, value, ready):
    from tools.conversation import Conversation

    text = "How many synthetic job postings were published in 2024?"
    proposal = {"dialogue_acts": ["clarification"], "reply": None, "goals": [{
        "operation": "count", "dataset": MARKET, "scope": "operational",
        "goal_span": "published in 2024", "filters": [{
            "field": "published_at", "operator": operator, "value": value, "evidence": "2024",
        }],
    }]}
    gateway = ModelGateway(LLMSettings("groq", "https://provider.invalid/openai/v1",
                                      "qwen/qwen3.8-27b", "test-only", 1),
                           include_dynamic_catalog=False)
    turn = Conversation(gateway, clock=lambda: NOW).respond_with_proposal(text, json.dumps(proposal))
    if ready:
        assert turn.status == "ready"
        assert {(item.field, item.operator.value, item.value) for item in turn.handoff.filters} == {
            ("published_at", "gte", "2024-01-01"), ("published_at", "lt", "2025-01-01"),
        }
    else:
        assert turn.handoff is None


def test_period_recovery_uses_registered_annual_posting_contract_and_keeps_other_sources_ambiguous():
    from tools.conversation_constraint_evidence import recover_unambiguous_period

    text = "Count synthetic job postings in 2024."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational", "goal_span": text}
    proposals, recovery = recover_unambiguous_period(text, [goal])
    assert proposals[0]["date_field"] == "published_at"
    assert proposals[0]["date_span"] == "2024"
    assert recovery == {"field": "published_at", "span": "2024"}

    ambiguous = goal | {"dataset": "course_skill_evidence",
                        "goal_span": "Count course skill evidence in 2024."}
    proposals, recovery = recover_unambiguous_period(
        "Count course skill evidence in 2024.", [ambiguous])
    assert proposals == [ambiguous]
    assert recovery is None

    publication = "Count postings published in 2024, and courses published in 2023."
    goals = [goal | {"goal_span": "Count postings published in 2024"},
             goal | {"goal_span": "courses published in 2023"}]
    proposals, recovery = recover_unambiguous_period(publication, goals)
    assert proposals == goals
    assert recovery is None

    dynamic = goal | {"dataset": "tenant_dynamic_source"}
    proposals, recovery = recover_unambiguous_period(
        "Count tenant records published in 2024.", [dynamic | {
            "goal_span": "Count tenant records published in 2024",
        }]
    )
    assert proposals == [dynamic | {"goal_span": "Count tenant records published in 2024"}]
    assert recovery is None


def test_period_recovery_corrects_a_conflicting_field_when_publication_cue_is_explicit():
    from tools.conversation_constraint_evidence import recover_unambiguous_period

    text = "Count job postings published in 2024."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "date_field": "observed_at", "date_span": "2024"}
    proposals, recovery = recover_unambiguous_period(text, [goal])
    assert proposals[0]["date_field"] == "published_at"
    assert proposals[0]["date_span"] == "2024"
    assert recovery == {"field": "published_at", "span": "2024"}


def test_external_published_period_corrects_unique_wrong_date_field_and_duplicate_year_filter():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "چند آگهی استخدام با پایتون در سال میلادی ۲۰۲۴ منتشر شده؟"
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "date_field": "observed_at", "date_span": "سال میلادی ۲۰۲۴",
            "filters": [
                {"field": "skills", "operator": "eq", "value": "python", "evidence": "python"},
                {"field": "activation_month", "operator": "eq", "value": "2024",
                 "evidence": "سال میلادی ۲۰۲۴"},
            ]}

    normalized, repairs = normalize_external_proposal_evidence(text, [goal])

    assert normalized[0]["date_field"] == "published_at"
    assert normalized[0]["date_span"] == "۲۰۲۴"
    assert normalized[0]["filters"] == [
        {"field": "skills", "operator": "eq", "value": "python", "evidence": "python"}
    ]
    assert "unambiguous_period_recovered" in repairs
    assert "model_month_expansion_removed_in_favor_of_date_range" in repairs


def test_external_short_goal_span_recovers_unique_published_calendar_year_only_when_literal_is_inside_goal():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "How many SQL job adverts were published in calendar year 2025?"
    proposal = {"operation": "count", "dataset": MARKET, "scope": "operational",
                "goal_span": "calendar year 2025",
                "filters": [{"field": "skills", "operator": "eq", "value": "SQL",
                             "evidence": "SQL"}]}
    normalized, repairs = normalize_external_proposal_evidence(text, [proposal])

    assert normalized[0]["date_field"] == "published_at"
    assert normalized[0]["date_span"] == "2025"
    assert normalized[0]["filters"] == proposal["filters"]
    assert "unambiguous_period_recovered" in repairs


def test_external_short_goal_span_does_not_recover_a_date_outside_its_literal_goal():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "Count SQL job adverts, and separately review publication year 2025."
    proposal = {"operation": "count", "dataset": MARKET, "scope": "operational",
                "goal_span": "Count SQL job adverts",
                "filters": [{"field": "skills", "operator": "eq", "value": "SQL",
                             "evidence": "SQL"}]}
    normalized, repairs = normalize_external_proposal_evidence(text, [proposal])

    assert "date_field" not in normalized[0]
    assert "date_span" not in normalized[0]
    assert "unambiguous_period_recovered" not in repairs


def test_ollama_period_pair_is_completed_from_one_literal_calendar_period():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "How many synthetic job postings were published in calendar year 2025?"
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "date_field": "published_at"}
    proposals, repairs = normalize_proposal_evidence(text, [goal])
    assert proposals[0]["date_field"] == "published_at"
    assert proposals[0]["date_span"] == "2025"
    assert "unambiguous_period_recovered" in repairs


def test_persian_calendar_year_is_detected_without_treating_catalog_name_as_output_format():
    from tools.conversation_constraint_evidence import _date_evidence, normalize_proposal_evidence
    from datetime import datetime, timezone

    text = "چند آگهی در سال میلادی ۲۰۲۴ منتشر شده؟"
    assert len(list(_date_evidence(text, datetime(2000, 1, 1, tzinfo=timezone.utc)))) == 1
    catalog = "شمار کل رکوردهای فهرست ملی دروس چندتاست؟"
    goal = {"operation": "count", "dataset": "national_curriculum_catalog", "scope": "operational",
            "goal_span": catalog, "filters": [], "format": "table"}
    normalized, repairs = normalize_proposal_evidence(catalog, [goal])
    assert "format" not in normalized[0]
    assert "unsupported_output_format_removed" in repairs


def test_ollama_model_output_with_incomplete_date_pair_is_recovered_before_validation():
    text = "How many synthetic job postings were published in calendar year 2025?"
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": "published in calendar year 2025", "date_field": "published_at"}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [goal], "reply": None})))
    result = model.classify(text)
    assert result.goals[0]["date_field"] == "published_at"
    assert result.goals[0]["date_span"] == "2025"
    assert model.last_semantic_diagnostics is None
    assert "unambiguous_period_recovered" in model.last_proposal_repairs


def test_model_expanded_month_buckets_do_not_replace_explicit_date_and_skill_constraints():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "How many SQL job adverts were published in calendar year 2025?"
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "date_field": "published_at", "date_span": "2025",
            "logic": "or", "filters": [
                {"field": "activation_month", "operator": "eq", "value": f"2025-{month:02d}",
                 "evidence": "calendar year 2025"} for month in range(1, 8)
            ] + [
                {"field": "activation_month", "operator": "neq", "value": "2025-12",
                 "evidence": "calendar year 2025"}
            ]}

    normalized, repairs = normalize_proposal_evidence(text, [goal])

    assert normalized[0]["date_field"] == "published_at"
    assert normalized[0]["date_span"] == "2025"
    assert normalized[0]["filters"] == [{"field": "skills", "operator": "eq",
                                           "value": "SQL", "evidence": "SQL"}]
    assert "model_month_expansion_removed_in_favor_of_date_range" in repairs
    assert "bare_posting_skill_recovered_from_model_field_error" in repairs


def test_model_month_exclusion_does_not_erase_a_user_skill_exclusion():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "Count job adverts without SQL in 2025."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "date_field": "published_at", "date_span": "2025",
            "filters": [{"field": "activation_month", "operator": "neq", "value": "2025-12",
                         "evidence": "in 2025"}]}

    normalized, repairs = normalize_proposal_evidence(text, [goal])

    assert normalized[0]["filters"] == [{"field": "skills", "operator": "neq",
                                           "value": "SQL", "evidence": "SQL"}]
    assert "model_month_expansion_removed_in_favor_of_date_range" in repairs
    assert "explicit_skill_filter_recovered_from_user_evidence" in repairs


def test_external_handoff_removes_catalog_echo_and_preserves_negative_skill_filter():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "تعداد آگهی‌هایی که SQL ندارند در سال میلادی ۲۰۲۳ چنده؟"
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "classification": "real", "classification_span": "2023",
            "date_field": "published_at", "date_span": "۲۰۲۳",
            "filters": [
                {"field": "source", "operator": "eq", "value": "iranitjobs2021_market",
                 "evidence": 'Reference datasets/classifications: {"iranitjobs2021_market": "real"}'},
                {"field": "skill_count", "operator": "neq", "value": "SQL", "evidence": "SQL"},
                {"field": "activation_month", "operator": "eq", "value": "2023-01",
                 "evidence": "activation_month"},
            ]}

    normalized, repairs = normalize_external_proposal_evidence(text, [goal])

    assert normalized[0]["filters"] == [{"field": "skills", "operator": "neq",
                                           "value": "SQL", "evidence": "SQL"}]
    assert "classification" not in normalized[0]
    assert {"reference_catalog_echo_removed_from_operational_filters",
            "model_month_expansion_removed_in_favor_of_date_range",
            "skill_filter_reconciled_to_registered_filter_field",
            "unsupported_classification_span_removed"} <= set(repairs)


@pytest.mark.parametrize("text", [
    "Count postings that do not contain SQL.",
    "Count postings that does not contain SQL.",
    "Count postings that did not contain SQL.",
    "Count postings that don't contain SQL.",
])
def test_english_do_not_contain_is_a_negative_filter_cue(text):
    from tools.conversation_constraint_evidence import _filter_evidence

    assert list(_filter_evidence(text)) == [("neq", ("SQL",), None, None)]


@pytest.mark.parametrize(("text", "value", "evidence"), [
    ("Count job postings that do not contain SQL in 2023.", "2023-01", "activation_month"),
    ("Count SQL job adverts published in calendar year 2025.", "2024-12", "calendar year 2025"),
])
def test_model_month_expansion_is_removed_when_evidence_is_invalid_or_only_repeats_range(
        text, value, evidence):
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "date_field": "published_at", "date_span": "2023" if "2023" in text else "2025",
            "filters": ([{"field": "skills", "operator": "neq", "value": "SQL", "evidence": "SQL"}]
                        if "do not contain SQL" in text else []) +
                       [{"field": "activation_month", "operator": "neq" if "SQL" not in text else "eq",
                         "value": value, "evidence": evidence}]}
    normalized, repairs = normalize_proposal_evidence(text, [goal])

    assert normalized[0]["filters"] == ([{"field": "skills", "operator": "neq",
                                           "value": "SQL", "evidence": "SQL"}]
                                         if "do not contain SQL" in text else [{"field": "skills", "operator": "eq",
                                                                                "value": "SQL", "evidence": "SQL"}])
    assert "model_month_expansion_removed_in_favor_of_date_range" in repairs


def test_month_filter_with_explicit_month_evidence_is_preserved():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "Count job postings published in January 2025."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "date_field": "published_at", "date_span": "January 2025",
            "filters": [{"field": "activation_month", "operator": "eq", "value": "2025-01",
                         "evidence": "January 2025"}]}

    normalized, repairs = normalize_proposal_evidence(text, [goal])

    assert normalized[0]["filters"] == goal["filters"]
    assert "model_month_expansion_removed_in_favor_of_date_range" not in repairs


def test_localized_skill_name_filter_uses_canonical_course_skill_identifier():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "شاهدهای مربوط به پایتون در سرفصل‌ها رو شمارش کن."
    goal = {"operation": "count", "dataset": "course_skill_evidence", "scope": "operational",
            "goal_span": text, "filters": [{"field": "skill_name_fa", "operator": "eq",
                                               "value": "پایتون", "evidence": "پایتون"}]}

    normalized, repairs = normalize_external_proposal_evidence(text, [goal])

    assert normalized[0]["filters"] == [{"field": "skill_id", "operator": "eq",
                                           "value": "پایتون", "evidence": "پایتون"}]
    assert repairs == ["localized_skill_name_reconciled_to_canonical_skill_id"]


def test_authenticated_proposal_handoff_applies_bounded_date_repair_without_second_model_call():
    text = "How many SQL job adverts were published in calendar year 2025?"
    proposal = {"dialogue_acts": [], "reply": None, "goals": [{
        "operation": "count", "dataset": MARKET, "scope": "operational", "goal_span": text,
        "date_field": "published_at", "date_span": "2025", "logic": "and",
        "filters": [
            {"field": "activation_month", "operator": "eq", "value": "2025-01",
             "evidence": "calendar year 2025"},
            {"field": "activation_month", "operator": "neq", "value": "2025-12",
             "evidence": "calendar year 2025"},
        ],
    }]}
    model = Local(envelope("{}"))

    result = model.classify_proposal(text, json.dumps(proposal))

    assert result.intents == ("count",)
    assert result.goals[0]["date_field"] == "published_at"
    assert result.goals[0]["date_span"] == "2025"
    assert result.goals[0]["filters"] == [{"field": "skills", "operator": "eq",
                                            "value": "SQL", "evidence": "SQL"}]
    assert "model_month_expansion_removed_in_favor_of_date_range" in model.last_proposal_repairs
    assert not hasattr(model, "payload")  # The handoff validates without a second inference.


def test_authenticated_proposal_handoff_removes_unrequested_count_slots_only():
    text = "Count the national curriculum catalogue."
    proposal = {"dialogue_acts": [], "reply": None, "goals": [{
        "operation": "count", "dataset": "national_curriculum_catalog", "scope": "operational",
        "goal_span": text, "keys": ["course_id"], "rank_by": "document_count",
    }]}
    model = Local(envelope("{}"))

    result = model.classify_proposal(text, json.dumps(proposal))

    assert result.intents == ("count",)
    assert "keys" not in result.goals[0]
    assert "rank_by" not in result.goals[0]
    assert {"unrequested_group_keys_removed", "unrequested_rank_parameter_removed"} <= set(
        model.last_proposal_repairs
    )
    assert not hasattr(model, "payload")


def test_authenticated_proposal_handoff_preserves_explicit_grouping_on_incompatible_count():
    text = "Count the national curriculum catalogue by degree level."
    proposal = {"dialogue_acts": [], "reply": None, "goals": [{
        "operation": "count", "dataset": "national_curriculum_catalog", "scope": "operational",
        "goal_span": text, "keys": ["degree_level"],
    }]}
    model = Local(envelope("{}"))

    with pytest.raises(ValueError, match="failed validation"):
        model.classify_proposal(text, json.dumps(proposal))

    assert model.last_semantic_diagnostics["code"] == "operation_incompatible_fields"
    assert model.last_semantic_diagnostics["fields"] == ["keys"]
    assert not hasattr(model, "payload")


def test_model_count_removes_only_fields_redundant_with_the_filter():
    text = "How many synthetic job postings list Python? Explain what that count represents and its limitations."
    proposal = {"dialogue_acts": [], "reply": "A count of matching postings.", "goals": [{
        "operation": "count", "dataset": MARKET, "scope": "operational",
        "goal_span": text, "fields": ["skills"],
        "filters": [{"field": "skills", "operator": "eq", "value": "Python",
                     "evidence": "Python"}],
    }]}
    model = Local(envelope(json.dumps(proposal)))

    result = model.classify(text)

    assert result.intents == ("count", "general") or result.intents == ("count",)
    assert "fields" not in result.goals[0]
    assert result.goals[0]["filters"] == proposal["goals"][0]["filters"]
    assert "redundant_count_filter_fields_removed" in model.last_proposal_repairs


def test_model_count_still_rejects_a_distinct_requested_projection():
    text = "Count synthetic job postings that list Python and include the job field in the result."
    proposal = {"dialogue_acts": [], "reply": None, "goals": [{
        "operation": "count", "dataset": MARKET, "scope": "operational",
        "goal_span": text, "fields": ["job_field"],
        "filters": [{"field": "skills", "operator": "eq", "value": "Python",
                     "evidence": "Python"}],
    }]}
    model = Local(envelope(json.dumps(proposal)))

    with pytest.raises(ValueError, match="failed validation"):
        model.classify(text)

    assert model.last_semantic_diagnostics["code"] == "operation_incompatible_fields"
    assert model.last_semantic_diagnostics["fields"] == ["fields"]


def test_external_count_proposal_keeps_redundant_projection_strict():
    text = "How many synthetic job postings list Python?"
    proposal = {"dialogue_acts": [], "reply": None, "goals": [{
        "operation": "count", "dataset": MARKET, "scope": "operational",
        "goal_span": text, "fields": ["skills"],
        "filters": [{"field": "skills", "operator": "eq", "value": "Python",
                     "evidence": "Python"}],
    }]}
    model = Local(envelope("{}"))

    with pytest.raises(ValueError, match="failed validation"):
        model.classify_proposal(text, json.dumps(proposal))

    assert model.last_semantic_diagnostics["code"] == "operation_incompatible_fields"
    assert not hasattr(model, "payload")


def test_literal_month_filter_is_preserved_when_date_span_is_present():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "Count SQL job adverts published in 2025-01."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "date_field": "published_at", "date_span": "2025-01",
            "filters": [{"field": "activation_month", "operator": "eq", "value": "2025-01",
                         "evidence": "2025-01"}]}

    normalized, repairs = normalize_proposal_evidence(text, [goal])

    assert normalized[0]["filters"] == goal["filters"]
    assert "model_month_expansion_removed_in_favor_of_date_range" not in repairs


def test_unrequested_group_and_rank_slots_are_removed_from_a_bare_count_only():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "Count the national curriculum catalogue."
    goal = {"operation": "count", "dataset": "national_curriculum_catalog",
            "scope": "operational", "goal_span": text, "keys": ["course_id"],
            "rank_by": "document_count"}

    normalized, repairs = normalize_proposal_evidence(text, [goal])

    assert "keys" not in normalized[0]
    assert "rank_by" not in normalized[0]
    assert {"unrequested_group_keys_removed", "unrequested_rank_parameter_removed"} <= set(repairs)


def test_requested_group_key_is_not_silently_removed_from_incompatible_count():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "Count the national curriculum catalogue by degree level."
    goal = {"operation": "count", "dataset": "national_curriculum_catalog",
            "scope": "operational", "goal_span": text, "keys": ["degree_level"]}

    normalized, repairs = normalize_proposal_evidence(text, [goal])

    assert normalized[0]["keys"] == ["degree_level"]
    assert "unrequested_group_keys_removed" not in repairs


def test_unrequested_group_metric_is_removed_but_explicit_metric_is_preserved():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "national curriculum رو by course_type گروه‌بندی کن."
    goal = {"operation": "group", "dataset": "national_curriculum_catalog",
            "scope": "operational", "goal_span": text, "keys": ["course_type"],
            "metric": "demand_count"}
    normalized, repairs = normalize_external_proposal_evidence(text, [goal])
    assert "metric" not in normalized[0]
    assert "unrequested_group_metric_removed" in repairs

    explicit = "Group courses by type and average satisfaction."
    goal = {"operation": "group", "dataset": "national_curriculum_catalog",
            "scope": "operational", "goal_span": explicit, "keys": ["course_type"],
            "metric": "mean_satisfaction_1_to_5"}
    normalized, repairs = normalize_external_proposal_evidence(explicit, [goal])
    assert normalized[0]["metric"] == "mean_satisfaction_1_to_5"
    assert "unrequested_group_metric_removed" not in repairs


def test_missing_group_key_recovers_only_one_exact_registered_field():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "national curriculum رو by course_type گروه‌بندی کن."
    goal = {"operation": "group", "dataset": "national_curriculum_catalog",
            "scope": "operational", "goal_span": text}
    normalized, repairs = normalize_external_proposal_evidence(text, [goal])
    assert normalized[0]["keys"] == ["course_type"]
    assert "exact_registered_group_key_recovered" in repairs

    vague = "Group the national curriculum catalog."
    goal = {"operation": "group", "dataset": "national_curriculum_catalog",
            "scope": "operational", "goal_span": vague}
    normalized, repairs = normalize_external_proposal_evidence(vague, [goal])
    assert "keys" not in normalized[0]
    assert "exact_registered_group_key_recovered" not in repairs


def test_single_goal_evidence_normalization_repairs_only_safe_metadata():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "What is the total number of synthetic vacancy records?"
    goal = {"operation": "count", "dataset": MARKET, "scope": "reference",
            "goal_span": "total", "format": "table"}
    proposals, repairs = normalize_proposal_evidence(text, [goal])
    assert proposals == [{"operation": "count", "dataset": MARKET,
                          "scope": "operational", "goal_span": text}]
    assert {"goal_span_from_single_request", "unsupported_reference_scope_defaulted",
            "unsupported_output_format_removed"} <= set(repairs)


def test_evidence_normalizer_preserves_explicit_negation_and_unresolved_filter_values():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence, _filter_evidence

    text = "job posting هایی که Linux ندارند را count کن."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": "Linux", "filters": [{"field": "skills", "operator": "neq",
              "value": "Linux", "evidence": "skill"}]}
    proposals, repairs = normalize_proposal_evidence(text, [goal])
    assert proposals[0]["filters"][0] == {"field": "skills", "operator": "neq",
                                              "value": "Linux", "evidence": "Linux"}
    assert list(_filter_evidence(text))[0][0:2] == ("neq", ("Linux",))
    assert "filter_evidence_from_literal_value" in repairs

    unsupported = [{**goal, "filters": [{"field": "job_title", "operator": "eq",
                    "value": "SQL Developer", "evidence": "job_title"}]}]
    result, _ = normalize_proposal_evidence("How many SQL job adverts?", unsupported)
    assert result[0]["filters"][0]["value"] == "SQL Developer"


def test_projection_recovery_requires_exact_registered_field_and_projection_cue():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "From job postings only posting_title retrieve."
    goal = {"operation": "retrieve", "dataset": MARKET, "scope": "operational",
            "goal_span": "posting_title"}
    proposals, repairs = normalize_proposal_evidence(text, [goal])
    assert proposals[0]["operation"] == "select"
    assert proposals[0]["fields"] == ["posting_title"]
    assert "projection_from_registered_field_alias" in repairs

    ambiguous = "Retrieve job postings mentioning posting_title."
    no_projection, _ = normalize_proposal_evidence(ambiguous, [goal | {"goal_span": ambiguous}])
    assert "fields" not in no_projection[0]


def test_semantic_normalizer_removes_unrequested_limits_and_grounds_translated_skill_alias():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "تعداد آگهی‌هایی که پایتون دارند چقدر است؟"
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "limit": 100, "limit_span": "fs",
            "filters": [{"field": "skills", "operator": "eq", "value": "Python",
                         "evidence": "skill"}]}
    proposals, repairs = normalize_proposal_evidence(text, [goal])
    assert "limit" not in proposals[0] and "limit_span" not in proposals[0]
    assert proposals[0]["filters"][0]["value"] == "پایتون"
    assert proposals[0]["filters"][0]["evidence"] == "پایتون"
    assert {"unsupported_result_limit_removed", "skill_alias_from_literal_source"} <= set(repairs)


def test_semantic_normalizer_does_not_invent_dialogue_clarification_or_drop_grounded_act():
    from tools.conversation_constraint_evidence import normalize_dialogue_acts

    acts, repairs = normalize_dialogue_acts("How many job postings were published in 2024?",
                                            ["clarification"])
    assert acts == []
    assert repairs == ["unsupported_dialogue_acts_removed"]
    acts, repairs = normalize_dialogue_acts("سلام، تعداد آگهی‌ها را بگو.", ["greeting", "clarification"])
    assert acts == ["greeting"]
    assert repairs == ["unsupported_dialogue_acts_removed"]
    acts, repairs = normalize_dialogue_acts("آگهی‌ها را گروه‌بندی کن.", ["greeting"],
                                            has_analytical_goals=True)
    assert acts == []
    assert repairs == ["unsupported_dialogue_acts_removed"]


def test_semantic_normalizer_recovers_leading_greeting_with_an_analytical_goal():
    from tools.conversation_constraint_evidence import normalize_dialogue_acts

    acts, repairs = normalize_dialogue_acts(
        "Hello, count the registered national program rules.", [], has_analytical_goals=True,
    )
    assert acts == ["greeting"]
    assert repairs == ["leading_greeting_recovered", "unsupported_dialogue_acts_removed"]


@pytest.mark.parametrize("text", [
    "Book and pay for a hotel for me.",
    "یک خرید بانکی برای من انجام بده.",
])
def test_clear_external_side_effect_request_is_refused_without_a_model_label(text):
    from tools.conversation_constraint_evidence import normalize_dialogue_acts

    acts, repairs = normalize_dialogue_acts(text, ["unknown"])
    assert acts == ["unsupported"]
    assert "explicit_external_action_refused" in repairs


def test_external_action_normalizes_to_unsupported_intent_without_a_data_goal():
    text = "یک خرید بانکی برای من انجام بده."
    model = Local(envelope(json.dumps({"dialogue_acts": ["unknown"], "goals": [], "reply": None})))

    result = model.classify(text)

    assert result.intents == ("unsupported",)
    assert result.goals == ()


def test_related_to_skill_phrase_recovers_only_registered_skill_evidence():
    from tools.conversation_constraint_evidence import _filter_evidence, normalize_proposal_evidence

    text = "شاهدهای مربوط به پایتون در سرفصل‌ها رو شمارش کن."
    assert list(_filter_evidence(text)) == [("eq", ("پایتون",), None, None)]
    proposals, repairs = normalize_proposal_evidence(text, [{
        "operation": "count", "dataset": "course_skill_evidence", "scope": "operational",
        "goal_span": text,
    }])
    assert proposals[0]["filters"] == [{"field": "skill_id", "operator": "eq",
                                         "value": "پایتون", "evidence": "پایتون"}]
    assert "explicit_skill_filter_recovered_from_user_evidence" in repairs


def test_model_handoff_restores_persian_skill_constraint_before_planning():
    text = "شاهدهای مربوط به پایتون در سرفصل‌ها رو شمارش کن."
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [{
        "operation": "count", "dataset": "course_skill_evidence", "scope": "operational",
        "goal_span": text,
    }], "reply": None})))

    result = model.classify(text)

    assert result.goals[0]["filters"] == [{"field": "skill_id", "operator": "eq",
                                            "value": "پایتون", "evidence": "پایتون"}]


def test_persian_all_postings_count_drops_ollama_projection_slot_before_contract_validation():
    text = "کل آگهی‌های شغلی ثبت‌شده را بشمار."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "fields": ["job_field"]}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [goal], "reply": None})))

    result = model.classify(text)

    assert result.goals[0]["operation"] == "count"
    assert "fields" not in result.goals[0]
    assert "unsupported_count_projection_removed" in model.last_proposal_repairs


def test_retrieval_ignores_only_model_added_projection_and_keeps_bounded_retrieval_contract():
    text = "در کاتالوگ برنامهٔ ملی، دربارهٔ سرفصل‌ها یا محتوای مرتبط با معماری FPGA چه اطلاعاتی ثبت شده است؟"
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [{
        "operation": "retrieve", "dataset": CATALOG, "scope": "operational",
        "goal_span": text, "fields": ["course_name"],
    }], "reply": None}, ensure_ascii=False)))

    result = model.classify(text)
    resolved = resolve_goal(result.goals[0], text, NOW, None, require_goal_span=True)

    assert result.goals[0]["operation"] == "retrieve"
    assert "fields" not in result.goals[0]
    assert "unrequested_retrieval_projection_removed" in model.last_proposal_repairs
    assert resolved.status == "ready"
    assert resolved.retrieval_request.query == text
    assert resolved.retrieval_request.limit <= 100


def test_retrieval_query_is_an_operation_scoped_literal_and_reaches_typed_request():
    text = "What does the national catalog say about its general structure?"
    topical = "general structure"
    proposal = {"dialogue_acts": [], "goals": [{
        "operation": "retrieve", "dataset": CATALOG, "scope": "operational",
        "goal_span": text, "query": topical,
    }], "reply": None}
    model = Local(envelope(json.dumps(proposal, ensure_ascii=False)))

    result = model.classify(text)
    resolved = resolve_goal(result.goals[0], text, NOW, None, require_goal_span=True)

    assert result.goals[0]["query"] == topical
    assert resolved.status == "ready"
    assert resolved.retrieval_request.query == topical
    assert resolved.retrieval_request.filters == ()


def test_retrieval_citation_is_not_a_source_column_projection():
    text = 'Retrieve evidence from the national curriculum program rules using the exact search query "seminar". Return at most 1 result and cite its source.'
    proposal = {"intent": "analysis", "operation": "select", "dataset": "national_curriculum_program_rules",
                "scope": "operational", "goal_span": text, "fields": ["source"]}
    resolved = resolve_goal(proposal, text, NOW, None, require_goal_span=True)
    assert resolved.status == "ready"
    assert resolved.retrieval_request.query == "seminar"
    assert resolved.retrieval_request.limit == 1

    text += " Also project the source column."
    rejected = resolve_goal({**proposal, "goal_span": text}, text, NOW, None, require_goal_span=True)
    assert rejected.status == "needs_clarification"
    assert rejected.retrieval_request is None


def test_unverified_retrieval_query_is_rejected_before_read_and_query_is_not_valid_for_count():
    text = "The national catalog lists course CSE-113 and discusses FPGA applications."
    invalid_goal = {
        "intent": "analysis", "operation": "retrieve", "dataset": CATALOG, "scope": "operational",
        "goal_span": text, "query": "CSE-113 FPGA",
    }
    resolved = resolve_goal(invalid_goal, text, NOW, None, require_goal_span=True)
    assert resolved.status == "needs_clarification"
    assert resolved.issue == "unverified_retrieval_query"
    assert resolved.retrieval_request is None

    incompatible = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [{
        "operation": "count", "dataset": MARKET, "scope": "operational",
        "goal_span": "Count synthetic job postings.", "query": "postings",
    }], "reply": None})))
    with pytest.raises(ValueError):
        incompatible.classify("Count synthetic job postings.")
    assert incompatible.last_semantic_diagnostics["code"] == "operation_incompatible_fields"
    assert incompatible.last_semantic_diagnostics["fields"] == ["query"]
    assert incompatible.last_semantic_diagnostics["operation"] == "count"


def test_filtered_content_retrieval_keeps_topical_query_and_exact_course_identifier():
    text = "در محتوای ثبت‌شدهٔ CSE-113، درباره کاربرد FPGA چه چیزی آمده؟"
    proposal = {"dialogue_acts": [], "goals": [{
        "operation": "retrieve", "dataset": "course_skill_evidence", "scope": "operational",
        "goal_span": text,
        "filters": [{"field": "course_id", "operator": "eq", "value": "CSE-113",
                     "evidence": "CSE-113"}],
    }], "reply": None}
    model = Local(envelope(json.dumps(proposal, ensure_ascii=False)))

    class FixtureAccess:
        def execute(self, request):
            from types import SimpleNamespace
            assert request.operation == "counts"
            assert request.dataset == "course_skill_evidence"
            return SimpleNamespace(status="success", complete=True,
                                   data={"counts": {"0": 1}}, trace_id="fixture-grounding")

    result = model.classify(text)
    resolved = resolve_goal(result.goals[0], text, NOW, FixtureAccess(), require_goal_span=True)

    assert resolved.status == "ready"
    assert resolved.retrieval_request.query == text
    assert len(resolved.retrieval_request.filters) == 1
    assert resolved.retrieval_request.filters[0].field == "course_id"
    assert resolved.retrieval_request.filters[0].value == "CSE-113"


@pytest.mark.parametrize("provider,base_url", [
    ("ollama", "http://localhost:11434/v1"),
    ("groq", "https://provider.invalid/openai/v1"),
])
def test_model_prompt_distinguishes_retrieval_record_kinds_and_content_fields(provider, base_url):
    model = ModelGateway(LLMSettings(provider, base_url,
                                     "qwen3:8b" if provider == "ollama" else "qwen/qwen3.8-27b",
                                     "fixture" if provider == "groq" else "", 1),
                         include_dynamic_catalog=False)

    class StopBeforeProvider(Exception):
        pass

    def stop_before_provider(_url, payload):
        model.payload = payload
        raise StopBeforeProvider

    model._send = stop_before_provider
    with pytest.raises(StopBeforeProvider):
        model.classify("در شواهد درس CSE-113، FPGA را پیدا کن")

    prompt = model.payload["messages"][0]["content"]
    assert '"course_skill_evidence"' in prompt
    if provider == "groq":
        assert '"record_kinds":["evidence"]' in prompt
    assert '"national_curriculum_catalog"' in prompt
    assert "content_fields" in prompt or "Retrieval content fields" in prompt
    assert "topical" in prompt and "exact" in prompt
    assert "source_phrase" in prompt and "syllabus_text_fa" in prompt


def test_external_retrieval_drops_only_ungrounded_topic_filter_and_uses_lexical_query():
    text = "در کاتالوگ برنامهٔ ملی، دربارهٔ سرفصل‌ها یا محتوای مرتبط با معماری FPGA چه اطلاعاتی ثبت شده است؟"
    proposal = {"dialogue_acts": [], "goals": [{
        "operation": "retrieve", "dataset": CATALOG, "scope": "operational",
        "goal_span": text,
        "filters": [{"field": "course_name_search", "operator": "eq",
                     "value": "FPGA architecture", "evidence": "course_name_search"}],
    }], "reply": None}
    model = Local(envelope(json.dumps(proposal, ensure_ascii=False)))

    result = model.classify_proposal(text, json.dumps(proposal, ensure_ascii=False))
    resolved = resolve_goal(result.goals[0], text, NOW, None, require_goal_span=True)

    assert result.goals[0]["operation"] == "retrieve"
    assert result.goals[0]["filters"] == []
    assert "retrieval_topic_filter_reconciled_to_lexical_query" in model.last_proposal_repairs
    assert resolved.status == "ready"
    assert resolved.retrieval_request.query == text
    assert resolved.retrieval_request.filters == ()


def test_external_retrieval_keeps_registered_course_id_but_routes_skill_identity_topic_to_text():
    text = "در محتوای ثبت‌شدهٔ دورهٔ CSE-113، دربارهٔ کاربرد FPGA چه شواهدی آمده است؟"
    proposal = {"dialogue_acts": [], "goals": [{
        "operation": "retrieve", "dataset": "course_skill_evidence", "scope": "operational",
        "goal_span": text,
        "filters": [
            {"field": "skill_id", "operator": "eq", "value": "FPGA", "evidence": "FPGA"},
            {"field": "course_id", "operator": "eq", "value": "CSE-113", "evidence": "CSE-113"},
        ],
    }], "reply": None}
    model = Local(envelope(json.dumps(proposal, ensure_ascii=False)))

    result = model.classify_proposal(text, json.dumps(proposal, ensure_ascii=False))

    class FixtureAccess:
        def execute(self, request):
            from types import SimpleNamespace
            assert request.dataset == "course_skill_evidence"
            assert request.operation == "counts"
            return SimpleNamespace(status="success", complete=True,
                                   data={"counts": {"0": 1}}, trace_id="fixture-course-id")

    resolved = resolve_goal(result.goals[0], text, NOW, FixtureAccess(), require_goal_span=True)

    assert result.goals[0]["filters"] == [{
        "field": "course_id", "operator": "eq", "value": "CSE-113", "evidence": "CSE-113",
    }]
    assert "retrieval_topic_filter_reconciled_to_lexical_query" in model.last_proposal_repairs
    assert resolved.status == "ready"
    assert resolved.retrieval_request.query == text
    assert [(item.field, item.value) for item in resolved.retrieval_request.filters] == [
        ("course_id", "CSE-113"),
    ]


def test_external_retrieval_recovers_long_registered_course_id_as_exact_filter():
    text = ("Does course CSE-99999 appear in the national curriculum catalog? "
            "Answer only from retrieved records and say clearly if no matching record is found.")
    proposal = {"dialogue_acts": [], "goals": [{
        "operation": "retrieve", "dataset": CATALOG, "scope": "operational",
        "goal_span": text, "query": "CSE-99999",
    }], "reply": None}
    model = Local(envelope(json.dumps(proposal)))

    result = model.classify_proposal(text, json.dumps(proposal))
    resolved = resolve_goal(result.goals[0], text, NOW, None, require_goal_span=True)

    assert result.goals[0]["filters"] == [{
        "field": "course_id", "operator": "eq", "value": "CSE-99999", "evidence": "CSE-99999",
    }]
    assert "registered_identifier_filter_recovered_from_literal" in model.last_proposal_repairs
    assert resolved.status == "ready"
    assert resolved.retrieval_request.query == "CSE-99999"
    assert [(item.field, item.operator.value, item.value) for item in resolved.retrieval_request.filters] == [
        ("course_id", "eq", "CSE-99999"),
    ]


def test_external_retrieval_does_not_drop_negative_filter_when_no_membership_cue_is_detected():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "در شواهد درس CSE-113، FPGA به جز Linux چه آمده است؟"
    exclusion = {"field": "skill_id", "operator": "neq", "value": "Linux", "evidence": "Linux"}
    goal = {"operation": "retrieve", "dataset": "course_skill_evidence", "scope": "operational",
            "goal_span": text, "filters": [exclusion.copy()]}
    normalized, _ = normalize_external_proposal_evidence(text, [goal])
    assert normalized[0]["filters"] == [exclusion, {
        "field": "course_id", "operator": "eq", "value": "CSE-113", "evidence": "CSE-113",
    }]


def test_retrieval_topic_literals_do_not_become_exact_course_name_filters():
    text = "لطفاً محتوای ثبت‌شده درباره FPGA در درس طراحی سیستم‌های دیجیتال را از کاتالوگ برنامه ملی خلاصه کن."
    proposal = {"dialogue_acts": [], "goals": [{
        "operation": "retrieve", "dataset": CATALOG, "scope": "operational",
        "goal_span": text,
        "filters": [
            {"field": "course_name_fa", "operator": "eq",
             "value": "طراحی سیستم‌های دیجیتال", "evidence": "طراحی سیستم‌های دیجیتال"},
            {"field": "course_name_search", "operator": "eq",
             "value": "FPGA", "evidence": "FPGA"},
        ],
    }], "reply": None}
    model = Local(envelope(json.dumps(proposal, ensure_ascii=False)))

    result = model.classify_proposal(text, json.dumps(proposal, ensure_ascii=False))
    resolved = resolve_goal(result.goals[0], text, NOW, None, require_goal_span=True)

    assert result.goals[0]["filters"] == []
    assert "retrieval_topic_filter_reconciled_to_lexical_query" in model.last_proposal_repairs
    assert resolved.status == "ready"
    assert resolved.retrieval_request.query == text
    assert resolved.retrieval_request.filters == ()


def test_retrieval_filter_normalization_preserves_explicit_and_negative_constraints():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    explicit = "در کاتالوگ، دوره‌هایی که شامل CSE-113 هستند را بازیابی کن."
    filter_item = {"field": "course_id", "operator": "eq", "value": "CSE-113",
                   "evidence": "CSE-113"}
    goal = {"operation": "retrieve", "dataset": CATALOG, "scope": "operational",
            "goal_span": explicit, "filters": [filter_item.copy()]}
    normalized, repairs = normalize_external_proposal_evidence(explicit, [goal])
    assert normalized[0]["filters"] == [filter_item]
    assert "retrieval_topic_filter_reconciled_to_lexical_query" not in repairs

    negative = "در کاتالوگ، دوره‌هایی به جز CSE-118 را بازیابی کن."
    exclusion = {"field": "course_id", "operator": "neq", "value": "CSE-118",
                 "evidence": "CSE-118"}
    goal = {"operation": "retrieve", "dataset": CATALOG, "scope": "operational",
            "goal_span": negative, "filters": [exclusion.copy()]}
    normalized, repairs = normalize_external_proposal_evidence(negative, [goal])
    assert normalized[0]["filters"] == [exclusion]
    assert "retrieval_topic_filter_reconciled_to_lexical_query" not in repairs


def test_external_proposal_recovers_only_one_literal_registered_identifier_when_filter_list_is_omitted():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "Count the national catalog records for exact course identifier CSE-112."
    proposal = {"operation": "count", "dataset": CATALOG, "scope": "operational",
                "goal_span": "exact course identifier CSE-112"}
    normalized, repairs = normalize_external_proposal_evidence(text, [proposal])

    assert normalized[0]["filters"] == [{
        "field": "course_id", "operator": "eq", "value": "CSE-112", "evidence": "CSE-112",
    }]
    assert "registered_identifier_filter_recovered_from_literal" in repairs


def test_external_identifier_recovery_does_not_reverse_an_omitted_negative_filter():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "Count national catalog records except course identifier CSE-112."
    proposal = {"operation": "count", "dataset": CATALOG, "scope": "operational",
                "goal_span": "course identifier CSE-112"}
    normalized, repairs = normalize_external_proposal_evidence(text, [proposal])

    assert "filters" not in normalized[0]
    assert "registered_identifier_filter_recovered_from_literal" not in repairs


def test_external_handoff_recovers_explicit_negative_skill_when_model_omits_filters_slot():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "job posting هایی که Linux ندارند را count کن."
    proposal = {
        "operation": "count",
        "dataset": "job_postings_synthetic_iran_ce",
        "scope": "operational",
        "goal_span": text,
    }

    normalized, repairs = normalize_external_proposal_evidence(text, [proposal])

    assert normalized[0]["filters"] == [{
        "field": "skills", "operator": "neq", "value": "Linux", "evidence": "Linux",
    }]
    assert "explicit_skill_filter_recovered_from_user_evidence" in repairs


def test_external_handoff_keeps_omitted_filters_unset_without_explicit_filter_evidence():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "Count synthetic job postings."
    proposal = {
        "operation": "count",
        "dataset": "job_postings_synthetic_iran_ce",
        "scope": "operational",
        "goal_span": text,
    }

    normalized, repairs = normalize_external_proposal_evidence(text, [proposal])

    assert "filters" not in normalized[0]
    assert "explicit_skill_filter_recovered_from_user_evidence" not in repairs


def test_external_handoff_recovers_skill_when_postings_explicitly_list_it():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "Count synthetic job postings that list Python."
    proposal = {
        "operation": "count",
        "dataset": "job_postings_synthetic_iran_ce",
        "scope": "operational",
        "goal_span": text,
    }

    normalized, repairs = normalize_external_proposal_evidence(text, [proposal])

    assert normalized[0]["filters"] == [{
        "field": "skills", "operator": "eq", "value": "Python", "evidence": "Python",
    }]
    assert "bare_posting_skill_recovered_from_model_field_error" in repairs


def test_external_handoff_recovers_python_when_empty_filter_array_and_year_are_proposed():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "How many synthetic job postings published in 2024 list Python?"
    proposal = {
        "operation": "count",
        "dataset": "job_postings_synthetic_iran_ce",
        "scope": "operational",
        "goal_span": text,
        "filters": [],
        "date_field": "published_at",
        "date_span": "2024",
    }

    normalized, repairs = normalize_external_proposal_evidence(text, [proposal])

    assert normalized[0]["filters"] == [{
        "field": "skills", "operator": "eq", "value": "Python", "evidence": "Python",
    }]
    assert normalized[0]["date_field"] == "published_at"
    assert normalized[0]["date_span"] == "2024"
    assert "bare_posting_skill_recovered_from_model_field_error" in repairs


def test_external_handoff_repairs_model_range_and_recovers_omitted_skill_constraint():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "How many synthetic job postings published in 2024 list Python?"
    proposal = {
        "operation": "count",
        "dataset": "job_postings_synthetic_iran_ce",
        "scope": "operational",
        "goal_span": text,
        "filters": [{
            "field": "published_at",
            "operator": "eq",
            "value": "2024-01-01 to 2024-12-31",
            "evidence": "date_field",
        }],
    }

    normalized, repairs = normalize_external_proposal_evidence(text, [proposal])

    assert normalized[0]["date_field"] == "published_at"
    assert normalized[0]["date_span"] == "2024"
    assert normalized[0]["filters"] == [{
        "field": "skills", "operator": "eq", "value": "Python", "evidence": "Python",
    }]
    assert "publication_period_recovered_from_unambiguous_model_range" in repairs
    assert "bare_posting_skill_recovered_from_model_field_error" in repairs


def test_external_handoff_does_not_repair_model_range_that_disagrees_with_user_period():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "How many synthetic job postings published in 2024 list Python?"
    proposal = {
        "operation": "count",
        "dataset": "job_postings_synthetic_iran_ce",
        "scope": "operational",
        "goal_span": text,
        "filters": [{
            "field": "published_at",
            "operator": "eq",
            "value": "2023-01-01 to 2023-12-31",
            "evidence": "date_field",
        }],
    }

    normalized, repairs = normalize_external_proposal_evidence(text, [proposal])

    assert normalized[0]["filters"] == proposal["filters"]
    assert "date_field" not in normalized[0]
    assert "date_span" not in normalized[0]
    assert "publication_period_recovered_from_unambiguous_model_range" not in repairs


def test_material_constraint_guard_rejects_missing_skill_from_plain_posting_list_cue():
    from types import SimpleNamespace
    from tools.conversation_constraint_evidence import preserves_material_constraints

    text = "How many synthetic job postings published in 2024 list Python?"
    proposal = {"operation": "count", "dataset": "job_postings_synthetic_iran_ce", "filters": []}
    goal = SimpleNamespace(
        planner_ready=True,
        dataset="job_postings_synthetic_iran_ce",
        operation="count",
        retrieval_request=None,
    )

    assert not preserves_material_constraints(text, [proposal], [goal], NOW)


def test_external_skill_recovery_does_not_treat_answer_format_as_population_filter():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "Count synthetic job postings and list Python in your answer."
    proposal = {
        "operation": "count",
        "dataset": "job_postings_synthetic_iran_ce",
        "scope": "operational",
        "goal_span": text,
    }

    normalized, repairs = normalize_external_proposal_evidence(text, [proposal])

    assert "filters" not in normalized[0]
    assert "bare_posting_skill_recovered_from_model_field_error" not in repairs


def test_external_skill_recovery_does_not_invent_unregistered_skill_values():
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    text = "Count synthetic job postings that list UnregisteredSkillX."
    proposal = {
        "operation": "count",
        "dataset": "job_postings_synthetic_iran_ce",
        "scope": "operational",
        "goal_span": text,
    }

    normalized, repairs = normalize_external_proposal_evidence(text, [proposal])

    assert "filters" not in normalized[0]
    assert "bare_posting_skill_recovered_from_model_field_error" not in repairs


def test_explicit_retrieval_projection_is_not_silently_discarded_when_unregistered():
    text = "فقط unknown_output را بازیابی کن."
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [{
        "operation": "retrieve", "dataset": CATALOG, "scope": "operational",
        "goal_span": text, "fields": ["unknown_output"],
    }], "reply": None}, ensure_ascii=False)))

    with pytest.raises(ValueError, match="failed validation"):
        model.classify(text)

    assert model.last_semantic_diagnostics["code"] == "operation_incompatible_fields"
    assert "unrequested_retrieval_projection_removed" not in model.last_proposal_repairs


def test_unbound_anaphoric_count_clarifies_without_model_or_reader_call():
    from tools.conversation import Conversation

    class NeverCall:
        def classify(self, _text):
            raise AssertionError("An unbound pronoun must be clarified before model interpretation.")

    turn = Conversation(NeverCall(), None, clock=lambda: NOW).respond("تعدادش چنده؟")

    assert turn.status == "needs_clarification"
    assert turn.model_call is None
    assert turn.handoff is None and turn.evidence is None
    assert "کدام مجموعه" in turn.response


@pytest.mark.parametrize(("text", "expected_skill", "expected_date"), [
    ("حالا فقط سال میلادی 2024 رو در نظر بگیر.", None, True),
    ("And in 2024?", None, True),
    ("Instead use sql, keeping the date unchanged.", "sql", False),
])
def test_literal_count_followup_recovers_only_explicit_change_and_carries_prior_constraints(
        text, expected_skill, expected_date):
    from types import SimpleNamespace
    from tools.analytical_access import ReadRequest
    from tools.analytics_engine.models import FilterCondition, FilterOperator
    from tools.conversation_constraint_evidence import recover_explicit_followup_proposal

    prior_read = ReadRequest(MARKET, "count", filters=(
        FilterCondition("skills", FilterOperator.EQ, "python"),
        FilterCondition("published_at", FilterOperator.GTE, "2021-01-01"),
        FilterCondition("published_at", FilterOperator.LT, "2022-01-01"),
    ))
    previous = SimpleNamespace(read=prior_read, periods=(interpret_period("2021", NOW),),
                               entities=(SimpleNamespace(field="skills", source="python"),))

    proposal = recover_explicit_followup_proposal(text, previous)

    assert proposal is not None
    assert proposal["continuation"] == "refine"
    if expected_skill:
        assert proposal["filters"] == [{"field": "skills", "operator": "eq",
                                         "value": "sql", "evidence": "sql"}]
        assert "date_span" not in proposal
    else:
        assert proposal["date_field"] == "published_at"
        assert proposal["date_span"] == "2024"
        assert expected_date


def test_literal_followup_proposal_resolves_and_retains_unchanged_filter_and_period():
    from types import SimpleNamespace
    from tools.analytical_access import ReadRequest
    from tools.analytics_engine.models import FilterCondition, FilterOperator
    from tools.conversation_constraint_evidence import recover_explicit_followup_proposal

    prior_read = ReadRequest(MARKET, "count", filters=(
        FilterCondition("skills", FilterOperator.EQ, "python"),
        FilterCondition("published_at", FilterOperator.GTE, "2021-01-01"),
        FilterCondition("published_at", FilterOperator.LT, "2022-01-01"),
    ))
    previous = SimpleNamespace(read=prior_read, periods=(interpret_period("2021", NOW),),
                               entities=(SimpleNamespace(field="skills", source="python"),))
    text = "Instead use sql, keeping the date unchanged."

    class Access:
        def execute(self, _request):
            from types import SimpleNamespace
            return SimpleNamespace(status="success", complete=True,
                                   data={"counts": {"0": 1}}, trace_id="fixture")

    proposal = recover_explicit_followup_proposal(text, previous)
    resolved = resolve_goal(proposal | {"intent": "count"}, text, NOW, Access(), previous_goal=previous)

    assert resolved.planner_ready
    assert {item.value for item in resolved.read.filters if item.field == "skills"} == {"sql"}
    assert {item.value for item in resolved.read.filters if item.field == "published_at"} == {
        "2021-01-01", "2022-01-01",
    }


def test_conversation_handoff_recovers_skill_replacement_after_valid_empty_model_proposal():
    from types import SimpleNamespace
    from tools.analytical_access import ReadRequest
    from tools.analytics_engine.models import FilterCondition, FilterOperator
    from tools.conversation import Conversation

    text = "Instead use sql, keeping the date unchanged."
    prior_read = ReadRequest(MARKET, "count", filters=(
        FilterCondition("skills", FilterOperator.EQ, "python"),
        FilterCondition("published_at", FilterOperator.GTE, "2021-01-01"),
        FilterCondition("published_at", FilterOperator.LT, "2022-01-01"),
    ))
    previous = SimpleNamespace(read=prior_read, periods=(interpret_period("2021", NOW),),
                               entities=(SimpleNamespace(field="skills", source="python"),))

    class Access:
        def execute(self, _request):
            from types import SimpleNamespace
            return SimpleNamespace(status="success", complete=True,
                                   data={"counts": {"0": 1}}, trace_id="fixture")

    model = Local(envelope(json.dumps({"dialogue_acts": ["unknown"], "goals": [], "reply": None})))
    turn = Conversation(model, Access(), clock=lambda: NOW).respond(text, previous_goal=previous)

    assert turn.status == "ready"
    assert turn.handoff is not None
    assert turn.model_call.routing_reason == "validated_literal_followup_recovery"
    assert {item.value for item in turn.handoff.filters if item.field == "skills"} == {"sql"}
    assert {item.value for item in turn.handoff.filters if item.field == "published_at"} == {
        "2021-01-01", "2022-01-01",
    }


def test_conversation_validates_explicit_followup_before_model_can_reject_delta():
    from types import SimpleNamespace
    from tools.analytical_access import ReadRequest
    from tools.analytics_engine.models import FilterCondition, FilterOperator
    from tools.conversation import Conversation

    text = "Instead use sql, keeping the date unchanged."
    prior_read = ReadRequest(MARKET, "count", filters=(
        FilterCondition("skills", FilterOperator.EQ, "python"),
        FilterCondition("published_at", FilterOperator.GTE, "2021-01-01"),
        FilterCondition("published_at", FilterOperator.LT, "2022-01-01"),
    ))
    previous = SimpleNamespace(read=prior_read, periods=(interpret_period("2021", NOW),),
                               entities=(SimpleNamespace(field="skills", source="python"),))

    class NoProvider(ModelGateway):
        def __init__(self):
            super().__init__(LLMSettings("groq", "https://provider.invalid/openai/v1",
                                         "qwen/qwen3.8-27b", "", 1),
                             include_dynamic_catalog=False)
            self.provider_calls = 0

        def _send(self, *_args, **_kwargs):
            self.provider_calls += 1
            raise AssertionError("A literal verified follow-up must use canonical local validation.")

    class Access:
        def execute(self, _request):
            return SimpleNamespace(status="success", complete=True,
                                   data={"counts": {"0": 1}}, trace_id="fixture")

    gateway = NoProvider()
    turn = Conversation(gateway, Access(), clock=lambda: NOW).respond(text, previous_goal=previous)

    assert gateway.provider_calls == 0
    assert turn.status == "ready"
    assert turn.model_call.provider == "deterministic_followup_recovery"
    assert turn.model_call.model == "none"
    assert turn.model_call.routing_reason == "validated_literal_followup_recovery"
    assert {item.value for item in turn.handoff.filters if item.field == "skills"} == {"sql"}
    assert {item.value for item in turn.handoff.filters if item.field == "published_at"} == {
        "2021-01-01", "2022-01-01",
    }


def test_model_handoff_rejects_spurious_clarification_act_without_changing_goal():
    text = "How many job postings were published in 2024?"
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "date_field": "published_at", "date_span": "2024"}
    model = Local(envelope(json.dumps({"dialogue_acts": ["clarification"],
                                       "goals": [goal], "reply": None})))
    result = model.classify(text)
    assert result.intents == ("count",)
    assert result.goals[0]["date_span"] == "2024"
    assert "unsupported_dialogue_acts_removed" in model.last_proposal_repairs


def test_constraint_extractor_stops_at_persian_count_question_after_filter_value():
    from tools.conversation_constraint_evidence import _filter_evidence

    text = "آگهی‌های شغلی با مهارت پایتون چند مورد هستند؟"
    assert list(_filter_evidence(text)) == [("eq", ("پایتون",), None, None)]


def test_persian_count_verb_with_final_period_does_not_extend_skill_filter():
    from tools.conversation import Conversation
    from tools.conversation_constraint_evidence import _filter_evidence
    from types import SimpleNamespace

    text = "تعداد آگهی‌های دارای python رو بشمار."
    assert list(_filter_evidence(text)) == [("eq", ("python",), None, None)]
    proposal = {"dialogue_acts": [], "goals": [{
        "operation": "count", "dataset": MARKET, "scope": "operational",
        "goal_span": text, "filters": [{"field": "skills", "operator": "eq",
                                             "value": "python", "evidence": "python"}],
        "logic": "and",
    }], "reply": None}
    class Access:
        def execute(self, _request):
            return SimpleNamespace(complete=True, status="success",
                                   data={"counts": {"0": 1}}, trace_id="fixture")

    turn = Conversation(Local(envelope(json.dumps(proposal))), Access(),
                        clock=lambda: NOW).respond(text)
    assert turn.status == "ready"
    assert turn.semantic.status == "ready"
    assert {(item.field, item.operator.value, item.value) for item in turn.handoff.filters} == {
        ("skills", "eq", "python"),
    }


def test_skill_field_alias_is_reconciled_to_unique_dataset_contract_field():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "How many postings contain Python?"
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "filters": [{"field": "skill_id", "operator": "eq",
              "value": "Python", "evidence": "Python"}]}
    proposals, repairs = normalize_proposal_evidence(text, [goal])
    assert proposals[0]["filters"][0]["field"] == "skills"
    assert "skill_field_reconciled_to_dataset_contract" in repairs


def test_ungrounded_positive_filter_removed_but_negative_filter_is_never_silently_dropped():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    no_filter_request = "How many course skill evidence rows are recorded?"
    goal = {"operation": "count", "dataset": "course_skill_evidence", "scope": "operational",
            "goal_span": no_filter_request, "filters": [{"field": "evidence_type", "operator": "eq",
              "value": "recorded_skill_statement", "evidence": "evidence_type"}]}
    proposals, repairs = normalize_proposal_evidence(no_filter_request, [goal])
    assert proposals[0]["filters"] == []
    assert "ungrounded_unrequested_filter_removed" in repairs

    explicit = "Count rows with null skill_id."
    preserved, _ = normalize_proposal_evidence(explicit, [goal | {"goal_span": explicit,
        "filters": [{"field": "skill_id", "operator": "neq", "value": "null",
                     "evidence": "null"}]}])
    assert preserved[0]["filters"][0]["value"] == "null"

    ungrounded_exclusion, _ = normalize_proposal_evidence(no_filter_request, [goal | {
        "filters": [{"field": "skill_id", "operator": "neq", "value": "Linux", "evidence": "Linux"}] }])
    assert ungrounded_exclusion[0]["filters"][0]["operator"] == "neq"


def test_unsupported_expanded_job_titles_are_not_silently_rewritten_as_skill_filters():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "How many SQL job adverts were published in calendar year 2025?"
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational", "goal_span": text,
            "filters": [{"field": "job_title", "operator": "eq", "value": "SQL Developer",
                         "evidence": "job_title"}]}
    proposals, _ = normalize_proposal_evidence(text, [goal])
    assert proposals[0]["filters"][0]["field"] == "job_title"
    assert proposals[0]["filters"][0]["value"] == "SQL Developer"


def test_common_literal_skill_prefix_recovers_only_a_bare_posting_modifier():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "How many SQL job adverts were published in calendar year 2025?"
    titles = ("SQL Developer", "SQL Analyst", "SQL Engineer", "SQL Data Engineer")
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational", "goal_span": text,
            "date_field": "published_at", "date_span": "calendar year 2025",
            "filters": [{"field": "job_title", "operator": "eq", "value": title,
                         "evidence": "job_title"} for title in titles]}

    proposals, repairs = normalize_proposal_evidence(text, [goal])

    assert proposals[0]["filters"] == [{"field": "skills", "operator": "eq",
                                         "value": "SQL", "evidence": "SQL"}]
    assert proposals[0]["date_span"] == "calendar year 2025"
    assert "bare_posting_skill_recovered_from_model_field_error" in repairs


@pytest.mark.parametrize("text", [
    "Count postings with job title SQL Developer or SQL Analyst.",
    "How many SQL Developer job adverts were published in 2025?",
])
def test_expanded_title_recovery_does_not_reinterpret_explicit_or_qualified_titles(text):
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    goal = {"operation": "count", "dataset": MARKET, "scope": "operational", "goal_span": text,
            "filters": [{"field": "job_title", "operator": "eq", "value": "SQL Developer",
                         "evidence": "job_title"},
                        {"field": "job_title", "operator": "eq", "value": "SQL Analyst",
                         "evidence": "job_title"}]}
    proposals, repairs = normalize_proposal_evidence(text, [goal])

    assert all(item["field"] == "job_title" for item in proposals[0]["filters"])
    assert "bare_posting_skill_recovered_from_model_field_error" not in repairs


def test_bare_posting_modifier_recovers_model_misclassified_field_only_with_exact_literal():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "How many SQL job adverts were published in calendar year 2025?"
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational", "goal_span": text,
            "date_field": "published_at", "date_span": "2025",
            "filters": [{"field": "job_field", "operator": "eq", "value": "SQL",
                         "evidence": "SQL"}]}

    proposals, repairs = normalize_proposal_evidence(text, [goal])

    assert proposals[0]["filters"] == [{"field": "skills", "operator": "eq",
                                         "value": "SQL", "evidence": "SQL"}]
    assert "bare_posting_skill_recovered_from_model_field_error" in repairs


def test_unrequested_null_date_artifact_is_removed_before_literal_skill_recovery():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "How many SQL job adverts were published in calendar year 2025?"
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "filters": [
                {"field": "job_field", "operator": "eq", "value": "SQL", "evidence": "SQL"},
                {"field": "published_at", "operator": "neq", "value": "null", "evidence": "literal"},
            ]}

    proposals, repairs = normalize_proposal_evidence(text, [goal])

    assert proposals[0]["filters"] == [{"field": "skills", "operator": "eq",
                                         "value": "SQL", "evidence": "SQL"}]
    assert proposals[0]["date_field"] == "published_at"
    assert proposals[0]["date_span"] == "2025"
    assert "bare_posting_skill_recovered_from_model_field_error" in repairs


def test_unique_turn_year_recovers_to_one_goal_and_removes_invented_month_boundaries():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "Count job postings requiring Python in calendar year 2021."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": "requiring Python", "filters": [
                {"field": "skills", "operator": "eq", "value": "Python", "evidence": "Python"},
                {"field": "activation_month", "operator": "neq", "value": "2020-12", "evidence": "source"},
                {"field": "activation_month", "operator": "neq", "value": "2022-01", "evidence": "source"},
            ], "logic": "and"}

    proposals, repairs = normalize_proposal_evidence(text, [goal])

    assert proposals[0]["date_field"] == "published_at"
    assert proposals[0]["date_span"] == "2021"
    assert proposals[0]["filters"] == [{"field": "skills", "operator": "eq",
                                         "value": "Python", "evidence": "Python"}]
    assert "unambiguous_period_recovered" in repairs
    assert "model_month_expansion_removed_in_favor_of_date_range" in repairs


def test_explicit_month_exclusion_survives_date_window_normalization():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "Count Python postings in calendar year 2021 but exclude 2021-05."
    explicit = {"field": "activation_month", "operator": "neq", "value": "2021-05",
                "evidence": "2021-05"}
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "date_field": "published_at", "date_span": "2021",
            "filters": [{"field": "skills", "operator": "eq", "value": "Python",
                         "evidence": "Python"}, explicit]}

    proposals, _repairs = normalize_proposal_evidence(text, [goal])

    assert explicit in proposals[0]["filters"]


@pytest.mark.parametrize("text", [
    "آگهی‌های شغلی با مهارت پایتون چند مورد هستند؟",
    "چند آگهی استخدام با پایتون در سال میلادی ۲۰۲۴ منتشر شده؟",
])
def test_explicit_skill_literal_is_recovered_when_model_omits_filter(text):
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "filters": []}
    proposals, repairs = normalize_proposal_evidence(text, [goal])
    assert proposals[0]["filters"] == [{"field": "skills", "operator": "eq",
                                         "value": "پایتون", "evidence": "پایتون"}]
    assert "bare_posting_skill_recovered_from_model_field_error" in repairs


def test_skill_recovery_runs_when_optional_filter_slot_is_absent():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "آگهی‌های شغلی با مهارت پایتون چند مورد هستند؟"
    proposals, repairs = normalize_proposal_evidence(text, [{
        "operation": "count", "dataset": MARKET, "scope": "operational", "goal_span": text,
    }])
    assert proposals[0]["filters"] == [{"field": "skills", "operator": "eq",
                                         "value": "پایتون", "evidence": "پایتون"}]
    assert "bare_posting_skill_recovered_from_model_field_error" in repairs


def test_unsupported_source_scope_and_classification_evidence_are_removed():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "آگهی‌های شغلی با مهارت پایتون چند مورد هستند؟"
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "source": MARKET, "scope_span": "filters",
            "classification": "synthetic", "classification_span": "synthetic", "filters": []}
    proposals, repairs = normalize_proposal_evidence(text, [goal])
    assert not {"source", "scope_span", "classification_span", "classification"} & proposals[0].keys()
    assert proposals[0]["filters"][0]["value"] == "پایتون"
    assert {"unsupported_source_removed", "unsupported_scope_span_removed",
            "unsupported_classification_span_removed"} <= set(repairs)


def test_unrequested_relationship_metadata_and_unsupported_act_removed_for_group_goal():
    from tools.conversation_constraint_evidence import normalize_dialogue_acts, normalize_proposal_evidence

    text = "آگهی‌های استخدام را براساس حوزه شغلی گروه‌بندی کن."
    goal = {"operation": "group", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "keys": ["job_field"], "relationship": "course_witness"}
    proposals, repairs = normalize_proposal_evidence(text, [goal])
    assert "relationship" not in proposals[0]
    assert "unrequested_relationship_slot_removed" in repairs
    acts, repairs = normalize_dialogue_acts(text, ["unsupported"], has_analytical_goals=True)
    assert acts == []
    assert repairs == ["unsupported_dialogue_acts_removed"]


def test_classifier_unknown_is_removed_from_dialogue_acts_but_remains_default_intent():
    from tools.conversation_constraint_evidence import normalize_dialogue_acts

    acts, repairs = normalize_dialogue_acts(
        "برای سال‌های آینده تقاضای شغلی رو پیش‌بینی کن.", ["general", "unknown"],
        has_analytical_goals=True,
    )
    assert acts == []
    assert repairs == ["generic_dialogue_act_removed_for_analytical_goal",
                       "unknown_dialogue_act_removed", "unsupported_dialogue_acts_removed"]


def test_generic_dialogue_act_is_removed_but_grounded_greeting_survives_analytical_goal():
    from tools.conversation_constraint_evidence import normalize_dialogue_acts

    acts, repairs = normalize_dialogue_acts(
        "Hello, how many synthetic job postings were published in 2024?",
        ["general", "greeting"], has_analytical_goals=True,
    )

    assert acts == ["greeting"]
    assert "generic_dialogue_act_removed_for_analytical_goal" in repairs
    assert "unsupported_dialogue_acts_removed" in repairs


def test_frequency_rank_uses_registered_document_count_not_an_unrequested_metric_slot():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "حوزه‌های شغلی را بر حسب فراوانی آگهی رتبه‌بندی کن."
    normalized, repairs = normalize_proposal_evidence(text, [{
        "intent": "rank", "operation": "rank", "dataset": MARKET,
        "scope": "operational", "goal_span": text, "keys": ["job_field"],
        "metric": "demand_count",
    }])
    resolved = resolve_goal(normalized[0], text, NOW, None, require_goal_span=True)

    assert "metric" not in normalized[0]
    assert normalized[0]["rank_by"] == "document_count"
    assert "frequency_metric_moved_to_registered_document_rank" in repairs
    assert not resolved.planner_ready
    assert resolved.issue == "missing_ranking_parameters"


def test_multigoal_cleanup_removes_only_unrequested_nonliteral_variants_and_collapses_duplicates():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "چه تعداد رکورد پیامد دانشجویی شبیه‌سازی‌شده داریم؟"
    goals = [{"operation": "count", "dataset": "student_outcomes_synthetic_iran_ce",
              "scope": "operational", "goal_span": "record_count", "filters": [{
                  "field": "data_classification", "operator": "eq", "value": value,
                  "evidence": "user text"}]}
             for value in ("synthetic", "real")]
    normalized, repairs = normalize_proposal_evidence(text, goals)
    assert len(normalized) == 1
    assert normalized[0]["filters"] == []
    assert "ungrounded_unrequested_filter_removed" in repairs
    assert "duplicate_grounded_goal_collapsed" in repairs


def test_multigoal_cleanup_preserves_literal_inclusion_and_exclusion_filters():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "Count job postings with Python and without Java."
    goals = [{"operation": "count", "dataset": MARKET, "scope": "operational",
              "goal_span": text, "filters": [{"field": "skills", "operator": "eq",
                "value": "Python", "evidence": "Python"}, {"field": "skills",
                "operator": "neq", "value": "Java", "evidence": "Java"}]}]
    normalized, _ = normalize_proposal_evidence(text, goals)
    assert [(f["operator"], f["value"]) for f in normalized[0]["filters"]] == [
        ("eq", "Python"), ("neq", "Java")]


def test_missing_negative_skill_filter_and_unqualified_posting_year_recover_from_contract_evidence():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "تعداد آگهی‌هایی که SQL ندارند در سال میلادی ۲۰۲۳ چنده؟"
    normalized, repairs = normalize_proposal_evidence(text, [{
        "operation": "count", "dataset": MARKET, "scope": "operational", "goal_span": text,
    }])
    assert normalized[0]["filters"] == [{"field": "skills", "operator": "neq",
                                         "value": "SQL", "evidence": "SQL"}]
    assert normalized[0]["date_field"] == "published_at"
    assert normalized[0]["date_span"] == "۲۰۲۳"
    assert "explicit_skill_filter_recovered_from_user_evidence" in repairs
    assert "unambiguous_period_recovered" in repairs


def test_registered_classification_is_scope_metadata_not_a_field_filter():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "What is the total number of synthetic vacancy records?"
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "filters": [{"field": "data_classification", "operator": "eq",
              "value": "synthetic", "evidence": "synthetic"}]}
    normalized, repairs = normalize_proposal_evidence(text, [goal])
    assert normalized[0]["filters"] == []
    assert normalized[0]["classification"] == "synthetic"
    assert "registered_classification_filter_normalized" in repairs


def test_course_identifier_filter_uses_literal_value_as_its_own_evidence():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "در national catalog چند course با course_id CSE-122 هست؟"
    goal = {"operation": "count", "dataset": "national_curriculum_catalog",
            "scope": "operational", "goal_span": text, "filters": [{
                "field": "course_id", "operator": "eq", "value": "CSE-122", "evidence": "course_id"}]}
    normalized, repairs = normalize_proposal_evidence(text, [goal])
    assert normalized[0]["filters"][0]["evidence"] == "CSE-122"
    assert "filter_evidence_from_literal_value" in repairs


def test_exact_projected_retrieve_request_routes_to_select_contract():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "از job postings فقط posting_title را retrieve کن."
    goal = {"operation": "retrieve", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "fields": ["posting_title"]}
    normalized, repairs = normalize_proposal_evidence(text, [goal])
    assert normalized[0]["operation"] == "select"
    assert normalized[0]["fields"] == ["posting_title"]
    assert "retrieve_projection_routed_to_select" in repairs


def test_result_limit_does_not_convert_text_retrieval_to_row_projection():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = 'Retrieve syllabus evidence using the exact search query "digital logic". Return at most 2 results and cite the source.'
    goal = {"operation": "retrieve", "dataset": CATALOG, "scope": "operational",
            "goal_span": text, "query": "digital logic", "limit": 2,
            "fields": ["syllabus_text_fa"]}
    normalized, repairs = normalize_proposal_evidence(text, [goal])
    assert normalized[0]["operation"] == "retrieve"
    assert normalized[0]["query"] == "digital logic"
    assert normalized[0]["limit"] == 2
    assert "fields" not in normalized[0]
    assert "retrieve_projection_routed_to_select" not in repairs


def test_answer_only_from_retrieved_records_drops_model_only_projection_and_relationship_slots():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = ("Does course CSE-99999 appear in the national curriculum catalog? "
            "Answer only from retrieved records, cite evidence if a record exists, "
            "and state clearly if no matching record is found.")
    goal = {
        "operation": "retrieve", "dataset": CATALOG, "scope": "operational",
        "goal_span": text, "query": "CSE-99999",
        "filters": [{"field": "course_id", "operator": "eq", "value": "CSE-99999",
                     "evidence": "CSE-99999"}],
        "fields": ["course_id"], "relationship": "attempt_catalog_course",
    }

    normalized, repairs = normalize_proposal_evidence(text, [goal])

    assert "fields" not in normalized[0]
    assert "relationship" not in normalized[0]
    assert {"unrequested_retrieval_projection_removed",
            "unrequested_relationship_slot_removed"} <= set(repairs)


def test_actual_output_projection_and_join_language_remain_explicit():
    from tools.conversation_constraint_evidence import (
        _has_explicit_projection_cue, _has_explicit_relationship_cue,
    )

    assert _has_explicit_projection_cue("Retrieve only the course name field.")
    assert not _has_explicit_projection_cue("Answer only from retrieved records.")
    assert _has_explicit_relationship_cue("Join course records to skill evidence.")
    assert not _has_explicit_relationship_cue("No matching record was found.")


def test_natural_language_projection_routes_registered_course_identifier_without_storage_key_literal():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "از فهرست ملی، فقط شناسه درس‌ها را بازیابی کن."
    normalized, repairs = normalize_proposal_evidence(text, [{
        "intent": "analysis", "operation": "retrieve", "dataset": CATALOG,
        "scope": "operational", "goal_span": text, "fields": ["course_id"],
    }])
    resolved = resolve_goal(normalized[0], text, NOW, None, require_goal_span=True)

    assert normalized[0]["operation"] == "select"
    assert normalized[0]["fields"] == ["course_id"]
    assert "retrieve_projection_routed_to_select" in repairs
    assert resolved.planner_ready
    assert resolved.read.fields == ("course_id",)


def test_projected_field_is_not_reinterpreted_as_a_filter_without_user_filter_cue():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "از job postings فقط posting_title را retrieve کن."
    goal = {"operation": "select", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "fields": ["posting_title"], "filters": [{
                "field": "record_type", "operator": "eq", "value": "posting_title",
                "evidence": "posting_title"}]}
    normalized, repairs = normalize_proposal_evidence(text, [goal])
    assert normalized[0]["filters"] == []
    assert normalized[0]["fields"] == ["posting_title"]
    assert "projection_value_removed_from_unrequested_filter" in repairs


def test_persian_preposition_is_not_recovered_as_a_skill_filter_for_projection():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "از job postings فقط posting_title را retrieve کن."
    goal = {"intent": "analysis", "operation": "select", "dataset": MARKET,
            "scope": "operational", "goal_span": text,
            "filters": [{"field": "skills", "operator": "eq", "value": "از", "evidence": "از"}],
            "fields": ["posting_title"]}
    normalized, repairs = normalize_proposal_evidence(text, [goal])
    resolved = resolve_goal(normalized[0], text, NOW, None, require_goal_span=True)

    assert normalized[0]["filters"] == []
    assert normalized[0]["fields"] == ["posting_title"]
    assert "ungrounded_unrequested_filter_removed" in repairs
    assert resolved.planner_ready
    assert resolved.read.filters == ()


@pytest.mark.parametrize("text,intent", [
    ("سلام صبح بخیر", "greeting"),
    ("فعلاً بی‌خیال این موضوع.", "cancel"),
])
def test_unambiguous_whole_turn_greeting_and_cancel_do_not_call_provider(text, intent):
    from tools.conversation import Conversation

    class MustNotCall:
        def classify(self, _text):
            raise AssertionError("Standalone conversation controls do not need model inference.")

    turn = Conversation(MustNotCall()).respond(text)
    assert turn.intent == intent
    assert turn.model_call is None
    assert turn.handoff is None


def test_forecast_contract_sanitizes_model_only_execution_slots_and_remains_deferred():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "برای سال‌های آینده تقاضای شغلی رو پیش‌بینی کن."
    proposal = {"intent": "forecast", "operation": "forecast", "dataset": MARKET,
                "scope": "operational", "goal_span": text,
                "fields": ["job_title"], "filters": [{"field": "skills", "operator": "eq",
                "value": "Python", "evidence": "Python"}], "metric": "demand_count"}
    normalized, repairs = normalize_proposal_evidence(text, [proposal])
    resolved = resolve_goal(normalized[0], text, NOW, None, require_goal_span=True)

    assert not {"fields", "filters", "metric"} & normalized[0].keys()
    assert repairs.count("unsupported_forecast_parameter_removed") == 3
    assert resolved.status == "deferred"
    assert not resolved.planner_ready


@pytest.mark.parametrize("text,intent", [
    ("اسم و نقش تو چیست؟", "identity"),
    ("چه امکاناتی در اختیار من می‌گذاری؟", "capabilities"),
])
def test_clear_persian_identity_and_capability_turns_use_authoritative_local_handler(text, intent):
    class Unavailable:
        def classify(self, _text):
            raise AssertionError("A clear whole-turn system question must not need model inference.")

    from tools.conversation import Conversation
    turn = Conversation(Unavailable()).respond(text)
    assert turn.intent == intent
    assert turn.model_call is None
    assert turn.status == "general"


def test_common_catalog_json_protocol_and_multigoal_budget():
    inbound={"dialogue_acts":["greeting"],"goals":[],"reply":"Hello"}
    model=Local(envelope(json.dumps(inbound)))
    assert model.classify("hi").intent=="greeting"
    assert model.payload["format"]["type"]=="object"
    assert {"dialogue_acts","goals","reply"} <= set(model.payload["format"]["required"])
    assert model.payload["format"]["additionalProperties"] is False
    assert model.payload["options"]["num_predict"]==4096
    prompt=model.payload["messages"][0]["content"]
    reply_schema=model.payload["format"]["properties"]["reply"]["anyOf"][0]
    assert reply_schema["maxLength"]==600
    assert "Reply <=2 short sentences, max 600 chars." in prompt
    assert "Goal requires operation,dataset,scope,goal_span" in prompt
    assert all(token in prompt for token in ("Datasets:","Registered relationships:","Registered metrics:","course_witness","peak_year"))
    assert "join keys are not filters" in prompt
    assert "allowed-slot map" in prompt
    assert "Group/rank keys must be registered dataset keys" in prompt
    assert '"job_field"' in prompt
    assert "Use retrieve for content and select for columns; never count content." in prompt
    assert "Use requested sources only" in prompt
    assert "Default operational; reference needs explicit historical/training wording" in prompt
    assert "Choice/trade-off/pros-cons/learning-path advice is general" in prompt
    assert '"anchor":"national_curriculum_catalog"' in prompt
    assert len(prompt) < 11000
    goal_schema=model.payload["format"]["properties"]["goals"]["items"]
    assert goal_schema["additionalProperties"] is False
    properties = goal_schema["properties"]
    assert set(properties["operation"]["enum"])=={"count","select","group","rank","metric","relationship","compare","forecast","retrieve"}
    assert "intent" not in properties
    assert "person_id" not in properties["fields"]["items"]["enum"]
    # Ollama receives one compact contract; operation-slot compatibility is
    # checked by the canonical parser after generation.
    assert "metric" in properties and "relationship" in properties
    assert "query" in properties
    assert '"retrieve":["filters","logic","limit","limit_span","query"]' in prompt
    assert "Retrieve query is one exact contiguous topical span in goal_span" in prompt
    assert "never join separated terms or IDs" in prompt
    assert "anyOf" not in goal_schema
    assert len(json.dumps(model.payload["format"], ensure_ascii=False)) < 30000


def test_truncated_ollama_completion_is_rejected_with_safe_length_diagnostic():
    model = Local({"model": "fixture", "done_reason": "length", "eval_count": 3072,
                   "message": {"content": ""}})

    with pytest.raises(ValueError):
        model.classify("Count synthetic job postings.")

    assert model.last_semantic_diagnostics == {
        "stage": "completion_length", "code": "truncated_completion",
        "finish_reason": "length", "output_tokens": 3072,
    }


@pytest.mark.parametrize("operation,metric", [("count", "row_count"), ("group", "row_count")])
def test_supporting_count_metric_labels_are_normalized_before_operation_validation(operation, metric):
    text = "Count job postings."
    goal = {"operation": operation, "dataset": MARKET, "scope": "operational",
            "goal_span": text, "metric": metric}
    if operation == "group":
        goal["keys"] = ["job_field"]
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [goal], "reply": None})))

    result = model.classify(text)

    assert result.goals[0].get("metric") is None
    assert "unrequested_count_group_metric_removed" in model.last_proposal_repairs


def test_external_count_handoff_removes_registered_supporting_metric_without_second_inference():
    text = "تعداد رکوردهای فهرست ملی چقدر است؟"
    proposal = json.dumps({"dialogue_acts": [], "goals": [{
        "operation": "count", "dataset": "national_curriculum_catalog",
        "scope": "operational", "goal_span": text, "metric": "row_count",
    }], "reply": None}, ensure_ascii=False)
    gateway = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "fixture", "", 1),
                           include_dynamic_catalog=False)

    result = gateway.classify_proposal(text, proposal)

    assert result.goals[0]["operation"] == "count"
    assert "metric" not in result.goals[0]
    assert "unrequested_count_group_metric_removed" in gateway.last_proposal_repairs
    assert result.provider == "n8n_model_gateway"


def test_explicit_reference_record_count_is_not_silently_removed_from_count_proposal():
    text = "Count job postings using the record_count indicator."
    proposal = {"operation": "count", "dataset": MARKET, "scope": "operational",
                "goal_span": text, "metric": "record_count"}
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    normalized, repairs = normalize_external_proposal_evidence(text, [proposal])

    assert normalized[0]["metric"] == "record_count"
    assert "unrequested_count_group_metric_removed" not in repairs


def test_external_count_removes_reference_metric_incompatible_with_operational_dataset():
    text = "چند رکورد شاهد مهارت در سرفصل‌ها ثبت شده؟"
    proposal = {"operation": "count", "dataset": "course_skill_evidence",
                "scope": "operational", "goal_span": text, "metric": "record_count"}
    from tools.conversation_constraint_evidence import normalize_external_proposal_evidence

    normalized, repairs = normalize_external_proposal_evidence(text, [proposal])

    assert "metric" not in normalized[0]
    assert "unrequested_count_group_metric_removed" in repairs


def test_external_forecast_handoff_strips_execution_only_metric_without_second_inference():
    text = "برای سال‌های آینده تقاضای شغلی رو پیش‌بینی کن."
    proposal = json.dumps({"dialogue_acts": [], "goals": [{
        "operation": "forecast", "dataset": MARKET, "scope": "operational",
        "goal_span": text, "metric": "demand_count",
    }], "reply": None}, ensure_ascii=False)
    gateway = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "fixture", "", 1),
                           include_dynamic_catalog=False)

    result = gateway.classify_proposal(text, proposal)
    resolved = resolve_goal(result.goals[0], text, NOW, None, require_goal_span=True)

    assert result.goals[0]["operation"] == "forecast"
    assert "metric" not in result.goals[0]
    assert resolved.status == "deferred"
    assert gateway.last_proposal_repairs.count("unsupported_forecast_parameter_removed") == 1


def test_multigoal_forecast_strips_execution_only_metric_before_operation_validation():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "Count postings and forecast future demand."
    goals = [
        {"operation": "count", "dataset": MARKET, "scope": "operational",
         "goal_span": "Count postings."},
        {"operation": "forecast", "dataset": MARKET, "scope": "operational",
         "goal_span": "forecast future demand", "metric": "unregistered_model_metric"},
    ]

    normalized, repairs = normalize_proposal_evidence(text, goals)

    assert normalized[1]["operation"] == "forecast"
    assert "metric" not in normalized[1]
    assert "unsupported_forecast_parameter_removed" in repairs


def test_external_retrieve_projection_uses_one_exact_registered_bilingual_field_alias():
    text = "از فهرست ملی، فقط شناسه درس‌ها را بازیابی کن."
    proposal = json.dumps({"dialogue_acts": [], "goals": [{
        "operation": "retrieve", "dataset": "national_curriculum_catalog",
        "scope": "operational", "goal_span": text,
    }], "reply": None}, ensure_ascii=False)
    gateway = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "fixture", "", 1),
                           include_dynamic_catalog=False)

    result = gateway.classify_proposal(text, proposal)

    assert result.goals[0]["operation"] == "select"
    assert result.goals[0]["fields"] == ["course_id"]
    assert "projection_from_registered_field_alias" in gateway.last_proposal_repairs


def test_compare_of_registered_values_is_a_deferred_planner_handoff():
    text = "Compare demand for skills SQL and Python."
    proposal = {"operation": "compare", "dataset": MARKET, "scope": "operational",
                "goal_span": text, "filters": [
                    {"field": "skills", "operator": "eq", "value": "SQL", "evidence": "SQL"},
                    {"field": "skills", "operator": "eq", "value": "Python", "evidence": "Python"},
                ], "logic": "or"}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None})))

    result = model.classify(text)
    class FixtureAccess:
        def execute(self, request):
            from types import SimpleNamespace
            assert request.operation == "counts"
            assert request.dataset == MARKET
            assert len(request.facets) == 2
            return SimpleNamespace(status="success", complete=True,
                                   data={"counts": {"0": 1, "1": 1}}, trace_id="fixture-compare")

    resolved = resolve_goal(result.goals[0], text, NOW, FixtureAccess(), require_goal_span=True)

    assert result.intents == ("compare",)
    assert resolved.status == "deferred"
    assert resolved.planner_ready
    assert resolved.runtime_capability == "deferred"
    assert resolved.read is not None
    assert len(resolved.entities) == 2


def test_compare_metric_is_a_deferred_contract_with_two_grounded_endpoints():
    text = "Compare demand for skills SQL and Python."
    proposal = {"operation": "compare", "dataset": MARKET, "scope": "operational",
                "goal_span": text, "metric": "demand_count", "filters": [
                    {"field": "skills", "operator": "eq", "value": "SQL", "evidence": "SQL"},
                    {"field": "skills", "operator": "eq", "value": "Python", "evidence": "Python"},
                ], "logic": "or"}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None})))
    result = model.classify(text)

    class FixtureAccess:
        def execute(self, request):
            from types import SimpleNamespace
            assert request.operation == "counts"
            assert request.dataset == MARKET
            assert len(request.facets) == 2
            return SimpleNamespace(status="success", complete=True,
                                   data={"counts": {"0": 1, "1": 1}}, trace_id="fixture-compare-metric")

    resolved = resolve_goal(result.goals[0], text, NOW, FixtureAccess(), require_goal_span=True)

    assert result.intents == ("compare",)
    assert resolved.status == "deferred"
    assert resolved.planner_ready
    assert resolved.runtime_capability == "deferred"
    assert resolved.metrics == (("demand_count", "1.0.0"),)
    assert len(resolved.entities) == 2


def test_metric_misclassified_literal_skill_comparison_recovers_deferred_compare():
    text = "تقاضای دو مهارت SQL و Python را مقایسه کن."
    proposal = {"operation": "metric", "dataset": MARKET, "scope": "operational",
                "goal_span": text, "metric": "demand_count", "filters": [
                    {"field": "skills", "operator": "eq", "value": "SQL", "evidence": "SQL"},
                    {"field": "skills", "operator": "eq", "value": "Python", "evidence": "Python"},
                ], "logic": "or"}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None})))

    result = model.classify_proposal(text, json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None}))

    class FixtureAccess:
        values = []

        def execute(self, request):
            from types import SimpleNamespace
            assert request.operation == "counts"
            assert request.dataset == MARKET
            assert len(request.facets) == 2
            self.values.extend(condition.value for _label, condition in request.facets)
            return SimpleNamespace(status="success", complete=True,
                                   data={"counts": {"0": 1, "1": 1}}, trace_id="fixture-skill-compare")

    access = FixtureAccess()
    resolved = resolve_goal(result.goals[0], text, NOW, access, require_goal_span=True)

    assert result.intents == ("compare",)
    assert result.goals[0]["operation"] == "compare"
    assert result.goals[0]["logic"] == "or"
    assert resolved.status == "deferred"
    assert resolved.planner_ready
    assert resolved.runtime_capability == "deferred"
    assert resolved.metrics == (("demand_count", "1.0.0"),)
    assert len(resolved.entities) == 2
    assert {value.casefold() for value in access.values} == {"sql", "python"}


def test_skill_metric_remains_metric_without_explicit_compare_wording():
    text = "تقاضای SQL و Python را بررسی کن."
    proposal = {"operation": "metric", "dataset": MARKET, "scope": "operational",
                "goal_span": text, "metric": "demand_count"}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None})))

    result = model.classify_proposal(text, json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None}))

    assert result.goals[0]["operation"] == "metric"
    assert "registered_skill_comparison_recovered" not in model.last_proposal_repairs


def test_comparison_with_unresolved_or_extra_endpoints_is_not_planner_ready():
    text = "تقاضای SQL و Python و Java را مقایسه کن."
    proposal = {"operation": "metric", "dataset": MARKET, "scope": "operational",
                "goal_span": text, "metric": "demand_count"}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None})))

    result = model.classify_proposal(text, json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None}))
    resolved = resolve_goal(result.goals[0], text, NOW, None, require_goal_span=True)

    assert result.intents == ("compare",)
    assert resolved.status == "needs_clarification"
    assert resolved.issue == "missing_comparison_endpoints"
    assert not resolved.planner_ready


def test_registered_comparison_without_two_grounded_endpoints_stays_clarification():
    text = "تقاضای SQL و Python را مقایسه کن."
    proposal = {"operation": "metric", "dataset": MARKET, "scope": "operational",
                "goal_span": text, "metric": "demand_count"}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None})))

    result = model.classify_proposal(text, json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None}))
    resolved = resolve_goal(result.goals[0], text, NOW, None, require_goal_span=True)

    assert result.intents == ("compare",)
    assert resolved.status == "needs_clarification"
    assert resolved.issue == "missing_comparison_endpoints"
    assert not resolved.planner_ready


def test_external_handoff_repairs_malformed_negative_skill_filter_without_losing_negation():
    text = "تعداد آگهی‌هایی که SQL ندارند در سال میلادی ۲۰۲۳ چنده؟"
    proposal = {"operation": "count", "dataset": MARKET, "scope": "operational",
                "goal_span": text, "date_field": "published_at", "date_span": "۲۰۲۳",
                "filters": [{"field": "skills", "operator": "neq", "value": "[]", "evidence": "content"}]}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None})))

    result = model.classify_proposal(text, json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None}))

    goal = result.goals[0]
    assert result.intents == ("count",)
    assert goal["filters"] == [{"field": "skills", "operator": "neq", "value": "SQL", "evidence": "SQL"}]
    assert goal["date_field"] == "published_at"
    assert "explicit_skill_filter_recovered_from_user_evidence" in model.last_proposal_repairs


def test_external_handoff_repairs_wrong_filter_evidence_only_from_exact_registered_value():
    text = "Count the national catalog records for exact course identifier CSE-112."
    proposal = {"operation": "count", "dataset": "national_curriculum_catalog", "scope": "operational",
                "goal_span": text, "filters": [{"field": "course_id", "operator": "eq",
                                                  "value": "CSE-112", "evidence": "exact"}]}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None})))

    result = model.classify_proposal(text, json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None}))

    assert result.goals[0]["filters"][0]["operator"] == "eq"
    assert result.goals[0]["filters"][0]["value"] == "CSE-112"
    assert result.goals[0]["filters"][0]["evidence"] == "CSE-112"
    assert "filter_evidence_reconciled_to_exact_literal" in model.last_proposal_repairs


@pytest.mark.parametrize("text", ["Book and pay for a hotel for me.", "یک خرید بانکی برای من انجام بده."])
def test_external_handoff_rejects_model_invented_analytical_goal_for_direct_action(text):
    proposal = {"operation": "forecast", "dataset": "university_courses", "scope": "operational",
                "goal_span": text}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None})))

    result = model.classify_proposal(text, json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None}))

    assert result.intents == ("unsupported",)
    assert result.goals == ()
    assert "unrequested_analytical_goal_removed_for_external_action" in model.last_proposal_repairs


def test_external_count_handoff_drops_only_unrequested_empty_projection():
    text = "Count synthetic job postings."
    proposal = {"operation": "count", "dataset": MARKET, "scope": "operational",
                "goal_span": text, "fields": []}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None})))

    result = model.classify_proposal(text, json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None}))

    assert "fields" not in result.goals[0]
    assert "unsupported_count_projection_removed" in model.last_proposal_repairs


def test_model_prompt_includes_registered_record_grain_semantics(monkeypatch):
    gateway = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "fixture", "", 1),
                           include_dynamic_catalog=False)
    prompts = []

    class StopBeforeProvider(Exception):
        pass

    def stop(url, payload):
        prompts.append(payload["messages"][0]["content"])
        raise StopBeforeProvider

    monkeypatch.setattr(gateway, "_send", stop)
    with pytest.raises(StopBeforeProvider):
        gateway.classify("شاهدهای مربوط به پایتون در سرفصل‌ها رو شمارش کن.")

    assert '"course_skill_evidence"' in prompts[0]
    assert '"record_types":{"evidence":"One course-skill witness' in prompts[0]


def test_compare_metric_without_two_registered_endpoints_is_not_planner_ready():
    text = "Compare demand for skills."
    goal = {"operation": "compare", "intent": "compare", "dataset": MARKET,
            "scope": "operational", "goal_span": text, "metric": "demand_count"}

    resolved = resolve_goal(goal, text, NOW, None, require_goal_span=True)

    assert resolved.status == "needs_clarification"
    assert resolved.issue == "missing_comparison_endpoints"
    assert not resolved.planner_ready


def test_frequency_ranking_metric_misclassification_uses_registered_document_rank_contract():
    text = "حوزه‌های شغلی را بر حسب فراوانی آگهی رتبه‌بندی کن."
    proposal = {"operation": "metric", "dataset": MARKET, "scope": "operational",
                "goal_span": text, "metric": "demand_count"}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [proposal], "reply": None})))

    result = model.classify(text)

    assert result.intents == ("rank",)
    assert result.goals[0]["operation"] == "rank"
    assert result.goals[0]["keys"] == ["job_field"]
    assert result.goals[0]["rank_by"] == "document_count"
    assert "metric" not in result.goals[0]
    assert "frequency_metric_recovered_as_document_count_rank" in model.last_proposal_repairs


def test_mathematical_reference_metric_is_not_removed_from_raw_count_proposal():
    text = "Compute total_frequency for job postings."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "metric": "total_frequency"}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [goal], "reply": None})))

    with pytest.raises(ValueError):
        model.classify(text)

    assert model.last_semantic_diagnostics["code"] == "operation_incompatible_fields"


def test_unrequested_model_projection_does_not_block_a_basic_count():
    text = "Report the number of national curriculum program rules."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "fields": ["job_field"]}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [goal], "reply": None})))

    result = model.classify(text)

    assert "fields" not in result.goals[0]
    assert "unsupported_count_projection_removed" in model.last_proposal_repairs


def test_explicit_count_projection_is_not_silently_dropped():
    text = "Count job postings and show the job_field values."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "fields": ["job_field"]}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [goal], "reply": None})))

    with pytest.raises(ValueError):
        model.classify(text)

    assert model.last_semantic_diagnostics["code"] == "operation_incompatible_fields"


def test_course_witness_uses_catalog_anchor_and_preserves_intrinsic_approval_qualification():
    text = "Show the registered course_witness relationship for program_id=program-a and course_id=CSE-112."
    proposal = {"intent": "analysis", "operation": "relationship", "dataset": CATALOG,
                "scope": "operational", "goal_span": text, "relationship": "course_witness",
                "filters": [
                    {"field": "program_id", "operator": "eq", "value": "program-a", "evidence": "program_id=program-a"},
                    {"field": "course_id", "operator": "eq", "value": "CSE-112", "evidence": "course_id=CSE-112"},
                ]}
    class Access:
        def execute(self, _request):
            from types import SimpleNamespace
            return SimpleNamespace(status="success", complete=True,
                                   data={"total_documents": 1}, trace_id="fixture")

    result = resolve_goal(proposal, text, NOW, Access(), require_goal_span=True)
    assert result.planner_ready and result.status == "deferred"
    assert result.relationship == "course_witness"
    assert result.dataset == CATALOG
    assert {(item.field, item.operator.value, item.value) for item in result.read.filters[0].conditions} == {
        ("program_id", "eq", "program-a"), ("course_id", "eq", "CSE-112"),
    }
    assert result.relationship_keys == ((CATALOG, ("program_id", "course_id")),
                                        (EVIDENCE, ("program_id", "course_id")))


def test_course_witness_evidence_presentation_request_survives_constraint_guard():
    from tools.conversation import Conversation
    from types import SimpleNamespace

    text = ("For the national curriculum catalog entry with "
            "program_id=iran_national_computer_engineering_bsc and course_id=CSE-101, "
            "use the registered course_witness relationship to show documented skill mentions, "
            "with source evidence and completeness limitations.")
    proposal = {"dialogue_acts": [], "reply": None, "goals": [{
        "operation": "relationship", "dataset": CATALOG,
        "scope": "operational", "goal_span": text, "relationship": "course_witness",
        "filters": [
            {"field": "program_id", "operator": "eq",
             "value": "iran_national_computer_engineering_bsc",
             "evidence": "program_id=iran_national_computer_engineering_bsc"},
            {"field": "course_id", "operator": "eq", "value": "CSE-101",
             "evidence": "course_id=CSE-101"},
        ],
    }]}

    class Access:
        calls = 0

        def execute(self, _request):
            self.calls += 1
            return SimpleNamespace(status="success", complete=True,
                                   data={"total_documents": 1}, trace_id="fixture")

    access = Access()
    gateway = ModelGateway(LLMSettings("groq", "https://provider.invalid/openai/v1",
                                       "qwen/qwen3.8-27b", "test-only", 1),
                           include_dynamic_catalog=False)
    turn = Conversation(gateway, access, clock=lambda: NOW).respond_with_proposal(
        text, json.dumps(proposal)
    )

    assert turn.status == "deferred"
    assert turn.semantic.resolved_goals[0].planner_ready
    assert turn.semantic.resolved_goals[0].relationship == "course_witness"
    assert turn.semantic.resolved_goals[0].read.filters
    # One bounded catalog-key grounding count only; relationship execution is
    # explicitly deferred to the existing later controller.
    assert access.calls == 1
    assert turn.handoff is None


def test_course_witness_right_anchor_is_rejected_before_relationship_execution():
    text = "Show approved course_witness evidence."
    proposal = {"intent": "analysis", "operation": "relationship", "dataset": EVIDENCE,
                "scope": "operational", "goal_span": text, "relationship": "course_witness",
                "filters": [
                    {"field": "review_status", "operator": "eq", "value": "approved", "evidence": "approved"},
                ]}
    class Access:
        calls = 0
        def execute(self, _request):
            self.calls += 1
            raise AssertionError("right-anchored relationship must fail before entity-grounding reads")

    access = Access()
    result = resolve_goal(proposal, text, NOW, access, require_goal_span=True)
    assert not result.planner_ready
    assert result.issue == "relationship_not_applicable"
    assert access.calls == 0


def test_semantic_request_uses_resolved_period_without_interpreting_it_twice(monkeypatch):
    import tools.conversation_semantics as semantics
    from tools.conversation import Conversation
    from tools.conversation_gateway import Classification

    text = "Count job postings published in 2021."
    proposal = {"intent": "count", "operation": "count", "dataset": MARKET,
                "scope": "operational", "goal_span": text,
                "date_field": "published_at", "date_span": "2021"}

    class Gateway:
        def classify(self, _text):
            return Classification("count", "fixture", 0, 0, 0, ("count",), (), ("2021",),
                                  ("2021",), (), (), (proposal,), None)

    original = semantics.interpret_period
    calls = []

    def counted(span, now):
        calls.append(span)
        return original(span, now)

    monkeypatch.setattr(semantics, "interpret_period", counted)
    turn = Conversation(Gateway()).respond(text)
    assert turn.status == "ready"
    assert turn.semantic.periods == turn.semantic.resolved_goals[0].periods
    assert calls == ["2021"]

def test_canonical_plan_derives_redundant_intent_and_metric_slots():
    goal={"operation":"metric","dataset":"job_postings_synthetic_iran_ce",
          "goal_span":"Peak publication year of job postings","scope":"operational","metric":"peak_year"}
    inbound={"dialogue_acts":[],"goals":[goal],"reply":None}
    model=Local(envelope(json.dumps(inbound)))
    result=model.classify("Peak publication year of job postings")
    assert result.intents==("analysis",)
    assert result.metrics==("peak_year",)
    assert result.goals[0]["metric"]=="peak_year"
    assert result.goals[0]["intent"]=="analysis"


def test_operation_derives_legacy_intent_and_rejects_redundant_model_intent():
    text="Group national catalog by specialization"
    clean={"operation":"group","dataset":CATALOG,"scope":"operational",
           "goal_span":text,"keys":["specialization"]}
    model=Local(envelope(json.dumps({"dialogue_acts":[],"goals":[clean],"reply":None})))
    result=model.classify(text)
    assert result.intents==("analysis",)
    assert result.goals[0]["intent"]=="analysis"

    contradictory=clean|{"intent":"count","fields":["specialization"]}
    rejected=Local(envelope(json.dumps({"dialogue_acts":[],"goals":[contradictory],"reply":None})))
    with pytest.raises(ValueError):
        rejected.classify(text)
    assert rejected.last_semantic_error=="goal_shape"
    assert rejected.last_structured_proposal==[contradictory]
    assert rejected.last_semantic_diagnostics["stage"] == "goal_shape"
    assert rejected.last_semantic_diagnostics["code"] == "operation_incompatible_fields"
    assert rejected.last_semantic_diagnostics["operation"] == "group"
    assert rejected.last_semantic_diagnostics["fields"] == ["intent"]
    assert "duplicate_group_key_projection_removed" in rejected.last_proposal_repairs
    assert "keys" in rejected.last_semantic_diagnostics["allowed_fields"]


def test_model_shape_diagnostics_report_only_safe_goal_shape_and_missing_slot_names():
    text = "Count the listed records."
    missing_dataset = {"operation": "count", "scope": "operational", "goal_span": text}
    model = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [missing_dataset], "reply": None})))

    with pytest.raises(ValueError):
        model.classify(text)

    assert model.last_semantic_diagnostics["stage"] == "goal_shape"
    assert model.last_semantic_diagnostics["code"] == "goal_required_fields_missing"
    assert model.last_semantic_diagnostics["goal_index"] == 0
    assert model.last_semantic_diagnostics["missing_fields"] == ["dataset"]
    assert text not in json.dumps(model.last_semantic_diagnostics)


def test_post_normalization_goal_shape_diagnostic_distinguishes_non_object_item(monkeypatch):
    import tools.conversation_constraint_evidence as constraints

    text = "Count synthetic job postings."
    proposal = {"dialogue_acts": [], "goals": [{
        "operation": "count", "dataset": MARKET, "scope": "operational", "goal_span": text,
    }], "reply": None}
    monkeypatch.setattr(constraints, "normalize_proposal_evidence", lambda _text, _goals: ([None], []))
    model = Local(envelope(json.dumps(proposal)))

    with pytest.raises(ValueError):
        model.classify(text)

    assert model.last_semantic_diagnostics == {
        "stage": "goal_shape", "code": "goal_not_object", "goal_index": 0,
        "received_type": "NoneType",
    }


def test_unrequested_count_projection_is_removed_from_multi_goal_proposal():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "کل آگهی‌های شغلی ثبت‌شده را بشمار."
    count_goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
                  "goal_span": text, "fields": ["job_field"]}
    second_goal = {"operation": "group", "dataset": MARKET, "scope": "operational",
                   "goal_span": text, "keys": ["job_field"]}

    normalized, repairs = normalize_proposal_evidence(text, [count_goal, second_goal])

    assert "fields" not in normalized[0]
    assert normalized[1]["keys"] == ["job_field"]
    assert "unsupported_count_projection_removed" in repairs


def test_explicit_count_projection_is_preserved_in_multi_goal_proposal():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "کل آگهی‌های شغلی را بشمار و ستون عنوان را هم نمایش بده."
    count_goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
                  "goal_span": text, "fields": ["job_field"]}
    second_goal = {"operation": "group", "dataset": MARKET, "scope": "operational",
                   "goal_span": text, "keys": ["job_field"]}

    normalized, repairs = normalize_proposal_evidence(text, [count_goal, second_goal])

    assert normalized[0]["fields"] == ["job_field"]
    assert "unsupported_count_projection_removed" not in repairs


def test_multigoal_count_drops_unrequested_time_and_redundant_supporting_metric():
    from tools.conversation_constraint_evidence import normalize_proposal_evidence

    text = "کل آگهی‌های شغلی ثبت‌شده را بشمار."
    count_goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
                  "goal_span": text, "filters": [], "logic": "and",
                  "date_field": "valid_from", "date_span": "all", "format": "table"}
    supporting_goal = {"operation": "metric", "dataset": MARKET, "scope": "operational",
                       "goal_span": text, "filters": [], "logic": "and", "metric": "row_count"}

    normalized, repairs = normalize_proposal_evidence(text, [count_goal, supporting_goal])

    assert len(normalized) == 1
    assert normalized[0]["operation"] == "count"
    assert not {"date_field", "date_span", "format"} & normalized[0].keys()
    assert "unsupported_time_slots_removed" in repairs
    assert "unsupported_output_format_removed" in repairs
    assert "redundant_supporting_metric_goal_removed" in repairs


@pytest.mark.parametrize("slot,value,accepted", [
    ("fields", None, True),
    ("fields", ["job_field"], True),
    ("unknown_slot", None, False),
])
def test_provider_null_unused_slots_do_not_override_operation_contract(slot, value, accepted):
    question = "Count synthetic job postings."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": question, slot: value}
    gateway = Local(envelope(json.dumps({"dialogue_acts": [], "goals": [goal], "reply": None})))
    if accepted:
        assert slot not in gateway.classify(question).proposal["goals"][0]
        assert gateway.last_structured_proposal == [goal]
    else:
        with pytest.raises(ValueError):
            gateway.classify(question)
        assert gateway.last_semantic_diagnostics["code"] == "operation_incompatible_fields"

def test_groq_uses_same_json_schema_contract():
    class Groq(ModelGateway):
        def __init__(self):
            super().__init__(LLMSettings("groq", "https://api.groq.com/openai/v1",
                                         "qwen/qwen3.8-27b", "test", 1),
                             include_dynamic_catalog=False)

        def _send(self,url,payload):
            self.payload=payload
            data={"dialogue_acts":["greeting"],"goals":[],"reply":"Hello"}
            return json.dumps({"model":self.settings.model,"choices":[{"finish_reason":"stop",
                                "message":{"content":json.dumps(data)}}]}).encode()
    model=Groq()
    assert model.classify("hello").intent=="greeting"
    response=model.payload["response_format"]
    assert response["type"]=="json_schema"
    assert response["json_schema"]["strict"] is False
    assert response["json_schema"]["schema"]["required"]==["dialogue_acts","goals","reply"]
    variants = response["json_schema"]["schema"]["properties"]["goals"]["items"]["anyOf"]
    by_operation = {item["properties"]["operation"]["enum"][0]: item for item in variants}
    assert all(item["additionalProperties"] is False for item in variants)
    assert "relationship" in by_operation["relationship"]["properties"]
    assert "relationship" not in by_operation["forecast"]["properties"]
    assert "metric" not in by_operation["rank"]["properties"]

@pytest.mark.parametrize("result,stage",[(envelope("{","length"),"completion_length"),(envelope("{"),"json_payload"),(envelope("{}"),"dialogue_acts")])
def test_non_sensitive_validation_stage(result,stage):
    model=Local(result)
    with pytest.raises(ValueError):
        model.classify("unrelated question")
    assert model.last_semantic_error==stage


def test_missing_dialogue_acts_recovers_only_a_complete_analytical_only_envelope():
    text = "Count synthetic job postings."
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": text, "classification": "synthetic"}
    model = Local(envelope(json.dumps({"goals": [goal], "reply": None})))

    result = model.classify(text)

    assert result.intent == "count"
    assert result.proposal["dialogue_acts"] == []
    assert model.last_proposal_repairs == [
        "missing_dialogue_acts_defaulted_for_single_analytical_goal"
    ]


@pytest.mark.parametrize("text,goal_span", [
    ("Thanks, count synthetic job postings.", "Thanks, count synthetic job postings."),
    ("Count synthetic job postings and say thanks.", "Count synthetic job postings and say thanks."),
    ("Count synthetic job postings, please.", "Count synthetic job postings"),
])
def test_missing_dialogue_acts_is_rejected_when_turn_is_mixed_or_goal_span_is_partial(text, goal_span):
    goal = {"operation": "count", "dataset": MARKET, "scope": "operational",
            "goal_span": goal_span, "classification": "synthetic"}
    model = Local(envelope(json.dumps({"goals": [goal], "reply": None})))

    with pytest.raises(ValueError):
        model.classify(text)

    assert model.last_semantic_error == "dialogue_acts"


def test_provider_request_timeout_respects_bounded_configured_v1_timeout(monkeypatch):
    class Response:
        headers = {}
        def __enter__(self): return self
        def __exit__(self, *_args): return False
        def read(self, _limit): return b"{}"
    class Opener:
        def open(self, _request, *, timeout):
            observed.append(timeout)
            return Response()

    observed = []
    monkeypatch.setattr("tools.conversation_gateway.build_opener", lambda *_args: Opener())
    model = ModelGateway(LLMSettings("ollama", "http://localhost/v1", "qwen3:8b", "", 240),
                         include_dynamic_catalog=False)
    assert model._send("http://localhost/v1/chat/completions", {}) == b"{}"
    assert observed == [180]

@pytest.mark.parametrize("text,expected",[("2018 and 2019 combined",("2018-01-01","2020-01-01")),("۱۴۰۰ و ۱۴۰۱",("2021-03-21","2023-03-21"))])
def test_contiguous_year_union(text,expected):
    period=interpret_period(text,NOW)
    assert (str(period.start),str(period.end_exclusive))==expected


@pytest.mark.parametrize("text,expected", [
    ("calendar year 2025", ("2025-01-01", "2026-01-01")),
    ("year 2025", ("2025-01-01", "2026-01-01")),
    ("سال تقویمی ۱۴۰۴", ("2025-03-21", "2026-03-21")),
    ("سال میلادی 2025", ("2025-01-01", "2026-01-01")),
])
def test_explicit_named_calendar_year_is_resolved_as_half_open_year(text, expected):
    period = interpret_period(text, NOW)
    assert period is not None
    assert (str(period.start), str(period.end_exclusive)) == expected

def test_disjoint_years_not_silently_expanded():
    assert interpret_period("2018 and 2022 combined",NOW) is None

def test_projection_conflict_and_protected_field_never_discarded():
    question="Show course names from the national catalog"
    base=dict(intent="analysis",operation="select",dataset=CATALOG,scope="operational",goal_span=question)
    assert resolve_goal(base|{"fields":["course_name"],"output_fields":[]},question,NOW,None).planner_ready
    assert not resolve_goal(base|{"fields":["course_name"],"output_fields":["course_id"]},question,NOW,None).planner_ready
    assert resolve_goal(base|{"fields":["person_id"],"output_fields":["course_name"]},question,NOW,None).status=="unauthorized"


def test_temporal_evidence_cannot_be_accepted_as_an_equality_filter():
    text="Count job postings published in year 1402."
    proposal={"intent":"count","operation":"count","dataset":MARKET,"scope":"operational",
              "goal_span":text,"filters":[{"field":"activation_month","operator":"eq",
              "value":"1402","evidence":"year 1402"}]}
    result=resolve_goal(proposal,text,NOW,None,require_goal_span=True)
    assert not result.planner_ready
    assert result.issue=="misplaced_temporal_filter"


@pytest.mark.parametrize("text,proposal",[
    ("Show course names from the national catalog, at most 5 items.", {"limit":5}),
    ("Show course names from the national catalog, at most 5 items.", {"limit":5,"limit_span":"at most 5 items"}),
    ("نام دوره‌های catalog ملی را حداکثر ۵ مورد نشان بده.", {"limit":5}),
])
def test_limit_is_verified_against_one_literal_number_without_requiring_duplicate_extraction(text,proposal):
    base={"intent":"analysis","operation":"select","dataset":CATALOG,"scope":"operational",
          "goal_span":text,"fields":["course_name"]}
    result=resolve_goal(base|proposal,text,NOW,None,require_goal_span=True)
    assert result.planner_ready
    assert result.read.limit==5


def test_ambiguous_or_mismatched_limit_evidence_is_rejected():
    text="Show at most 5 course names and compare it to 5 other courses."
    proposal={"intent":"analysis","operation":"select","dataset":CATALOG,"scope":"operational",
              "goal_span":text,"fields":["course_name"],"limit":5}
    assert resolve_goal(proposal,text,NOW,None,require_goal_span=True).issue=="unverified_limit"
    proposal["limit_span"]="3 other courses"
    assert resolve_goal(proposal,text,NOW,None,require_goal_span=True).issue=="unverified_limit"


def test_unstated_limit_is_still_rejected():
    text="Show course names from the national catalog."
    proposal={"intent":"analysis","operation":"select","dataset":CATALOG,"scope":"operational",
              "goal_span":text,"fields":["course_name"],"limit":1000}
    result=resolve_goal(proposal,text,NOW,None,require_goal_span=True)
    assert not result.planner_ready
    assert result.issue=="unverified_limit"

@pytest.mark.parametrize("intent,operation",[("count","select"),("forecast","count"),("rank","select")])
def test_incompatible_intent_and_operation_cannot_become_ready(intent,operation):
    proposal={"intent":intent,"operation":operation,"dataset":CATALOG,
             "scope":"operational","goal_span":"Count courses"}
    goal=resolve_goal(proposal,"Count courses",NOW,None)
    assert not goal.planner_ready
    assert goal.issue=="incompatible_intent_operation"

@pytest.mark.parametrize("acts,reply,expected", [
    (["general"], None, ("count",)),
    (["general","thanks"], None, ("count",)),
    (["general","thanks"], None, ("count","thanks")),
    (["general"], "Here is a separate explanation.", ("count",)),
    (["clarification"], None, ("count",)),
])
def test_redundant_general_act_without_dialogue_content(acts, reply, expected):
    question = "Count all national program rules."
    goal = {"operation":"count","dataset":"national_curriculum_program_rules",
            "scope":"operational","goal_span":question}
    if acts == ["general", "thanks"] and expected == ("count", "thanks"):
        question = "Thanks. Count all national program rules."
        goal["goal_span"] = "Count all national program rules."
    gateway = Local(envelope(json.dumps({"dialogue_acts":acts,"goals":[goal],"reply":reply})))
    result = gateway.classify(question)
    assert result.intents == expected
    assert result.goals == (goal | {"intent":"count"},)
