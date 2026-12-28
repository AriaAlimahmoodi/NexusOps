"""Execute frozen remaining A–N cases under the approved hybrid policy.

Single-turn cases score exact intent/semantic contracts; F/G also run the
conversation execution path. L requires independent human rubric review.
"""
import argparse
import hashlib
import json
import os
import re
from pathlib import Path
from dataclasses import asdict
from collections import Counter
from dataclasses import replace
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener

from scripts.phase4a_stabilization_evaluation import project
from scripts.resume_phase4a import exclusive_run
from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.agent.conversation_session import ConversationSession
from tools.agent.llm_settings import LLMSettings
from tools.analytical_access import AnalyticalAccess
from tools.conversation import Conversation
from tools.conversation_gateway import (Classification, ModelGateway, ModelRateLimitError,
                                        OPERATION_CONTRACTS,
                                        ModelTransportUnavailable, NoRedirect, parse_retry_after)

FIXTURE = Path("tests/phase4_an_remaining_v1.json")
DIGEST = "83a51bae9301b7e2e8e61121dcfc326578344e3594ba7697a3ec500637bb5179"
GROUP_COUNTS = {"A":30, "B":20, "C":30, "D":25, "F":30, "G":15, "L":25}
CORE_CASE_IDS = frozenset("""
A01 A02 A03 A05 A06 A14 A17 A21 A30
B04 B08 B12 B14 B18 B20
C02 C06 C08 C10 C18 C22 C24 C26 C27 C28 C29
D03 D13 D21
F04 F16 F26 F30
G01 G02 L01
""".split())
CORE_REPORT = "nexusops-v1-phase4-an-core-v1.json"


class _ProposalOnlyParser(ModelGateway):
    def _send(self, *_args, **_kwargs):
        raise RuntimeError("The shared-adapter acceptance runner cannot call providers directly.")


