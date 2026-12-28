import pytest
from tools.agent.llm_settings import LLMSettings, load_v1_settings
from tools.conversation_gateway import ModelGateway, source_span
from tools.conversation_calendar import civil_date
from datetime import date


@pytest.fixture(autouse=True)
def _use_static_dataset_registry(monkeypatch):
    """Keep semantic selection unit tests independent of a live ES registry."""
    monkeypatch.setattr(
        "tools.dataset_registry.list_active_dynamic_dataset_contracts",
        lambda *args, **kwargs: [],
    )

@pytest.mark.parametrize("task", ["understanding", "generation", "memory", "reasoning"])
def test_explicit_task_selection(task):
    with pytest.raises(ValueError, match="Configure"):
        load_v1_settings(task, {"OLLAMA_MODEL":"qwen3:8b"})
    prefix = "NEXUSOPS_V1_" + task.upper()
    env = {prefix+"_PROVIDER":"ollama", prefix+"_MODEL":"qwen3:8b"}
    assert load_v1_settings(task, env).model == "qwen3:8b"
    env[prefix+"_MODEL"] = "Qwen3:4B"
    with pytest.raises(ValueError, match="retired"):
        load_v1_settings(task, env)

@pytest.mark.parametrize("name", ["qwen3:4b","ollama/qwen3:4b-q4_K_M","Qwen/Qwen3-4B"])
def test_direct_gateway_rejects_retired(name):
    with pytest.raises(ValueError):
        ModelGateway(LLMSettings("ollama", "unused", name, "", 1))

def test_grounded_span():
    assert source_span("در ۲۰۲۴ چند آگهی SQL داشتیم؟", "2024") == "۲۰۲۴"
    assert source_span("تقاضای C++ چیست؟", "c++") == "C++"
    with pytest.raises(ValueError):
        source_span("PostgreSQL", "SQL")
    with pytest.raises(ValueError):
        source_span("سال آینده", "next year")

def test_persian_calendar():
    assert civil_date(1403,12,30) == date(2025,3,20)
    assert civil_date(1404,1,1) == date(2025,3,21)
    with pytest.raises(ValueError):
        civil_date(1402,12,30)

@pytest.mark.parametrize(("expression", "start", "end"), [
    ("مارس ۲۰۲۴", "2024-03-01", "2024-04-01"),
    ("from March to May 2024", "2024-03-01", "2024-06-01"),
    ("از فروردین تا خرداد ۱۴۰۳", "2024-03-20", "2024-06-21"),
    ("before 2024", None, "2024-01-01"),
    ("after 2024-02-29", "2024-03-01", None),
])
def test_extended_periods(expression, start, end):
    from datetime import datetime, timezone
    from tools.conversation_semantics import interpret_period
    actual = interpret_period(expression, datetime(2026, 12, 12, tzinfo=timezone.utc))
    assert tuple(str(x) if x else None for x in (actual.start, actual.end_exclusive)) == (start, end)

def test_social_slots_are_discarded_before_grounding():
    import json
    from tools.conversation import Conversation

    class SocialGateway(ModelGateway):
        def _send(self, url, payload):
            obj = {"dialogue_acts": ["capabilities"], "goals": [], "reply": "I can help with NexusOps data."}
            return json.dumps({"model":"fixture","message":{"content":json.dumps(obj)}}).encode()

    gateway = SocialGateway(LLMSettings("ollama", "http://localhost/v1", "fixture", "", 1))
    turn = Conversation(gateway).respond("What are your capabilities?")
    assert turn.semantic.intents == ("capabilities",)
    assert turn.semantic.proposed_entities == ()
    assert turn.semantic.analytical_goals == ()

def test_natural_metric_handoff():
    from tools.conversation import Conversation
    from tools.conversation_gateway import Classification

    class Gateway:
        def classify(self, text):
            return Classification("analysis", "fixture", 0, None, None, ("analysis",), metrics=("mean_satisfaction_1_to_5",))

    turn = Conversation(Gateway()).respond("Show the average course satisfaction.")
    assert turn.semantic.metric_versions == (("mean_satisfaction_1_to_5", "1.0.0"),)
    assert turn.semantic.analytical_goals == ("analysis",)
    assert turn.semantic.clarification_reasons

