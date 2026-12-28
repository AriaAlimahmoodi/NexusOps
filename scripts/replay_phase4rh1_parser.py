"""Replay Package 1.3 captures against the unmodified V1 gateway, offline."""
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
import json
import sys
from unittest.mock import patch

from replay_phase4rh1_resolver import CASES, OUT, resolve_goal
from jsonschema import Draft202012Validator
from tools.agent.llm_settings import LLMSettings
from tools.conversation_gateway import ModelGateway

ARMS = ("baseline", "candidate", "candidate-v2", "fresh")
assessment = {}
for line in (OUT / "package13-assessment.md").read_text(encoding="utf-8-sig").splitlines():
    if line.startswith("## Ollama") or line.startswith("## Groq"):
        arm = line.rsplit("historical ", 1)[-1] if line.startswith("## Ollama") else "fresh"
    if line.startswith("| ") and line.split("|")[1].strip() in CASES:
        case, *columns = [v.strip() for v in line.strip("|").split("|")]
        assessment[arm, case] = dict(complete=columns[7], category=columns[9], notes=columns[10])


def _goal_properties(schema):
    try:
        properties = schema["properties"]["goals"]["items"]["properties"]
    except (KeyError, TypeError) as exc:
        raise ValueError("Invalid goal schema.") from exc
    if not isinstance(properties, dict):
        raise ValueError("Invalid goal properties.")
    return properties


def replay(content, text, provider, model, *, strict=False, context=None, partial=False):
    gateway = ModelGateway(LLMSettings(provider, "http://offline.invalid/v1", model, "", 1))
    state = {}

    def send(url, payload):
        frame = sys._getframe(1)
        state["branches"] = {
            op: sorted(set(slots) | set(frame.f_locals["common_goal_fields"]) | {"operation"}
                       | ({"continuation"} if context and op == "count" else set()))
            for op, slots in frame.f_locals["branches"].items()
        }
        schema = payload.get("format") or payload["response_format"]["json_schema"]["schema"]
        state["schema"] = schema
        message = {"content": content}
        envelope = {"model": model}
        if provider == "ollama":
            envelope["message"] = message
        else:
            envelope["choices"] = [{"message": message}]
        return json.dumps(envelope).encode()

    def trace(frame, event, arg):
        if frame.f_code is ModelGateway.classify.__code__:
            if event == "exception" and "schema" in state:
                state.setdefault("exception", {"line": frame.f_lineno, "type": arg[0].__name__,
                                      "message": str(arg[1])})
            return trace
        return None

    with patch.object(gateway, "_send", send), patch.dict(
        "os.environ", {"NEXUSOPS_GROQ_STRICT_STRUCTURED_OUTPUTS": str(int(strict))}
    ):
        old_trace = sys.gettrace()
        sys.settrace(trace)
        try:
            result = gateway.classify(text, context=context)
        except (ValueError, TypeError) as exc:
            result = None
            state["error"] = str(exc)
        finally:
            sys.settrace(old_trace)

    schema = state["schema"]
    schema_id = sha256(json.dumps(schema, sort_keys=True, ensure_ascii=False,
                                  separators=(",", ":")).encode()).hexdigest()
    try:
        raw = json.loads(content)
    except ValueError:
        raw = None
    errors = [dict(path=list(e.absolute_path), rule=e.validator, message=e.message)
              for e in Draft202012Validator(schema).iter_errors(raw)]
    before = raw.get("goals", []) if isinstance(raw, dict) else []
    changes, downstream = [], []
    if result:
        for original, parsed in zip(before, result.goals, strict=True):
            retained = original.keys() & parsed.keys()
            changes.append(dict(retained=sorted(k for k in retained if original[k] == parsed[k]),
                                transformed={k: parsed[k] for k in retained if original[k] != parsed[k]},
                                discarded=sorted(original.keys() - parsed.keys()),
                                added={k: parsed[k] for k in parsed.keys() - original.keys()}))
            goal = resolve_goal(parsed, text, datetime(2026, 12, 13, tzinfo=timezone.utc),
                                None, require_goal_span=True)
            downstream.append(dict(status=goal.status, issue=goal.issue, planner_ready=goal.planner_ready,
                                   runtime_capability=goal.runtime_capability,
                                   period_count=len(goal.periods)))
    return dict(schema_sha256=schema_id, schema_errors=errors,
                parser="accepted" if result else "rejected",
                diagnostics=gateway.last_semantic_diagnostics,
                rejecting_condition=state.get("exception") if not result else None,
                normalized_goals=list(result.goals) if result else None, changes=changes,
                defaults=[k for k in ("goals=[]", "reply=null") if
                          result and isinstance(raw, dict) and k.split("=")[0] not in raw],
                response_semantics=dict(intents=result.intents, periods=result.periods,
                                         entities=result.entities, constraints=result.constraints)
                if result and not partial else None,
                downstream=downstream, accepted_without_goals=bool(result and not result.goals),
                parser_matrix=state["branches"], schema=schema)


