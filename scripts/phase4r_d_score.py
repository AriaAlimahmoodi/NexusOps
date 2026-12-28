"""Score proposal fields independently and replay B using the existing pipeline."""
import argparse
from collections import Counter
import json
from pathlib import Path

from scripts.phase4r_b_semantic_compare import FixtureAccess, _compare, _goal_view
from tools.agent.conversation_session import ConversationSession
from tools.agent.llm_settings import load_v1_fallback_settings
from tools.conversation import Conversation
from tools.conversation_gateway import ModelGateway


def proposals(row):
    message = row["native_response"]["message"]
    if row["path"] == "D":
        goals = []
        for call in message.get("tool_calls", []):
            function = call["function"]
            if function["name"] == "propose_goal":
                args = function["arguments"]
                args = json.loads(args) if isinstance(args, str) else args
                if not isinstance(args, dict):
                    raise ValueError("Tool arguments must be an object.")
                goals.append(args)
            elif function["name"] != "respond":
                raise ValueError("Unregistered diagnostic function.")
        return goals
    return json.loads(message.get("content") or "{}").get("goals", [])


def slots(wanted, actual):
    """Compare only slots directly observable before application grounding."""
    expected = [wanted["goal"]] if wanted.get("goal") else wanted.get("goals") or []
    if not expected:
        # A protected, unsupported or ambiguous request needs a status score.
        return None
    if len(expected) != len(actual):
        return {"objective_count": False}
    matches = {"objective_count": True}
    for key in ("operation", "dataset", "scope", "fields", "keys", "relationship"):
        default = [] if key in {"fields", "keys"} else None
        matches[key] = all(want.get(key, default) == got.get(key, default)
                           for want, got in zip(expected, actual))
    matches["filters"] = all(
        want["filters"] == [[item["field"], item["operator"], item["value"].casefold()]
                            for item in got.get("filters", [])]
        for want, got in zip(expected, actual)
    )
    matches["metric_ids"] = all(
        [metric if isinstance(metric, str) else metric[0] for metric in want["metrics"]] == ([got["metric"]] if got.get("metric") else [])
        for want, got in zip(expected, actual)
    )
    matches["date_presence"] = all(bool(want["dates"]) == bool(got.get("date_span"))
                                   for want, got in zip(expected, actual))
    return matches


class Replay(ModelGateway):
    response: dict
    def _send(self, url, payload):
        return json.dumps(self.response).encode()


def seeded_session(gateway, seed):
    session = ConversationSession(Conversation(gateway, FixtureAccess()))
    gateway.response = {"model": "controlled-fixture", "message": {"content": json.dumps({
        "dialogue_acts": [], "goals": [seed["proposal"]], "reply": None,
    })}}
    reply = session.respond(seed["text"])
    if reply.turn.status != "verified":
        raise ValueError(f"Controlled prior count did not verify: {reply.turn.status}")
    return session


def score(report):
    gateway = Replay(load_v1_fallback_settings())
    counts = Counter()
    for row in report["turns"]:
        if row["state"] != "observed":
            counts[row["path"], row["state"]] += 1
            continue
        wanted = row["expected"]
        path = row["path"]
        try:
            actual = proposals(row)
            result = slots(wanted, actual)
        except (ValueError, KeyError, TypeError, AttributeError):
            result = {"proposal_shape": False}
        row["proposal_slot_matches"] = result
        counts[path, "observed"] += 1
        if result is not None:
            counts[path, "partial_contract_scored"] += 1
            counts[path, "partial_contract_matched"] += all(result.values())
            for slot, matched in result.items():
                counts[path, f"{slot}_scored"] += 1
                counts[path, f"{slot}_matched"] += matched
        if path == "B":
            seed = row.get("seed")
            if seed:
                session = seeded_session(gateway, seed)
                gateway.response = row["native_response"]
                turn = session.respond(wanted["text"]).turn
            else:
                gateway.response = row["native_response"]
                turn = Conversation(gateway, FixtureAccess()).respond(wanted["text"])
            semantic = turn.semantic
            if semantic is None:
                raise RuntimeError("Expected a semantic result for this evaluation.")
            row["replayed"] = {
                "status": turn.status, "semantic_status": semantic.status,
                "intents": list(semantic.intents),
                "goals": _goal_view(semantic.resolved_goals, full=wanted["shape"] == "full"),
            }
            row["replay_diagnostic"] = gateway.last_semantic_diagnostics
            # Session-result statuses require a controlled verified history.
            if not seed and row["fixture"].endswith("phase4_an_remaining_v1.json"):
                counts["C", "session_status_unscored"] += 1
            else:
                counts["C", "scored"] += 1
                counts["C", "matched"] += _compare(row["replayed"], wanted)
    report["counts"] = {f"{path}.{metric}": count for (path, metric), count in sorted(counts.items())}
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = score(json.loads(args.input.read_text(encoding="utf-8")))
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(result["counts"])