@pytest.mark.parametrize(("text", "condition"), [
    ("How many job postings mention Python?", "eq"),
    ("Count job ads without Python during 2024.", "neq"),
    ("چند آگهی استخدام با Python در ۲۰۲۴ منتشر شد؟", "eq"),
])
def test_grounded_count_handoff(text, condition):
    from types import SimpleNamespace
    from tools.conversation import Conversation
    from tools.conversation_gateway import Classification

    class Gateway:
        def classify(self, text):
            from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
            evidence = "without Python" if condition == "neq" else "Python"
            proposal = {"intent": "count", "operation": "count", "dataset": IRAN_CE_POSTINGS_ID,
                        "source": text, "filters": [{"field": "skills", "operator": condition,
                                                     "value": "Python", "evidence": evidence}]}
            if "2024" in text or "۲۰۲۴" in text:
                proposal.update(date_field="published_at", date_span="2024")
            return Classification("count", "fixture", 0, None, None, ("count",), ("Python",), goals=(proposal,))

    class Access:
        def execute(self, request):
            assert request.operation == "counts"
            return SimpleNamespace(complete=True, status="success", data={"counts": {"0": 20}}, trace_id="fixture")

    turn = Conversation(Gateway(), Access()).respond(text)
    assert turn.status == "ready"
    assert turn.handoff.filters[0].operator.value == condition
    if "2024" in text or "۲۰۲۴" in text:
        assert [f.operator.value for f in turn.handoff.filters[1:]] == ["gte", "lt"]
    assert turn.semantic.goal_slots[0].filters == turn.handoff.filters
    assert turn.semantic.classification == "synthetic"


def test_personal_identifier_is_not_sent_to_gateway():
    from tools.conversation import Conversation

    class Gateway:
        def classify(self, text):
            pytest.fail("Sensitive identifier was sent to the model")

    assert Conversation(Gateway()).respond("Find student ID ST-000014").status == "unauthorized"

def test_structured_goals_keep_different_sources_and_reject_private_projection():
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.semantic_relationships import CATALOG, OUTCOMES
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

    text = "Count job postings and show national catalog course codes"
    now = datetime(2026, 12, 12, tzinfo=timezone.utc)
    posting = resolve_goal(dict(intent="count", operation="count", dataset=IRAN_CE_POSTINGS_ID,
                                source="job postings"), text, now, None)
    catalog = resolve_goal(dict(intent="analysis", operation="select", dataset=CATALOG,
                                source="national catalog", fields=["course_id"]), text, now, None)
    assert (posting.status, catalog.status) == ("ready", "ready")
    assert posting.read.fields == ()
    assert catalog.read.fields == ("course_id",)
    assert (posting.classification, catalog.classification) == ("synthetic", "real")
    private = resolve_goal(dict(intent="analysis", operation="select", dataset=OUTCOMES,
                                source="student records", fields=["person_id"]),
                           "Show student records", now, None)
    assert private.status == "unauthorized"
    assert private.read is None


def test_structured_goal_rejects_missing_literal_evidence():
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
    goal = resolve_goal(dict(intent="count", operation="count", dataset=IRAN_CE_POSTINGS_ID,
                             source="job ads", filters=[dict(field="skills", operator="neq",
                                                           value="SQL", evidence="without SQL")]),
                        "Count job ads with SQL", datetime(2026, 12, 12, tzinfo=timezone.utc), None)
    assert goal.issue == "invalid_filter"
    assert goal.read is None

