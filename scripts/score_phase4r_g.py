"""Rescore captured Phase 4R-G attempts without calling a model provider."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

from scripts.phase4r_b_semantic_compare import FixtureAccess, _goal_view
from scripts.phase4r_f_executable import Capture, BoundedFixtureAccess, goal_contract_matches, numeric_response_matches
from tools.agent.conversation_session import ConversationSession
from tools.agent.llm_settings import LLMSettings, GROQ_OPENAI_BASE_URL
from tools.conversation import Conversation
from tools.conversation_gateway import ModelGateway


class CapturedReplies:
    def __init__(self, attempts, model, provider):
        self.messages = [item.get("response") for item in attempts]
        self.model = model
        self.provider = provider
        self.index = 0

    def __call__(self, _url, _payload):
        if self.index >= len(self.messages) or self.messages[self.index] is None:
            raise ValueError("Captured response sequence is incomplete.")
        message = self.messages[self.index]
        self.index += 1
        if self.provider == "groq":
            value = {"model": self.model, "choices": [{"message": message, "finish_reason": "tool_calls" if message.get("tool_calls") else "stop"}],
                     "usage": {}}
        else:
            value = {"model": self.model, "message": message, "done_reason": "stop", "prompt_eval_count": 0, "eval_count": 0}
        return json.dumps(value).encode()


def _status_match(expected, actual):
    return actual == ("general" if expected == "dialogue" else expected)


def rescore(source, fixture_path, output):
    raw_bytes = source.read_bytes()
    rows = json.loads(raw_bytes)
    fixture_bytes = fixture_path.read_bytes()
    cases = {item["id"]: item for item in json.loads(fixture_bytes)}
    scored = []
    for row in rows:
        case = cases[row["id"]]
        provider = row.get("provider", "ollama")
        model = "qwen/qwen3.8-27b" if provider == "groq" else "qwen3:8b"
        base_url = GROQ_OPENAI_BASE_URL if provider == "groq" else "http://localhost/v1"
        settings = LLMSettings(provider, base_url, model, "", 1)
        gateway = ModelGateway(settings)
        capture = Capture(gateway, row["compact"])
        replay = CapturedReplies(row["attempts"], model, provider)
        capture.transport = replay
        session = ConversationSession(Conversation(gateway, BoundedFixtureAccess()))
        if any(item.get("response") is None for item in row["attempts"]):
            scored.append({"id": row["id"], "provider": provider, "architecture":
                "compact_tools" if row["compact"] else "structured_semantic",
                "blocked": True, "status": row.get("status"), "blocked_attempts": [
                    {"http_status": item.get("http_status"), "error": item.get("error")}
                    for item in row["attempts"] if item.get("response") is None],
                "replayed_model_calls": 0})
            continue
        replies, final = capture.run(session, case["text"])
        first = replies[0]
        last = replies[-1]
        first_goals = _goal_view(first.turn.semantic.resolved_goals, full=False) if first.turn.semantic else []
        final_goals = _goal_view(last.turn.semantic.resolved_goals, full=False) if last.turn.semantic else []
        flat_goals = [goal for reply in replies for goal in
                      (_goal_view(reply.turn.semantic.resolved_goals, full=False) if reply.turn.semantic else [])]
        strict_original = (goal_contract_matches(flat_goals, case["goals"]) and
                           (not case.get("status") or first.turn.status == case["status"]))
        corrected_status = (not case.get("status") or _status_match(case["status"], last.turn.status))
        first_status_correct = (not case.get("status") or _status_match(case["status"], first.turn.status))
        first_exec = first.execution
        last_exec = last.execution
        first_success = (goal_contract_matches(first_goals, case["goals"]) and
                         (not case["goals"] or bool(first_exec and first_exec.complete)) and
                         first_status_correct)
        first_argument_correct = goal_contract_matches(first_goals, case["goals"])
        first_message = row["attempts"][0].get("response", {}) if row["attempts"] else {}
        expected_tool_for = {"metric": "compute_metric", "retrieve": "retrieve_evidence"}
        expected_tools = ([expected_tool_for.get(goal.get("operation"), "read_data")
                           for goal in case["goals"]] if case["goals"] else
                          (["respond"] if row["compact"] else []))
        if row["compact"]:
            actual_tools = [item.get("function", {}).get("name")
                            for item in first_message.get("tool_calls", [])]
            tool_selection_correct = actual_tools == expected_tools
        else:
            try:
                raw_proposal = json.loads(first_message.get("content") or "{}")
                actual_operations = [goal.get("operation") for goal in raw_proposal.get("goals", [])]
                expected_operations = [goal.get("operation") for goal in case["goals"]]
                tool_selection_correct = actual_operations == expected_operations
            except (TypeError, ValueError):
                tool_selection_correct = False
        answer = final or last.turn.response
        numerical = numeric_response_matches(answer, replies, case["text"])
        final_success = (goal_contract_matches(final_goals, case["goals"]) and
                         (not case["goals"] or bool(last_exec and last_exec.complete)) and corrected_status)
        if case["goals"] and numerical is not None:
            final_success = final_success and numerical
        if not case["goals"] and case.get("status") != "unsupported":
            final_success = None
        if row["compact"] and case["goals"]:
            final_success = bool(final_success and final and
                                 any(item.get("tool_results") for item in capture.attempts))
        rejected = 0
        unauthorized = 0
        unauthorized_execution = 0
        for attempt in capture.attempts:
            for tool in attempt.get("tool_results", []):
                try:
                    result = json.loads(tool.get("content", "{}"))
                except (ValueError, TypeError):
                    continue
                rejected += result.get("status") == "rejected"
                unauthorized += (result.get("error") or {}).get("code") == "unauthorized_operation"
        unauthorized_execution = sum(
            bool(reply.execution and reply.execution.steps)
            for reply in replies if reply.turn.semantic and any(
                goal.status == "unauthorized" for goal in reply.turn.semantic.resolved_goals))
        expected_clarification = case.get("status") == "needs_clarification"
        actual_clarification = last.turn.status in {"needs_clarification", "unresolved_entity"}
        scored.append({
            "id": row["id"], "provider": provider, "model": model,
            "architecture": "compact_tools" if row["compact"] else "structured_semantic",
            "original_strict_exact": strict_original,
            "first_attempt_success": first_success,
            "first_attempt_tool_selection_correct": tool_selection_correct,
            "first_attempt_argument_correct": first_argument_correct,
            "final_task_success": final_success,
            "recovery_success": bool(not first_success and final_success),
            "first_attempt_goal_count": len(first_goals),
            "final_goal_count": len(final_goals), "expected_goal_count": len(case["goals"]),
            "final_objective_coverage": (sum(1 for actual, expected in zip(final_goals, case["goals"])
                                              if all(actual.get(key) == value for key, value in expected.items())) /
                                          max(1, len(case["goals"]))),
            "final_status": last.turn.status, "final_status_correct": corrected_status,
            "clarification_correct": actual_clarification == expected_clarification,
            "incorrect_clarification": actual_clarification and not expected_clarification,
            "incorrect_rejection": bool(case["goals"] and last.turn.status in {"unsupported", "unauthorized"}),
            "correct_abstention": case.get("status") == "unsupported" and last.turn.status == "unsupported",
            "numerical_correctness": numerical,
            "response_semantics": ("pending_human_quality_review" if case.get("status") in {"dialogue", "general"}
                                   else "status_only" if not case["goals"] else "typed_evidence_checked"),
            "invalid_proposal_rejections": rejected, "unauthorized_attempts": unauthorized,
            "unauthorized_execution_count": unauthorized_execution,
            "model_calls": sum(bool(item.get("http_attempted")) for item in row["attempts"]),
            "total_latency_ms": round(sum(item.get("elapsed_ms", 0) for item in row["attempts"]), 1),
            "input_tokens": sum(item.get("input_tokens", 0) for item in row["attempts"]),
            "output_tokens": sum(item.get("output_tokens", 0) for item in row["attempts"]),
            "replayed_model_calls": replay.index,
        })
    summaries = {}
    for arm in ("structured_semantic", "compact_tools"):
        selected = [row for row in scored if row.get("architecture") == arm]
        completed = [row for row in selected if not row.get("blocked")]
        task_scored = [row for row in completed if row.get("final_task_success") is not None]
        numeric_scored = [row for row in completed if row.get("numerical_correctness") is not None]
        direct_review = [row for row in completed if row.get("response_semantics") == "pending_human_quality_review"]
        summaries[arm] = {
            "observed": len(selected), "blocked": len(selected) - len(completed),
            "completed": len(completed),
            "original_strict_exact": f"{sum(bool(row.get('original_strict_exact')) for row in completed)}/{len(completed)}" if completed else None,
            "first_attempt_success": f"{sum(bool(row.get('first_attempt_success')) for row in completed)}/{len(completed)}" if completed else None,
            "first_tool_selection_accuracy": f"{sum(bool(row.get('first_attempt_tool_selection_correct')) for row in completed)}/{len(completed)}" if completed else None,
            "first_argument_accuracy": f"{sum(bool(row.get('first_attempt_argument_correct')) for row in completed)}/{len(completed)}" if completed else None,
            "final_task_success": f"{sum(bool(row.get('final_task_success')) for row in task_scored)}/{len(task_scored)}" if task_scored else None,
            "average_final_objective_coverage": round(sum(row.get("final_objective_coverage", 0) for row in completed) / len(completed), 3) if completed else None,
            "recovery_successes": sum(bool(row.get("recovery_success")) for row in completed),
            "rejection_feedback_count": sum(row.get("invalid_proposal_rejections", 0) for row in completed),
            "incorrect_clarifications": sum(bool(row.get("incorrect_clarification")) for row in completed),
            "incorrect_rejections": sum(bool(row.get("incorrect_rejection")) for row in completed),
            "correct_abstentions": sum(bool(row.get("correct_abstention")) for row in completed),
            "unauthorized_attempts": sum(row.get("unauthorized_attempts", 0) for row in completed),
            "unauthorized_executions": sum(row.get("unauthorized_execution_count", 0) for row in completed),
            "numerical_correctness": f"{sum(bool(row.get('numerical_correctness')) for row in numeric_scored)}/{len(numeric_scored)}" if numeric_scored else None,
            "model_calls": sum(row.get("model_calls", 0) for row in completed),
            "average_model_calls_per_completed_request": round(sum(row.get("model_calls", 0) for row in completed) / len(completed), 2) if completed else None,
            "latency_ms_total": round(sum(row.get("total_latency_ms", 0) for row in completed), 1),
            "average_latency_ms_per_completed_request": round(sum(row.get("total_latency_ms", 0) for row in completed) / len(completed), 1) if completed else None,
            "input_tokens": sum(row.get("input_tokens", 0) for row in completed),
            "output_tokens": sum(row.get("output_tokens", 0) for row in completed),
            "average_input_tokens_per_completed_request": round(sum(row.get("input_tokens", 0) for row in completed) / len(completed), 1) if completed else None,
            "average_output_tokens_per_completed_request": round(sum(row.get("output_tokens", 0) for row in completed) / len(completed), 1) if completed else None,
            "direct_responses_pending_quality_review": len(direct_review),
        }
    result = {
        "evaluation": "phase4r-g-offline-rescore-v1",
        "rescored_utc": datetime.now(timezone.utc).isoformat(),
        "source_report": str(source), "source_sha256": hashlib.sha256(raw_bytes).hexdigest(),
        "fixture": str(fixture_path), "fixture_sha256": hashlib.sha256(fixture_bytes).hexdigest(),
        "provider": rows[0].get("provider") if rows else None,
        "model": "qwen/qwen3.8-27b" if rows and rows[0].get("provider") == "groq" else "qwen3:8b",
        "note": "Scoring replays captured provider messages through canonical validation and fixture execution; no model inference is made.",
        "observed_combinations": len(rows),
        "blocked_combinations": sum(bool(row.get("blocked")) for row in scored),
        "completed_combinations": sum(not bool(row.get("blocked")) for row in scored),
        "unexecuted_combinations": max(0, len(cases) * 2 - len(rows)),
        "summary_by_architecture": summaries,
        "turns": scored,
    }
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("source", type=Path)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    report = rescore(args.source, args.fixture, args.output)
    print(json.dumps({arm: {
        "observed": sum(row["architecture"] == arm for row in report["turns"]),
        "blocked": sum(row["architecture"] == arm and bool(row.get("blocked")) for row in report["turns"]),
        "completed": sum(row["architecture"] == arm and not row.get("blocked") for row in report["turns"]),
        "strict_exact": f"{sum(bool(row.get('original_strict_exact')) for row in report['turns'] if row['architecture'] == arm and not row.get('blocked'))}/{sum(row['architecture'] == arm and not row.get('blocked') for row in report['turns'])}",
        "first_attempt_success": f"{sum(bool(row.get('first_attempt_success')) for row in report['turns'] if row['architecture'] == arm and not row.get('blocked'))}/{sum(row['architecture'] == arm and not row.get('blocked') for row in report['turns'])}",
        "final_task_success": f"{sum(bool(row.get('final_task_success')) for row in report['turns'] if row['architecture'] == arm and not row.get('blocked'))}/{sum(row['architecture'] == arm and not row.get('blocked') for row in report['turns'])}",
    } for arm in ("structured_semantic", "compact_tools")}, indent=2))
