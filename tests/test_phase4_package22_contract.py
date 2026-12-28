import json

import pytest
from jsonschema import Draft202012Validator

from tools.agent.llm_settings import LLMSettings
from tools.conversation_gateway import ModelGateway, ModelProtectedIdentityError, OPERATION_CONTRACTS
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
from tools.semantic_relationships import CATALOG


class Capture(ModelGateway):
    def __init__(self, provider, envelope):
        base = "http://offline.invalid/v1"
        super().__init__(LLMSettings(provider, base, "qwen3:8b" if provider == "ollama"
                                     else "qwen/qwen3.8-27b", "", 1),
                         include_dynamic_catalog=False)
        self.envelope = envelope

    def _send(self, url, payload):
        self.payload = payload
        body = {"content": json.dumps(self.envelope)}
        return json.dumps({"model": self.settings.model, **(
            {"message": body} if self.settings.provider == "ollama" else
            {"choices": [{"message": body}]})}).encode()

    @property
    def schema(self):
        if self.settings.provider == "ollama":
            return self.payload["format"]
        return self.payload["response_format"]["json_schema"]["schema"]

    @property
    def prompt(self):
        return self.payload["messages"][0]["content"]


def goal(operation, **slots):
    return {"operation": operation, "scope": "operational", "dataset": MARKET,
            "goal_span": "request clause", **slots}


def reply(*goals):
    return {"dialogue_acts": [], "goals": list(goals), "reply": None}


VALID = {
    "count": goal("count", date_field="published_at", date_span="2025", format="table"),
    "select": goal("select", fields=["posting_id"], limit=5, order="asc", sort="published_at"),
    "retrieve": goal("retrieve", dataset=CATALOG, limit=100),
    "group": goal("group", keys=["job_field"], date_field="published_at", date_span="2025"),
    "rank": goal("rank", keys=["job_field"], rank_by="document_count", limit=3),
    "metric": goal("metric", metric="demand_share"),
    "relationship": goal("relationship", dataset=CATALOG, relationship="course_witness"),
    "compare": goal("compare", dataset=CATALOG, relationship="course_witness"),
    "forecast": goal("forecast", date_field="published_at", date_span="next year"),
}
USER_TEXT = {
    "count": "Count postings published in 2025 as a table.",
    "select": "List the first 5 posting_id values ordered by published_at ascending.",
    "retrieve": "Retrieve curriculum descriptions about algorithms with limit 100.",
    "group": "Group postings by job_field for postings published in 2025.",
    "rank": "Rank the top 3 job fields by posting count.",
    "metric": "Find the demand_share metric for synthetic postings.",
    "relationship": "Use the course_witness relationship to connect catalog courses to evidence.",
    "compare": "Compare catalog courses with documented course evidence using course_witness.",
    "forecast": "Forecast postings for next year.",
}

BAD = {
    "count_fields": reply(goal("count", fields=["posting_id"])),
    "output_fields": reply(goal("select", output_fields=["posting_id"])),
    "missing_reply": {"dialogue_acts": [], "goals": []},
    "missing_goals": {"dialogue_acts": [], "reply": None},
    "missing_dialogue": {"goals": [], "reply": None},
    "wrong_filter_operator": reply(goal("count", filters=[
        {"field": "skills", "operator": "drop", "value": "Rust", "evidence": "Rust"},
    ])),
    "boolean_limit": reply(goal("retrieve", limit=True)),
    "retrieve_above_limit": reply(goal("retrieve", limit=101)),
    "unknown_operation": reply(goal("explode")),
    "unexpected_null": reply(goal("count", filters=None)),
    "required_null": reply(goal("count", dataset=None)),
    "date_field_without_span": reply(goal("group", keys=["job_field"], date_field="published_at")),
    "limit_span_without_limit": reply(goal("select", fields=["posting_id"], limit_span="5")),
    "unknown_date_field": reply(goal("count", date_field="unregistered_date", date_span="2025")),
    "non_context_continuation": reply(goal("count", continuation="refine")),
    "invalid_logic": reply(goal("count", logic="xor")),
    "unknown_dialogue_act": {"dialogue_acts": ["technical"], "goals": [], "reply": None},
}
UNREQUESTED_OPTIONAL_SLOTS = {
    "boolean_limit": ("limit",),
    "retrieve_above_limit": ("limit",),
    "date_field_without_span": ("date_field",),
    "limit_span_without_limit": ("limit_span",),
    "unknown_date_field": ("date_field", "date_span"),
}


@pytest.mark.parametrize("provider", ["ollama", "groq"])
@pytest.mark.parametrize("operation", VALID)
def test_all_operations_share_wire_and_parser(provider, operation):
    expected = dict(VALID[operation])
    expected["goal_span"] = USER_TEXT[operation]
    payload = reply(expected)
    gateway = Capture(provider, payload)
    result = gateway.classify(USER_TEXT[operation])
    assert Draft202012Validator(gateway.schema).is_valid(payload)
    proposal, = result.goals
    assert {k: v for k, v in proposal.items() if k != "intent"} == expected
    assert "output_fields" not in gateway.prompt
    goal_schema = gateway.schema["properties"]["goals"]["items"]
    branches = goal_schema.get("anyOf", [goal_schema])
    branch = next(item for item in branches if (
        item.get("properties", {}).get("operation", {}).get("const") == operation
        or operation in item.get("properties", {}).get("operation", {}).get("enum", ())
    ))
    assert set(OPERATION_CONTRACTS[operation].slots) - {"continuation"} <= set(branch["properties"])