def test_local_identity_checks_owner_before_composite_lookup(tmp_path):
    from types import SimpleNamespace
    from tools.conversation import Conversation
    from tools.conversation_identity import StudentIdentityAccess
    from tools.conversation_memory import ConversationOwners

    class Reader:
        def __init__(self):
            self.reads = []

        def execute(self, request):
            self.reads.append(request)
            return SimpleNamespace(status="success", complete=True, data={"total_documents": 1})

    reader = Reader()
    path = ConversationOwners(tmp_path / "synthetic.sqlite3")
    entitled = path.provision()
    owner = path.authenticate(entitled).authenticated_owner
    access = StudentIdentityAccess(reader, lambda caller, person, episode:
                                   (caller, person, episode) == (owner, "fixture-person", "fixture-episode"))
    assert Conversation(identity_access=access).resolve_student_identity(
        "fixture-person", "fixture-episode").status == "unauthorized"
    assert Conversation.authenticated(path, path.provision(), identity_access=access).resolve_student_identity(
        "fixture-person", "fixture-episode").status == "unauthorized"
    assert reader.reads == []
    result = Conversation.authenticated(path, entitled, identity_access=access).resolve_student_identity(
        "fixture-person", "fixture-episode")
    assert result.status == "resolved"
    assert [(f.field, f.value) for f in reader.reads[0].filters] == [
        ("person_id", "fixture-person"), ("degree_episode_id", "fixture-episode")]


def test_composite_course_key_grounds_in_one_read():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from tools.conversation_semantics import resolve_goal
    from tools.semantic_relationships import CATALOG

    class Reader:
        def execute(self, request):
            assert request.operation == "count"
            assert [(f.field, f.value) for f in request.filters] == [
                ("program_id", "P-1"), ("course_id", "CSE-112")]
            return SimpleNamespace(status="success", complete=True, trace_id="fixture", data={"total_documents": 1})

    goal = resolve_goal(dict(intent="analysis", operation="select", dataset=CATALOG,
                             source="national catalog", fields=["course_name"], filters=[
                                 dict(field="program_id", operator="eq", value="P-1", evidence="program P-1"),
                                 dict(field="course_id", operator="eq", value="CSE-112", evidence="course CSE-112"),
                             ]), "Show the name of course CSE-112 in program P-1 from the national catalog.",
                        datetime(2026, 12, 12, tzinfo=timezone.utc), Reader())
    assert goal.status == "ready"
    assert [entity.canonical for entity in goal.entities] == ["P-1", "CSE-112"]

def test_reference_does_not_require_spoken_internal_id():
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal

    proposal = dict(intent="count", operation="count", dataset="job_postings",
                    source="archived job ads", scope="reference", classification="synthetic",
                    scope_span="reference dataset", classification_span="synthetic")
    now = datetime(2026, 12, 12, tzinfo=timezone.utc)
    ready = resolve_goal(proposal, "Count archived job ads in the synthetic reference dataset.", now, None)
    assert (ready.status, ready.scope, ready.classification) == ("ready", "reference", "synthetic")
    absent = resolve_goal({k: v for k, v in proposal.items() if k != "classification"}, "Count archived job ads in the reference dataset.", now, None)
    assert absent.issue == "incomplete_reference_scope"
    assert absent.read is None

@pytest.mark.parametrize(("operation", "dataset", "source", "message", "extras"), [
    ("metric", "course_skill_evidence", "syllabus evidence", "Analyze the syllabus evidence.",
     {"metric": "documented_content_alignment"}),
    ("relationship", "national_curriculum_catalog", "national curriculum catalog",
     "Analyze the national curriculum catalog.", {"relationship": "course_witness"}),
])
def test_deferred_contract_can_validate_without_row_projection(
    operation, dataset, source, message, extras
):
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal

    goal = resolve_goal(dict(intent="analysis", operation=operation, dataset=dataset,
                             source=source, **extras), message,
                        datetime(2026, 12, 12, tzinfo=timezone.utc), None)
    assert goal.status == "deferred"
    assert goal.read.operation == "count"
    assert goal.dataset == dataset