def run():
    rows = []
    for arm in ARMS:
        source = (json.loads((OUT / (arm + ".json")).read_text(encoding="utf-8"))["cases"]
                  if arm != "fresh" else
                  [json.loads(line) for line in (OUT / "package13-fresh.jsonl")
                   .read_text(encoding="utf-8-sig").splitlines()])
        for record in source:
            case = record["case_id"]
            partial = arm != "fresh"
            if partial:
                model, provider = record["model"], "ollama"
                content = json.dumps({"dialogue_acts": [], "reply": None, "goals": record["proposal"]})
                identity = "historical configured model; returned ID absent"
                original_error = record["error"]
                original_schema = record["schema_sha256"]
            else:
                response, = record["responses"]
                model, provider = response["actual_model"], response["provider"]
                content = response["content"]
                identity = "provider-reported model"
                original_error = record.get("diagnostics")
                original_schema = response["schema_sha256"]
            result = replay(content, CASES[case]["text"], provider, model, partial=partial)
            result.pop("parser_matrix")
            result.pop("schema")
            raw_assessment = assessment[arm, case]
            accepted = result["parser"] == "accepted"
            wire_valid = not result["schema_errors"]
            matching_schema = original_schema == result["schema_sha256"]
            if partial and not record["proposal"]:
                category = "G"
            elif accepted:
                category = "A" if wire_valid else "D"
            elif wire_valid and raw_assessment["complete"] == "+" and matching_schema:
                category = "C"
            else:
                category = "B"
            rows.append(dict(case_id=case, arm=arm, model=model, model_evidence=identity,
                             partial_envelope=partial, raw_semantics=raw_assessment,
                             original_schema_sha256=original_schema, same_schema=matching_schema,
                             original_parser_status=record["status"], original_error=original_error,
                             category=category, **result))
    return rows