@pytest.mark.parametrize("provider", ["ollama", "groq"])
@pytest.mark.parametrize("name", BAD)
def test_invalid_proposals_fail_on_wire_and_in_parser(provider, name):
    payload = BAD[name]
    gateway = Capture(provider, payload)
    request_text = "Count postings and list posting_id." if name == "count_fields" else "request clause"
    if name in UNREQUESTED_OPTIONAL_SLOTS:
        result = gateway.classify(request_text)
        proposal, = result.goals
        for slot in UNREQUESTED_OPTIONAL_SLOTS[name]:
            assert slot not in proposal
        # The schema-valid canonical proposal may omit model-added optional
        # slots that the user's request never supplied.
        wire_goals = [
            {key: value for key, value in item.items() if key != "intent"}
            for item in result.goals
        ]
        assert Draft202012Validator(gateway.schema).is_valid(
            {"dialogue_acts": [], "goals": wire_goals, "reply": None}
        )
        return
    with pytest.raises(ValueError):
        gateway.classify(request_text)
    wire_valid = Draft202012Validator(gateway.schema).is_valid(payload)
    # Ollama's schema is intentionally a provider-compatible union of fields;
    # the canonical operation contract rejects count projections in the shared
    # parser when the user explicitly requests the conflicting output.
    assert wire_valid == (name == "count_fields" and provider == "ollama")


def test_literal_constraints_and_multiple_objectives_survive():
    first = goal("count", filters=[
        {"field": "skills", "operator": "eq", "value": "Rust", "evidence": "mention Rust"},
        {"field": "skills", "operator": "neq", "value": "Java", "evidence": "exclude Java"},
    ], logic="and", date_field="published_at", date_span="2025")
    second = goal("group", keys=["job_field"])
    text = "Count postings in 2025 that mention Rust but exclude Java, and group them by job field."
    first["goal_span"] = "Count postings in 2025 that mention Rust but exclude Java"
    second["goal_span"] = "group them by job field"
    gateway = Capture("ollama", reply(first, second))
    proposals = gateway.classify(text).goals
    assert [{k: v for k, v in proposal.items() if k != "intent"} for proposal in proposals] == [first, second]


def test_reference_and_context_remain_available():
    reference = goal("count", dataset="university_courses", scope="reference", classification="real",
                     source="university_courses", scope_span="reference", classification_span="real")
    assert Capture("groq", reply(reference)).classify("Count real reference university_courses").goals
    context = {"dataset": MARKET, "operation": "count", "filter_fields": []}
    proposed = goal("count", continuation="refine", filters=[])
    gateway = Capture("ollama", reply(proposed))
    assert gateway.classify_with_context("Refine that count", context).goals[0]["continuation"] == "refine"
    assert Draft202012Validator(gateway.schema).is_valid(reply(proposed))
    with pytest.raises(ValueError):
        Capture("ollama", reply(goal("group", continuation="refine"))).classify_with_context(
            "Refine that count", context)


def test_strict_placeholders_are_canonicalised_without_losing_non_null_values(monkeypatch):
    monkeypatch.setenv("NEXUSOPS_GROQ_STRICT_STRUCTURED_OUTPUTS", "1")
    gateway = Capture("groq", reply())
    gateway.classify("request clause")
    slots = gateway.schema["properties"]["goals"]["items"]["properties"]
    filled = dict.fromkeys(slots) | goal("select", fields=["posting_id"], filters=[], limit=1)
    gateway.envelope = reply(filled)
    request = "List 1 posting_id."
    filled["goal_span"] = request
    gateway.envelope = reply(filled)
    accepted = gateway.classify(request).goals[0]
    assert accepted == (goal("select", fields=["posting_id"], filters=[], limit=1)
                        | {"goal_span": request, "intent": "analysis"})
    assert "property to null" in gateway.prompt and "Omit unused" not in gateway.prompt
    for invalid, invalid_request in (
        (filled | {"scope": None}, request),
        (filled | {"rank_by": "document_count"},
         "Rank the top 1 job fields by posting count and list posting_id."),
    ):
        gateway.envelope = reply(invalid)
        with pytest.raises(ValueError):
            gateway.classify(invalid_request)
    del filled["source"]
    gateway.envelope = reply(filled)
    with pytest.raises(ValueError):
        gateway.classify("request clause 1")


def test_protected_field_preserves_authorization_classification():
    gateway = Capture("ollama", reply(goal("select", fields=["person_id"])))
    with pytest.raises(ModelProtectedIdentityError):
        gateway.classify("request clause")


@pytest.mark.parametrize("payload", [
    reply(goal("count", filters=[])),
    {"dialogue_acts": ["capabilities"], "goals": [], "reply": "I can count postings."},
    {"dialogue_acts": ["clarification"], "goals": [], "reply": "Which dataset?"},
])
def test_unrestricted_dialogue_and_clarification_match_contract(payload):
    gateway = Capture("ollama", payload)
    result = gateway.classify("request clause")
    assert Draft202012Validator(gateway.schema).is_valid(payload)
    assert result.reply == payload["reply"]