def test_course_witness_rejects_evidence_anchored_deferred_request():
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.semantic_relationships import EVIDENCE

    goal = resolve_goal(
        dict(intent="analysis", operation="relationship", dataset=EVIDENCE,
             source="syllabus evidence", relationship="course_witness"),
        "Analyze the syllabus evidence.", datetime(2026, 12, 12, tzinfo=timezone.utc), None,
    )
    assert goal.status == "needs_clarification"
    assert goal.issue == "relationship_not_applicable"
    assert goal.read is None

def test_malformed_nested_span_abstains():
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.semantic_relationships import CATALOG

    goal = resolve_goal(dict(intent="count", operation="count", dataset=CATALOG, source=123),
                        "How many catalog rows?", datetime(2026, 12, 12, tzinfo=timezone.utc), None)
    assert goal.issue == "invalid_source_scope"
    assert goal.read is None

@pytest.mark.parametrize(("operation", "extras"), [
    ("count", {"metric": "record_count"}),
    ("group", {"metric": "row_count", "fields": ["job_field"], "keys": ["job_field"]}),
])
def test_supporting_count_label_does_not_defer(operation, extras):
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

    goal = resolve_goal(dict(intent="analysis", operation=operation, dataset=IRAN_CE_POSTINGS_ID,
                             source="job postings", **extras), "Summarize job postings.",
                        datetime(2026, 12, 12, tzinfo=timezone.utc), None)
    assert goal.status == "ready"
    assert goal.metrics == ()
    assert goal.read.fields == ()


def test_metric_input_projection_is_derived_from_registry():
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

    goal = resolve_goal(dict(intent="analysis", operation="metric", dataset=IRAN_CE_POSTINGS_ID,
                             source="job postings", metric="peak_year", fields=["published_at"]),
                        "Find the peak publication year for job postings.",
                        datetime(2026, 12, 12, tzinfo=timezone.utc), None)
    assert goal.status == "deferred"
    assert goal.metrics == (("peak_year", "1.0.0"),)
    assert goal.read.fields == ()
    assert goal.read.operation == "count"

def test_group_ranking_retains_measure_and_limit_as_deferred():
    from datetime import datetime, timezone
    from tools.conversation_semantics import Ranking, resolve_goal
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

    proposal = dict(intent="rank", operation="group", dataset=IRAN_CE_POSTINGS_ID, source="job postings",
                    keys=["job_field"], rank_by="document_count", limit=3, limit_span="3", order="desc")
    text = "Rank the top 3 job fields by number of job postings."
    now = datetime(2026, 12, 12, tzinfo=timezone.utc)
    goal = resolve_goal(proposal, text, now, None)
    assert goal.status == "deferred"
    assert goal.ranking == Ranking("document_count", "desc", 3)
    del proposal["rank_by"]
    assert resolve_goal(proposal, text, now, None).issue == "missing_ranking_parameters"

def test_reference_and_operational_scope_bound_to_goal_span():
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.semantic_relationships import CATALOG

    text = "Count synthetic reference archived ads, then count national catalog courses"
    now = datetime(2026, 12, 12, tzinfo=timezone.utc)
    catalog = dict(intent="count", operation="count", dataset=CATALOG, source="national catalog",
                   goal_span="count national catalog courses")
    goal = resolve_goal(catalog, text, now, None, require_goal_span=True)
    assert (goal.scope, goal.classification, goal.status) == ("operational", "real", "ready")
    del catalog["goal_span"]
    missing = resolve_goal(catalog, text, now, None, require_goal_span=True)
    assert missing.issue == "missing_goal_span"
    assert missing.read is None

def test_reference_entity_grounding_uses_explicit_classification():
    from types import SimpleNamespace
    from tools.conversation_semantics import ground_entities

    class Reader:
        def execute(self, request):
            assert (request.scope, request.classification) == ("reference", "synthetic")
            assert request.facets[0][1].value == "python"
            return SimpleNamespace(status="success", complete=True, trace_id="fixture", data={"counts": {"0": 1}})

    hits = ground_entities(("Python",), "job_postings", Reader(), field="skills",
                           scope="reference", classification="synthetic")
    assert [hit.canonical for hit in hits] == ["python"]

