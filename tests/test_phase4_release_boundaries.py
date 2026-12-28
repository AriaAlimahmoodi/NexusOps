import pytest

from tests.test_phase3_analytical_access import Client, read
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapterError
from tools.agent.conversation_session import ConversationSession
from tools.analytical_access import AnalyticalAccess
from tools.conversation import Conversation
from tools.conversation_gateway import Classification, ModelRateLimitError
from tools.semantic_relationships import CATALOG


class NoRead:
    def execute(self, *args, **kwargs):
        pytest.fail("A rejected or deferred request attempted a data read.")


class Gateway:
    def __init__(self, *, intent="analysis", goals=(), error=None):
        self.intent = intent
        self.goals = goals
        self.error = error

    def classify(self, text):
        if self.error:
            raise self.error
        intent = self.intent[0] if isinstance(self.intent, tuple) else self.intent
        intents = self.intent if isinstance(self.intent, tuple) else (intent,)
        return Classification(intent, "fixture", 0, None, None, intents, goals=self.goals)


@pytest.mark.parametrize("text,pattern", [
    ("Count courses", "interpret"),
    ("تعداد درس‌ها", "تفسیر"),
])
def test_invalid_model_output_is_not_user_ambiguity(text, pattern):
    turn = Conversation(Gateway(error=ValueError("private diagnostic")), NoRead()).respond(text)
    assert turn.status == "semantic_failure" and pattern in turn.response
    assert "private diagnostic" not in turn.response
    assert turn.handoff is None and turn.evidence is None


def test_supported_goal_alongside_unsupported_operation_does_not_read():
    text = "Count courses and delete the catalog."
    proposal = dict(intent="count", operation="count", dataset=CATALOG,
                    scope="operational", goal_span="Count courses")
    turn = Conversation(Gateway(intent=("count", "unsupported"), goals=(proposal,)), NoRead()).respond(text)
    assert turn.status == "unsupported" and turn.handoff is None


@pytest.mark.parametrize("error,rate_limited,phrase", [
    (RuntimeError("provider unavailable"), False, "unavailable"),
    (ModelRateLimitError(40), True, "rate limited"),
])
def test_provider_failures_have_distinct_responses(error, rate_limited, phrase):
    turn = Conversation(Gateway(error=error), NoRead()).respond("Count courses")
    assert turn.status == "infrastructure_failure" and turn.rate_limited == rate_limited
    assert phrase in turn.response and turn.handoff is None


def test_forecast_is_deferred_and_genuine_ambiguity_stays_clarification():
    forecast = Conversation(Gateway(intent="forecast"), NoRead()).respond("Forecast next year")
    ambiguous = Conversation(Gateway(), NoRead()).respond("How many?")
    assert forecast.status == "deferred" and "V1.1" in forecast.response
    assert ambiguous.status == "needs_clarification" and ambiguous.handoff is None


@pytest.mark.parametrize("text", [
    "How many are there?", "So how many are there?", "How many are they?",
    "What is the count?", "چند تا هستند؟", "چند هستند؟",
])
def test_unbound_count_never_invents_a_dataset_or_calls_a_model(text):
    class NoModel:
        def classify(self, *_args, **_kwargs):
            pytest.fail("An unbound count must not invoke the model.")

    turn = Conversation(NoModel(), NoRead()).respond(text)
    assert turn.status == "needs_clarification"
    assert turn.handoff is None and turn.evidence is None


def test_wrong_operation_parameters_are_invalid_without_read():
    text = "Count the courses."
    goal = dict(intent="count", operation="count", dataset=CATALOG, scope="operational",
                goal_span=text, fields=["course_name"])
    turn = Conversation(Gateway(intent="count", goals=(goal,)), NoRead()).respond(text)
    assert turn.status == "invalid_request" and turn.handoff is None


@pytest.mark.parametrize("text", ["Count courses without lab work.", "تعداد درس‌ها بدون آزمایشگاه"])
def test_omitted_exclusion_cannot_produce_a_verified_unfiltered_read(text):
    goal = dict(intent="count", operation="count", dataset=CATALOG, scope="operational", goal_span=text)
    turn = Conversation(Gateway(intent="count", goals=(goal,)), NoRead()).respond(text)
    assert turn.status == "needs_clarification" and turn.handoff is None


def test_unresolved_entity_ends_after_grounding_without_a_result_read():
    text = "Count courses with code MISSING."
    proposal = dict(intent="count", operation="count", dataset=CATALOG, scope="operational",
                    goal_span=text, filters=[dict(field="course_id", operator="eq",
                                                 value="MISSING", evidence="code MISSING")])
    backend = Client({CATALOG: []})
    session = ConversationSession(Conversation(Gateway(intent="count", goals=(proposal,)), read(backend)))
    reply = session.respond(text)
    assert reply.turn.status == "unresolved_entity" and reply.execution is None
    assert len(backend.calls) == 1


@pytest.mark.parametrize("operation,status", [("count", "verified"), ("select", "insufficient_data")])
def test_empty_read_distinguishes_zero_count_from_empty_retrieval(operation, status):
    text = "Read the empty catalog."
    intent = "count" if operation == "count" else "analysis"
    proposal = dict(intent=intent, operation=operation, dataset=CATALOG, scope="operational", goal_span=text)
    if operation == "select":
        proposal["fields"] = ["course_name"]
    session = ConversationSession(Conversation(Gateway(intent=intent, goals=(proposal,)), read(Client({CATALOG: []}))))
    reply = session.respond(text)
    assert reply.turn.status == status and reply.execution.complete
    assert bool(session.recall_last_verified()) is (operation == "count")


def test_backend_failure_is_never_an_empty_or_verified_result():
    class FailedAdapter:
        def execute_read(self, plan, budget):
            raise ElasticsearchAdapterError("Internal test detail", details={"code": "unavailable"})

    text = "Count courses."
    proposal = dict(intent="count", operation="count", dataset=CATALOG, scope="operational", goal_span=text)
    gateway = Gateway(intent="count", goals=(proposal,))
    session = ConversationSession(Conversation(gateway, AnalyticalAccess(FailedAdapter())))
    reply = session.respond(text)
    assert reply.turn.status == "backend_failure" and "Internal test detail" not in reply.turn.response
    assert not reply.execution.complete and not reply.execution.steps[0].read.data
    assert session.recall_last_verified() is None