def controls():
    dataset = "job_postings_synthetic_iran_ce"
    cases = []

    def add(name, goal, text="Count postings.", *, expected="accepted", valid=True, **kwargs):
        env = {"goals": [dict(dataset=dataset, operation="count", scope="operational",
                              goal_span=text) | goal], "reply": None, "dialogue_acts": []}
        env.update(kwargs.pop("envelope", {}))
        for key in kwargs.pop("omit", ()):
            env.pop(key)
        cases.append((name, env, text, expected, valid, kwargs))

    add("count_clean", {})
    add("count_projection", {"fields": ["posting_id"]}, expected="rejected")
    add("select_output_fields", {"operation": "select", "output_fields": ["posting_id"]},
        expected="rejected", valid=False)
    add("select_fields", {"operation": "select", "fields": ["posting_id"]})
    for op in ("group", "rank"):
        add(op + "_period_pair", {"operation": op, "keys": ["job_field"],
                                  "date_field": "published_at", "date_span": "2024"},
            "Group postings by job field in 2024.")
    add("group_half_period", {"operation": "group", "keys": ["job_field"], "date_span": "2024"},
        "Group postings by job field in 2024.")
    add("retrieve_max_overwritten", {"operation": "retrieve", "limit": 101, "limit_span": "101"},
        "Show 101 postings.")
    add("select_unquoted_limit", {"operation": "select", "fields": ["posting_id"], "limit": 10},
        valid=False)
    add("metric_missing_id", {"operation": "metric"})
    add("reference_missing_evidence", {"dataset": "university_courses", "scope": "reference",
                                       "classification": "real"}, CASES["reference"]["text"])
    add("reference_evidence", {"dataset": "university_courses", "scope": "reference",
                               "classification": "real", "source": "university_courses",
                               "scope_span": "reference", "classification_span": "real"},
        CASES["reference"]["text"])
    add("period_unknown_date_field", {"date_field": "made_up", "date_span": "2024"},
        "Count postings in 2024.")
    add("missing_envelope_keys", {}, omit=("goals", "reply"), valid=False)
    add("missing_required_goal_key", {}, envelope={"goals": [{"operation": "count"}]},
        expected="rejected", valid=False)
    add("null_required_dataset_best_effort", {"dataset": None}, valid=False)
    add("null_optional_best_effort", {"date_span": None}, valid=False)
    add("invalid_filter_operator", {"filters": [{"field": "skills", "operator": "drop",
                                                 "value": "Java", "evidence": "exclude Java"}]},
        "Count postings but exclude Java.", valid=False)
    add("positive_and_exclusion", {"filters": [
        {"field": "skills", "operator": "eq", "value": "Python", "evidence": "Python"},
        {"field": "skills", "operator": "neq", "value": "Java", "evidence": "exclude Java"}]},
        CASES["include_exclude"]["text"])
    base = dict(dataset=dataset, operation="count", scope="operational", goal_span="Count postings")
    group = dict(base, operation="group", keys=["job_field"], goal_span="group by job field")
    add("two_goals", {}, "Count postings and group by job field.", envelope={"goals": [base, group]})
    add("five_goals", {}, envelope={"goals": [base] * 5}, expected="rejected", valid=False)
    add("context_non_count_continuation", dict(operation="group", continuation="refine"),
        context=dict(dataset=dataset, operation="count", filter_fields=[]), expected="rejected")
    add("general_cleanup", {}, envelope={"dialogue_acts": ["general"]})
    strict_base = replay(json.dumps({"goals": [], "reply": None, "dialogue_acts": []}),
                         "Count postings.", "groq", "qwen/qwen3.8-27b", strict=True)
    schema = strict_base["schema"]
    if schema is None:
        raise RuntimeError("Strict replay did not provide a schema.")
    strict_fields = _goal_properties(schema)
    filled = dict.fromkeys(strict_fields)
    filled.update(base)
    add("strict_null_optional", {}, envelope={"goals": [filled]}, strict=True)
    add("strict_omitted_optional", {}, strict=True, valid=False)
    add("strict_null_required", {}, envelope={"goals": [filled | {"dataset": None}]},
        strict=True, valid=False, expected="rejected")
    results, matrix = [], None
    for name, env, text, expected, valid, options in cases:
        r = replay(json.dumps(env), text, "groq", "qwen/qwen3.8-27b", **options)
        if name == "count_clean":
            schema = r["schema"]
            if schema is None:
                raise RuntimeError("Count replay did not provide a schema.")
            matrix = dict(accepted=r["parser_matrix"], advertised=sorted(
                _goal_properties(schema)))
        assert r["parser"] == expected, (name, r)
        assert (not r["schema_errors"]) == valid, (name, r)
        r.pop("parser_matrix")
        r.pop("schema")
        results.append(dict(id=name, input=env, expected_parser=expected, expected_schema_valid=valid, **r))
    return results, matrix


if __name__ == "__main__":
    rows = run()
    checks, matrix = controls()
    assert len(rows) == 48
    (OUT / "package14-replay.json").write_text(json.dumps(
        dict(model_calls=0, captures=rows, controls=checks, matrix=matrix),
        indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