def test_metric_planner_readiness_distinct_from_runtime():
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

    params = dict(intent="analysis", operation="metric", dataset=IRAN_CE_POSTINGS_ID,
                  source="job postings", metric="peak_year")
    clock = datetime(2026, 12, 12, tzinfo=timezone.utc)
    ready = resolve_goal(params, "Peak publication year of job postings", clock, None)
    assert ready.planner_ready
    assert ready.runtime_capability == "deferred"
    params["metric"] = "demand_share"
    incomplete = resolve_goal(params, "What is the demand share in job postings?", clock, None)
    assert not incomplete.planner_ready
    assert incomplete.issue == "missing_metric_skill"

def test_single_goal_narrow_optional_span_does_not_invalidate_source():
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.semantic_relationships import CATALOG

    text = "Please show national catalog course codes."
    proposal = dict(intent="analysis", operation="select", dataset=CATALOG, fields=["course_id"],
                    source=text, goal_span="show national catalog course codes")
    now = datetime(2026, 12, 12, tzinfo=timezone.utc)
    assert resolve_goal(proposal, text, now, None).planner_ready
    assert not resolve_goal(proposal, text, now, None, require_goal_span=True).planner_ready


# Phase 4A resolver correction safeguards

@pytest.mark.parametrize("job_hits,skill_hits,explicit,expected", [
    (0, 10, False, None),
    (10, 10, False, "job_field"),
    (0, 10, True, None),
    (0, 0, False, None),
])
def test_v1_entity_field_selection_is_grounded(
    job_hits, skill_hits, explicit, expected
):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from tools.conversation_semantics import resolve_goal
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

    class Reader:
        def execute(self, request):
            counts = {}
            for label, condition in request.facets:
                counts[label] = (
                    skill_hits if condition.field == "skills"
                    else job_hits
                )
            return SimpleNamespace(
                complete=True,
                status="success",
                trace_id="fixture",
                data={"counts": counts},
            )

    text = (
        "Count job ads excluding job field SQL."
        if explicit
        else "Count job ads without SQL."
    )

    proposal = {
        "intent": "count",
        "operation": "count",
        "dataset": IRAN_CE_POSTINGS_ID,
        "source": "job ads",
        "goal_span": text,
        "filters": [{
            "field": "job_field",
            "operator": "neq",
            "value": "SQL",
            "evidence": (
                "excluding job field SQL"
                if explicit else "without SQL"
            ),
        }],
    }

    goal = resolve_goal(
        proposal, text, datetime.now(timezone.utc), Reader()
    )

    if expected is None:
        assert goal.status == "needs_clarification"
        assert goal.read is None
    else:
        assert goal.status == "ready"
        assert goal.read.filters[0].field == expected
        assert goal.read.filters[0].operator.value == "neq"


@pytest.mark.parametrize("word,expected", [
    ("largest", True),
    ("lowest", False),
])
def test_v1_peak_year_semantic_direction(word, expected):
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

    text = (
        f"Which publication year had the {word} "
        "number of job ads?"
    )

    proposal = {
        "intent": "rank",
        "operation": "rank",
        "dataset": IRAN_CE_POSTINGS_ID,
        "source": "job ads",
        "goal_span": text,
        "rank_by": "document_count",
        "keys": ["publication_years"],
    }

    if expected:
        proposal.update(operation="metric", metric="peak_year", keys=[])
    goal = resolve_goal(
        proposal, text, datetime.now(timezone.utc), None
    )

    has_peak = any(
        metric[0] == "peak_year" for metric in goal.metrics
    )

    assert has_peak is expected

    if expected:
        assert goal.operation == "metric"
        assert goal.status == "deferred"


