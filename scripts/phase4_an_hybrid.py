"""Execute frozen remaining A–N cases under the approved hybrid policy.

Single-turn cases score exact intent/semantic contracts; F/G also run the
conversation execution path. L requires independent human rubric review.
"""
import argparse
import hashlib
import json
from pathlib import Path
from dataclasses import asdict
from collections import Counter

from scripts.phase4a_stabilization_evaluation import project, ROOT
from scripts.phase4a_model_evaluation import RuntimeGateway
from scripts.resume_phase4a import exclusive_run
from scripts.verify_nexusops_v1_phase3 import _reader
from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.agent.conversation_session import ConversationSession
from tools.agent.llm_settings import LLMSettings, load_v1_fallback_settings
from tools.agent.model_failover import HybridModelGateway
from tools.agent.model_quota import QuotaSchedule
from tools.analytical_access import AnalyticalAccess
from tools.conversation import Conversation
from tools.conversation_gateway import Classification, ModelGateway

FIXTURE = Path("tests/phase4_an_remaining_v1.json")
DIGEST = "83a51bae9301b7e2e8e61121dcfc326578344e3594ba7697a3ec500637bb5179"
GROUP_COUNTS = {"A":30, "B":20, "C":30, "D":25, "F":30, "G":15, "L":25}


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
                intent_macro_f1=ratio(sum(f1),len(f1)), semantic_observed=len(semantic_pairs),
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
            row["blocker"] = {"kind":"infrastructure_failure","routing":list(gateway.last_attempts)}
        rows.append(row)
        _write(output, rows)
        print(case["id"], state, "review required" if case.get("review_rubric") else row["passed"], flush=True)
        if blocked:
            break
    return rows


def main(directory, groups):
    quota_path = directory / "groq-phase4-quota.json"
    seed_quota = ROOT / "nexusops-v1-phase4a-v4-quota.json"
    if not quota_path.exists() and seed_quota.exists():
        quota_path.write_bytes(seed_quota.read_bytes())
    model = HybridModelGateway(
        RuntimeGateway(LLMSettings("groq","https://api.groq.com/openai/v1","qwen/qwen3.8-27b","",40),
                       quota=QuotaSchedule(quota_path)),
        ModelGateway(load_v1_fallback_settings()))
    cases = [case for case in load_fixture() if case["group"] in groups]
    with _reader("nexusops-local-mcp-1") as transport:
        access = AnalyticalAccess(ElasticsearchAdapter(transport))
        rows = evaluate(cases, access, model, directory/"nexusops-v1-phase4-an-hybrid-v2.json")
    for group in groups:
        observed = [r for r in rows if r["group"] == group and r["state"] == "completed"]
        print(group, sum(r["passed"] for r in observed), "/", GROUP_COUNTS[group],
              "completed:", len(observed), "manual review:", sum(bool(r.get("review_rubric")) for r in observed))
    print(json.dumps(score(load_fixture(), rows), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--checkpoint-dir", type=Path, required=True)
    parser.add_argument("--groups", nargs="+", choices=list(GROUP_COUNTS), default=list(GROUP_COUNTS))
    args = parser.parse_args()
    args.checkpoint_dir.mkdir(parents=True, exist_ok=True)
    with exclusive_run(args.checkpoint_dir/"groq-phase4.lock"):
        main(args.checkpoint_dir,args.groups)