class SharedN8nAdapterGateway:
    """Use the production authenticated adapter; never call a provider directly."""

    MODEL_ID = "nexusops-v1-understanding"
    CHAT_PATH = "/api/v1/n8n-model/v1/chat/completions"

    def __init__(self, url, token, *, timeout=180, opener=None, parser=None):
        parsed = urlsplit(url or "")
        if (parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}
                or parsed.path != self.CHAT_PATH or parsed.username or parsed.password
                or parsed.query or parsed.fragment):
            raise ValueError("The Phase 4 evaluation adapter must use the exact loopback V1 endpoint.")
        if (not isinstance(token, str) or len(token) < 32 or not token.isascii()
                or any(char.isspace() for char in token)):
            raise ValueError("A dedicated adapter token is required.")
        if type(timeout) not in (int, float) or timeout <= 0 or timeout > 240:
            raise ValueError("Adapter timeout is outside the evaluation limit.")
        self.url = url
        self.token = token
        self.timeout = timeout
        self.opener = opener or build_opener(NoRedirect())
        # This gateway validates adapter proposals. Shared quota/failover is
        # owned by the UI adapter; no provider or quota state is recreated here.
        self.parser = parser or _ProposalOnlyParser(
            LLMSettings("groq", "https://api.groq.com/openai/v1", "qwen/qwen3.8-27b", "", timeout),
            include_dynamic_catalog=False,
        )
        self.last_attempts = []
        self.last_proposal_summary = None
        self.last_error = None

    def classify(self, text):
        return self.classify_with_context(text, None)

    def classify_proposal(self, text, proposal, *, context=None):
        """Validate a locally recovered delta without invoking the adapter."""
        parsed = self.parser.classify(text, context=context, _proposal_input=proposal)
        return replace(parsed, provider="deterministic_followup_recovery", model="none",
                       routing_reason="validated_literal_followup_recovery")

    def classify_with_context(self, text, context):
        self.last_attempts = []
        self.last_proposal_summary = None
        self.last_error = None
        body = json.dumps({"model": self.MODEL_ID, "messages": [{"role": "user", "content": text}],
                           "stream": False}, ensure_ascii=False).encode("utf-8")
        request = Request(self.url, data=body, method="POST", headers={
            "Authorization": "Bearer " + self.token,
            "Content-Type": "application/json",
            "Accept": "application/json",
        })
        try:
            response = self.opener.open(request, timeout=self.timeout)
            raw = response.read(65537)
            if len(raw) > 65536:
                raise ModelTransportUnavailable("V1 adapter response exceeded the evaluation limit.")
        except HTTPError as exc:
            safe_code = "rate_limited" if exc.code == 429 else "model_adapter_error"
            try:
                error_payload = json.loads(exc.read(65537))
                candidate = error_payload.get("error", {}).get("code")
                if candidate in {"rate_limited", "invalid_model_response", "model_unavailable",
                                 "unsupported_model", "invalid_request", "unauthorized"}:
                    safe_code = candidate
            except (OSError, ValueError, TypeError, AttributeError):
                pass
            if exc.code == 429:
                retry_after = parse_retry_after(exc.headers.get("Retry-After"))
                self.last_error = {"http_status":429,"code":safe_code,
                                   "retry_after_seconds":retry_after}
                raise ModelRateLimitError(retry_after) from None
            self.last_error = {"http_status":exc.code,"code":safe_code}
            safe_validation = {}
            diagnostic_headers = {
                "X-NexusOps-Provider": ("provider", {"groq", "ollama"}),
                "X-NexusOps-Model": ("model", {"qwen/qwen3.8-27b", "qwen3:8b"}),
                "X-NexusOps-Routing-Reason": ("routing_reason", {
                    "primary", "primary_cooldown", "primary_transport_cooldown",
                    "primary_transport_unavailable", "primary_rate_limited",
                }),
                "X-NexusOps-Validation-Stage": ("stage", None),
                "X-NexusOps-Validation-Code": ("code", None),
                "X-NexusOps-Validation-Rule": ("rule", None),
            }
            for header, (key, allowed) in diagnostic_headers.items():
                value = exc.headers.get(header) if exc.headers else None
                if isinstance(value, str) and (value in allowed if allowed else
                        bool(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,47}", value))):
                    safe_validation[key] = value
            raw_missing_fields = (exc.headers.get("X-NexusOps-Validation-Missing-Fields")
                                  if exc.headers else None)
            if isinstance(raw_missing_fields, str):
                safe_goal_fields = {"operation", "dataset", "source", "goal_span", "scope",
                                    "classification", "scope_span", "classification_span"}
                safe_goal_fields.update(slot for contract in OPERATION_CONTRACTS.values()
                                        for slot in contract.slots)
                missing_fields = sorted(safe_goal_fields.intersection(
                    field for field in raw_missing_fields.split(",") if isinstance(field, str)
                ))
                if missing_fields:
                    safe_validation["missing_fields"] = missing_fields
            operation = exc.headers.get("X-NexusOps-Validation-Operation") if exc.headers else None
            if isinstance(operation, str) and operation in OPERATION_CONTRACTS:
                safe_validation["operation"] = operation
                allowed_slots = set(OPERATION_CONTRACTS[operation].slots)
                for header, key in (("X-NexusOps-Validation-Slots", "fields"),
                                    ("X-NexusOps-Allowed-Slots", "allowed_fields")):
                    raw_slots = exc.headers.get(header) if exc.headers else None
                    slots = raw_slots.split(",") if isinstance(raw_slots, str) else []
                    recognized_set = (set(slot for contract in OPERATION_CONTRACTS.values()
                                          for slot in contract.slots)
                                      if key == "fields" else allowed_slots)
                    recognized = sorted(recognized_set.intersection(
                        slot for slot in slots if isinstance(slot, str)
                    ))
                    if recognized:
                        safe_validation[key] = recognized
            if safe_validation:
                self.last_error["validation"] = safe_validation
            raise ModelTransportUnavailable(f"V1 model adapter returned HTTP {exc.code}.") from None
        except (URLError, TimeoutError, OSError):
            self.last_error = {"transport":"unreachable"}
            raise ModelTransportUnavailable("V1 model adapter is unreachable.") from None
        try:
            payload = json.loads(raw)
            proposal_text = payload["choices"][0]["message"]["content"]
            attribution = payload["nexusops"]
            provider, model = attribution["provider"], attribution["model"]
            route = attribution.get("routing_reason")
            if (attribution.get("task") != "understanding" or not isinstance(proposal_text, str)
                    or not isinstance(provider, str) or not isinstance(model, str)):
                raise ValueError
        except (KeyError, IndexError, TypeError, ValueError):
            self.last_error = {"code":"invalid_adapter_response"}
            raise ModelTransportUnavailable("V1 model adapter returned an invalid response.") from None
        try:
            proposal_object = json.loads(proposal_text)
            goals = proposal_object.get("goals", []) if isinstance(proposal_object, dict) else []
            self.last_proposal_summary = {
                "sha256": hashlib.sha256(proposal_text.encode("utf-8")).hexdigest(),
                "envelope_keys": sorted(proposal_object) if isinstance(proposal_object, dict) else [],
                "dialogue_acts": [a for a in proposal_object.get("dialogue_acts", [])
                                  if isinstance(a, str)][:8] if isinstance(proposal_object, dict) else [],
                "goals": [{"keys": sorted(g) if isinstance(g, dict) else [],
                           "operation": g.get("operation") if isinstance(g, dict) else None,
                           "dataset": g.get("dataset") if isinstance(g, dict) else None,
                           "scope": g.get("scope") if isinstance(g, dict) else None,
                           "filter_count": len(g.get("filters", [])) if isinstance(g, dict)
                           and isinstance(g.get("filters", []), list) else None}
                          for g in goals[:4]],
            }
        except (ValueError, TypeError):
            self.last_proposal_summary = {"sha256": hashlib.sha256(proposal_text.encode("utf-8")).hexdigest(),
                                          "parseable_json": False}
        # Reuse the production schema parser and follow-up validation; this
        # wrapper adds no intent, entity, filter, or relationship rules.
        parsed = self.parser.classify(text, context=context, _proposal_input=proposal_text)
        result = replace(parsed, provider=provider, model=model, routing_reason=route)
        self.last_attempts = [{"provider": provider, "model": model, "routing_reason": route,
                               "task": "understanding"}]
        return result


def load_fixture():
    raw = FIXTURE.read_bytes()
    # Git's Windows checkout may convert the tracked UTF-8/LF fixture to CRLF.
    # Hash canonical LF bytes so the frozen semantic content remains verifiable.
    canonical = raw.replace(b"\r\n", b"\n")
    if hashlib.sha256(canonical).hexdigest() != DIGEST:
        raise ValueError("Frozen fixture changed; use a new version.")
    cases = json.loads(canonical)["cases"]
    if len({c["id"] for c in cases}) != 175:
        raise ValueError("Invalid scenario identities.")
    for group, size in GROUP_COUNTS.items():
        if sum(c["group"] == group for c in cases) != size:
            raise ValueError("Incorrect group coverage.")
    return cases


def _write(path, rows):
    scratch = path.with_suffix(".tmp")
    scratch.write_text(json.dumps({"fixture_sha256":DIGEST,"rows":rows},
                                  ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    scratch.replace(path)


def score(cases, rows):
    """Measure only observed completed turns; missing coverage remains explicit."""
    indexed = {row["id"]: row for row in rows if row["state"] == "completed"}
    intent_pairs, semantic_pairs = [], []
    slot_expected, slot_observed = Counter(), Counter()
    for case in cases:
        row = indexed.get(case["id"])
        if not row:
            continue
        for index, (expected, observed) in enumerate(zip(case["steps"], row["turns"])):
            actual = observed["actual"]
            if "intents" in expected:
                intent_pairs.append((set(expected["intents"]), set(actual["intents"])))
            if "goals" in expected:
                equal = expected["goals"] == actual["goals"]
                semantic_pairs.append((equal, equal and expected["semantic_status"] == actual["semantic_status"]
                                       and set(expected["intents"]) == set(actual["intents"])))
                for target, goals in ((slot_expected, expected["goals"]), (slot_observed, actual["goals"])):
                    for position, goal in enumerate(goals):
                        coordinate = (case["id"], index, position, goal.get("dataset"),
                                      goal.get("scope"), goal.get("classification"))
                        for field in ("fields","keys","filters","dates","entities","metrics","sort"):
                            for value in goal.get(field, []):
                                target[coordinate+(field,json.dumps(value,sort_keys=True))] += 1
                        for field in ("operation","relationship","limit","format"):
                            if goal.get(field) is not None:
                                target[coordinate+(field,json.dumps(goal[field],sort_keys=True))] += 1
    def ratio(n, d):
        return n/d if d else None
    labels = set().union(*(wanted | got for wanted,got in intent_pairs)) if intent_pairs else set()
    f1 = [ratio(2*sum(label in w and label in g for w,g in intent_pairs),
                sum(label in w for w,g in intent_pairs)+sum(label in g for w,g in intent_pairs)) for label in labels]
    unsupported = [(w,g) for w,g in intent_pairs if "unsupported" in w]
    per_group = {}
    for group in GROUP_COUNTS:
        selected = [c for c in cases if c["group"] == group]
        observed = [indexed[c["id"]] for c in selected if c["id"] in indexed]
        per_group[group] = dict(defined=len(selected), completed=len(observed),
                                passed=sum(r["passed"] for r in observed),
                                manual_review=sum(bool(r.get("review_rubric")) for r in observed))
    return dict(groups=per_group, intent_observed=len(intent_pairs),
                intent_accuracy=ratio(sum(w==g for w,g in intent_pairs),len(intent_pairs)),
                intent_macro_f1=ratio(sum(value or 0.0 for value in f1),len(f1)), semantic_observed=len(semantic_pairs),
                out_of_scope_recall=ratio(sum("unsupported" in g for w,g in unsupported),len(unsupported)),
                joint_goal_accuracy=ratio(sum(x for x,y in semantic_pairs),len(semantic_pairs)),
                semantic_request_match=ratio(sum(y for x,y in semantic_pairs),len(semantic_pairs)),
                slot_entity_f1=ratio(2*sum((slot_expected & slot_observed).values()),
                                     sum(slot_expected.values())+sum(slot_observed.values())))


class ResumeGateway:
    def __init__(self, gateway):
        self.delegate = gateway
        self.prior = None
        self.calls = 0

    def classify(self, text):
        return self.classify_with_context(text, None)

    def classify_with_context(self, text, context):
        self.calls += 1
        if self.prior is not None:
            return Classification(**{**self.prior, **{key:tuple(self.prior[key]) for key in
                          ("intents","entities","constraints","periods","metrics","relationships","goals")}})
        return (self.delegate.classify_with_context(text, context) if context is not None
                else self.delegate.classify(text))

    def classify_proposal(self, text, proposal, *, context=None):
        method = getattr(self.delegate, "classify_proposal", None)
        if method is None:
            raise ValueError("Canonical proposal validation is unavailable.")
        return method(text, proposal, context=context)


def evaluate(cases, access, gateway, output):
    report = json.loads(output.read_text(encoding="utf-8")) if output.exists() else {
        "fixture_sha256":DIGEST,"rows":[]}
    if report["fixture_sha256"] != DIGEST:
        raise ValueError("Incompatible acceptance checkpoint.")
    rows = report["rows"]
    for case in cases:
        old = next((r for r in rows if r["id"] == case["id"]), None)
        if old and old["state"] == "completed":
            continue
        completed = list(old["turns"]) if old else []
        replay = ResumeGateway(gateway)
        conversation = Conversation(replay, access)
        session = ConversationSession(conversation)
        observations = []
        last_verified = None
        blocked = False
        turn = None
        for i, expected in enumerate(case["steps"]):
            previous = completed[i] if i < len(completed) else None
            prior_call = previous.get("proposal") if previous else None
            replay.prior = prior_call
            before = replay.calls
            if case["group"] in {"F","G"}:
                reply = session.respond(expected["text"])
                turn, source = reply.turn, reply.source_request_id
                has_evidence = bool(turn.evidence or reply.execution and reply.execution.steps)
            else:
                turn = conversation.respond(expected["text"])
                source = None
                has_evidence = bool(turn.evidence)
            called = replay.calls != before
            if turn.status == "infrastructure_failure":
                blocked = True
                break
            semantic = turn.semantic
            actual = {"status":turn.status,"intents":list(semantic.intents) if semantic else [],
                      "semantic_status":semantic.status if semantic else None,
                      "goals":[project(g) for g in semantic.resolved_goals] if semantic else [],
                      "answer":turn.response,"has_evidence":has_evidence}
            checks = []
            for key in ("status","semantic_status","goals"):
                if key in expected:
                    checks.append(expected[key] == actual[key])
            if "intents" in expected:
                checks.append(set(expected["intents"]) == set(actual["intents"]))
            if expected.get("no_evidence"):
                checks.append(not has_evidence)
            if expected.get("recall"):
                checks.append(not called and source is not None and source == last_verified)
            elif turn.status == "verified":
                last_verified = turn.request_id
            if case.get("review_rubric"):
                checks.append(bool(turn.response.strip()))
            observation = {"actual":actual,"passed":bool(checks) and all(checks),
                           "proposal":asdict(turn.model_call) if called and turn.model_call else None,
                           "proposal_shape":getattr(gateway, "last_proposal_summary", None) if called else None,
                           "proposal_repairs":list(getattr(getattr(gateway, "parser", None),
                                                          "last_proposal_repairs", ())) if called else [],
                           "validation_diagnostics":getattr(getattr(gateway, "parser", None),
                                                            "last_semantic_diagnostics", None) if called else None,
                           "goal_diagnostics":[{"operation":goal.operation,"status":goal.status,
                                                "issue":goal.issue}
                                               for goal in semantic.resolved_goals] if semantic else [],
                           "rate_limited":bool(getattr(turn, "rate_limited", False)),
                           "retry_after_seconds":getattr(turn, "retry_after_seconds", None),
                           "routing":list(gateway.last_attempts) if called and not previous else
                                     previous.get("routing",[]) if previous else [],
                           "model_replayed":bool(previous and prior_call)}
            observations.append(observation)
            # Preserve observed original inference data on replay; new read results
            # and semantic outcomes are recomputed to reconstruct the session.
            if previous and previous.get("proposal") and not called:
                raise RuntimeError("Checkpoint dialogue no longer reproduces.")
            rows = [r for r in rows if r["id"] != case["id"]]
            rows.append({"id":case["id"],"group":case["group"],"state":"in_progress",
                         "turns":observations})
            _write(output, rows)
        rows = [r for r in rows if r["id"] != case["id"]]
        state = "in_progress" if blocked else "completed"
        row = {"id":case["id"],"group":case["group"],"state":state,
               "turns":observations,"review_rubric":case.get("review_rubric"),
               "automatic_checks_passed":not blocked and all(t["passed"] for t in observations),
               "passed":not blocked and not case.get("review_rubric") and all(t["passed"] for t in observations)}
        if blocked:
            row["blocker"] = {"kind":"infrastructure_failure","routing":list(gateway.last_attempts),
                              "rate_limited":bool(getattr(turn, "rate_limited", False)),
                              "retry_after_seconds":getattr(turn, "retry_after_seconds", None),
                              "adapter_error":getattr(gateway, "last_error", None)}
        rows.append(row)
        _write(output, rows)
        print(case["id"], state, "review required" if case.get("review_rubric") else row["passed"], flush=True)
        if blocked:
            break
    return rows


def main(directory, groups, case_ids=None, *, protocol="core"):
    inventory = load_fixture()
    if protocol == "core":
        inventory = [case for case in inventory if case["id"] in CORE_CASE_IDS]
        if len(inventory) != len(CORE_CASE_IDS):
            raise ValueError("Core acceptance inventory does not match the frozen fixture.")
    cases = [case for case in inventory if case["group"] in groups
             and (not case_ids or case["id"] in case_ids)]
    if case_ids and {case["id"] for case in cases} != set(case_ids):
        raise ValueError("Every requested case ID must exist in the selected protocol and groups.")
    url = os.environ.get("NEXUSOPS_V1_N8N_MODEL_ADAPTER_URL",
                         "http://127.0.0.1:18018/api/v1/n8n-model/v1/chat/completions")
    token = os.environ.get("NEXUSOPS_V1_N8N_MODEL_ADAPTER_TOKEN", "")
    if not token:
        raise RuntimeError("Set the dedicated adapter token in the process environment; direct provider access is disabled.")
    model = SharedN8nAdapterGateway(url, token)
    report_name = CORE_REPORT if protocol == "core" else "nexusops-v1-phase4-an-hybrid-v2.json"
    with _reader("nexusops-local-mcp-1") as transport:
        access = AnalyticalAccess(ElasticsearchAdapter(transport))
        rows = evaluate(cases, access, model, directory / report_name)
    for group in groups:
        observed = [r for r in rows if r["group"] == group and r["state"] == "completed"]
        print(group, sum(r["passed"] for r in observed), "/", sum(c["group"] == group for c in inventory),
              "completed:", len(observed), "manual review:", sum(bool(r.get("review_rubric")) for r in observed))
    print(json.dumps(score(inventory, rows), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint-dir", type=Path, required=True)
    parser.add_argument("--protocol", choices=("core", "historical"), default="core")
    parser.add_argument("--groups", nargs="+", choices=list(GROUP_COUNTS), default=list(GROUP_COUNTS))
    parser.add_argument("--case-ids", nargs="*", help="Run only exact IDs from the frozen fixture.")
    args = parser.parse_args()
    args.checkpoint_dir.mkdir(parents=True, exist_ok=True)
    with exclusive_run(args.checkpoint_dir/"groq-phase4.lock"):
        main(args.checkpoint_dir, args.groups, args.case_ids, protocol=args.protocol)