def test_v1_invalid_reference_source_is_not_recovered():
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

    text = "Count job ads from a reference dataset."

    proposal = {
        "intent": "count",
        "operation": "count",
        "dataset": IRAN_CE_POSTINGS_ID,
        "source": IRAN_CE_POSTINGS_ID,
        "goal_span": text,
    }

    goal = resolve_goal(
        proposal, text, datetime.now(timezone.utc), None
    )

    assert goal.status == "needs_clarification"
    assert goal.read is None


def test_v1_schema_mentions_do_not_hide_unresolved_entities():
    from types import SimpleNamespace
    from tools.conversation_semantics import resolved_schema_mentions

    goal = SimpleNamespace(
        planner_ready=True,
        dataset="national_curriculum_catalog",
        read=SimpleNamespace(fields=("course_id",), keys=()),
    )

    proposal = {
        "source": "national course catalog course ID Python"
    }

    result = resolved_schema_mentions(
        ["national course catalog", "course ID", "Python"],
        proposal,
        goal,
    )

    assert result == {"course ID"}
def test_v1_provider_rate_limit_cooldown():
    from unittest.mock import patch
    from tools.conversation_gateway import (
        ModelGateway,
        ModelRateLimitError,
        parse_retry_after,
    )
    from tools.agent.llm_settings import LLMSettings

    assert parse_retry_after("542") == 542

    settings = LLMSettings(
        "groq",
        "https://api.groq.com/openai/v1",
        "qwen/qwen3.8-27b",
        "",
        40,
    )

    gateway = ModelGateway(settings)

    with patch.object(
        gateway,
        "_send",
        side_effect=ModelRateLimitError(542)
    ) as transport:

        for _ in range(2):
            with pytest.raises(ModelRateLimitError):
                gateway.classify("Count Python job postings.")

        assert transport.call_count == 1
        assert gateway.last_rate_limit
        assert 0 < gateway.retry_after_seconds <= 542


@pytest.mark.parametrize("text,source,scope_span,classification_span", [
    ("Count archived job ads from artificial training records.", "archived job ads", "training records", "artificial"),
    ("آگهی‌های سایت کاریابی از داده‌های شبیه‌سازی‌شده آرشیوی را بشمار", "آگهی‌های سایت کاریابی", "آرشیوی", "شبیه‌سازی‌شده"),
])
def test_reference_interpretation_is_model_owned(text, source, scope_span, classification_span):
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    proposal = dict(intent="count", operation="count", dataset="job_postings", source=source,
                    scope="reference", classification="synthetic", scope_span=scope_span,
                    classification_span=classification_span)
    now = datetime.now(timezone.utc)
    goal = resolve_goal(proposal, text, now, None)
    assert (goal.status, goal.scope, goal.classification) == ("ready", "reference", "synthetic")
    for key in ("scope_span", "classification_span", "classification"):
        assert not resolve_goal({k:v for k,v in proposal.items() if k != key}, text, now, None).planner_ready
    assert not resolve_goal(proposal | {"dataset": "unknown"}, text, now, None).planner_ready

def test_configured_model_owns_dialogue_even_for_legacy_phrase():
    from tools.conversation import Conversation
    from tools.conversation_gateway import Classification

    class Gateway:
        def classify(self, text):
            assert text == "hello"
            return Classification("greeting", "fixture", 0, None, None,
                                  ("greeting",), reply="Welcome to a new discussion.")

    assert Conversation(Gateway()).respond("hello").response == "Welcome to a new discussion."

def test_gateway_receives_registry_catalog_without_keyword_gate():
    import json
    from tools.conversation_gateway import ModelGateway
    from tools.agent.llm_settings import LLMSettings

    class Gateway(ModelGateway):
        def _send(self, url, payload):
            prompt = payload["messages"][0]["content"]
            assert ("Reference catalog" in prompt or
                    "Reference datasets/classifications:" in prompt)
            assert '"job_postings"' in prompt
            assert "classification_span" in payload["format"]["properties"]["goals"]["items"]["properties"]
            return json.dumps({"model": "fixture", "message": {"content": json.dumps({
                    "dialogue_acts": ["greeting"], "goals": [], "reply": "Welcome."
            })}}).encode()

    gateway = Gateway(LLMSettings("ollama", "http://localhost/v1", "fixture", "", 1))
    assert gateway.classify("Hello").reply == "Welcome."


def test_stabilization_checkpoint_retries_without_duplicate_ids(tmp_path, monkeypatch):
    import json
    from scripts import phase4a_stabilization_evaluation as evaluation
    from tools.conversation_gateway import Classification

    case = {"id": "retry-test", "text": "Count catalog entries", "language": "en",
            "expected": {"status": "ready", "goals": []}}
    output = tmp_path / "results.json"
    output.write_text(json.dumps([{**case, "proposal": None, "exact": False}]))
    class Gateway:
        def classify(self, text):
            return Classification("count", "fixture", 0, None, None, ("count",))
    monkeypatch.setattr(evaluation, "sleep", lambda _: None)
    evaluation.evaluate([case], None, Gateway(), output)
    rows = json.loads(output.read_text())
    assert len(rows) == 1
    assert rows[0]["proposal"]["model"] == "fixture"


@pytest.mark.parametrize("source", [None, "job_postings_synthetic_iran_ce", "posting"])
def test_operational_source_is_registry_selection_not_required_quote(source):
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
    text = "Give the posting count after excluding SQL."
    proposal = dict(intent="count", operation="count", dataset=IRAN_CE_POSTINGS_ID,
                    scope="operational", goal_span=text)
    if source is not None:
        proposal["source"] = source
    goal = resolve_goal(proposal, text, datetime.now(timezone.utc), None)
    assert goal.status == "ready"
    assert goal.dataset == IRAN_CE_POSTINGS_ID


def test_inferred_source_requires_grounded_clause_and_explicit_scope(monkeypatch):
    from datetime import datetime, timezone
    from tools.conversation_semantics import resolve_goal
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
    # The negative case includes an unknown dynamic ID. Keep this unit test
    # deterministic by making the active-contract lookup return no match.
    monkeypatch.setattr(
        "tools.dataset_registry.get_active_dynamic_dataset_contract",
        lambda *args, **kwargs: None,
    )
    now = datetime.now(timezone.utc)
    text = "How many postings?"
    proposal = dict(intent="count", operation="count", dataset=IRAN_CE_POSTINGS_ID,
                    scope="operational", goal_span=text, source=IRAN_CE_POSTINGS_ID)
    for changes in (dict(goal_span="invented text"), dict(scope="reference"),
                    dict(dataset="unknown"), dict(source="invented source")):
        assert not resolve_goal(proposal | changes, text, now, None).planner_ready
    assert not resolve_goal({k:v for k,v in proposal.items() if k != "scope"}, text, now, None).planner_ready


def test_explicit_operational_scope_preserves_exclusion_handoff():
    from types import SimpleNamespace
    from tools.conversation import Conversation
    from tools.conversation_gateway import Classification
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

    text = "Give the posting count after excluding SQL."

    class Gateway:
        def classify(self, message):
            return Classification("count", "fixture", 0, None, None, ("count",),
                                  ("SQL",), ("excluding SQL",), metrics=("row_count",),
                                  goals=(dict(intent="count", operation="count", dataset=IRAN_CE_POSTINGS_ID,
                                              scope="operational", goal_span=message,
                                              source=IRAN_CE_POSTINGS_ID,
                                              filters=[dict(field="skills", operator="neq",
                                                            value="SQL", evidence="excluding SQL")]),))

    class Access:
        def execute(self, request):
            assert request.operation == "counts"
            return SimpleNamespace(complete=True, status="success", data={"counts": {"0": 20}},
                                   trace_id="fixture")

    turn = Conversation(Gateway(), Access()).respond(text)
    assert turn.status == "ready"
    assert turn.handoff.dataset == IRAN_CE_POSTINGS_ID
    assert turn.handoff.filters[0].operator.value == "neq"
    assert turn.handoff.filters[0].value == "sql"
