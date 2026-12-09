"""Evidence-grounded reasoning loop for interpretive analytics requests.

This module intentionally keeps arithmetic and source facts in the verified
MCP payload. The model interprets that packet, while a second pass audits the
candidate before it is returned to the user.
"""
from __future__ import annotations

import json
import re
from typing import Any, Awaitable, Callable


ANALYSIS_INTENT = re.compile(
    r"\b(analy[sz]e|analysis|interpret|explain|why|compare|recommend|"
    r"implication|forecast|evaluate|assess)\b"
    r"|تحلیل|توضیح|چرا|مقایسه|تفسیر|ارزیابی|پیشنهاد|علت|آینده|روند",
    re.IGNORECASE,
)

ANALYST_SYSTEM = """You are the analytical reasoning stage of NexusOps. Answer in the same language as the user's question and use only the supplied verified evidence packet. Distinguish observed facts, calculations, and inferences. Use evidence IDs for every factual claim. Compare the requested alternatives and explain why the result follows from the values. Respect source classification, date range, units, missingness, and partial-source warnings. Do not claim that missing documentation proves missing teaching, and do not infer causation from descriptive data. State what cannot be concluded. Do not reveal private chain-of-thought; return a concise conclusion and auditable claims only. Return one JSON object with exactly these keys: answer (string), claims (array of {text: string, evidence_ids: array of strings}), limitations (array of strings), insufficient_evidence (boolean)."""

CRITIC_SYSTEM = """You are an independent evidence auditor for a NexusOps analytical answer. Do not rewrite it. Compare each claim and number to the supplied evidence; recalculate any arithmetic and check rankings in the stated sort direction. Check source classification, time scope, missing data, caveats, causal overclaims, and whether the answer actually addresses the question. A claim is supported only when its cited evidence IDs exist and substantiate it. If any material error or omission exists, passed must be false and issues must explain each correction. Return one JSON object: {\"passed\": boolean, \"issues\": array of strings}. Do not expose chain-of-thought."""


def should_use_analysis_agent(tool_name: str | None, question: str) -> bool:
    """Route interpretive requests to the analysis agent, not simple reports."""
    return tool_name == "analyze_university_market" and bool(ANALYSIS_INTENT.search(question or ""))


def _result_envelopes(evidence: Any) -> list[dict[str, Any]]:
    if isinstance(evidence, list):
        return [item for item in evidence if isinstance(item, dict)]
    if not isinstance(evidence, dict):
        return []
    values = []
    for key in ("current_turn_verified_results", "memory_verified_results"):
        block = evidence.get(key)
        if isinstance(block, list):
            values.extend(item for item in block if isinstance(item, dict))
    return values


def build_evidence_packet(evidence: Any) -> tuple[dict[str, Any], set[str]]:
    """Assign stable, row-level citation IDs without altering source values."""
    records: list[dict[str, Any]] = []
    valid_ids: set[str] = set()
    for source_number, envelope in enumerate(_result_envelopes(evidence), start=1):
        source_id = f"S{source_number}"
        data = envelope.get("data", envelope)
        if not isinstance(data, dict):
            data = {"value": data}
        payload = data.get("result", data)
        if not isinstance(payload, dict):
            payload = {"value": payload}
        rows: list[dict[str, Any]] = []
        for key in ("results", "rows"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                rows.extend(row for row in candidate if isinstance(row, dict))
        meta_id = f"{source_id}_META"
        valid_ids.add(meta_id)
        records.append({
            "evidence_id": meta_id,
            "kind": "source_metadata",
            "tool": envelope.get("tool_name"),
            "arguments": envelope.get("arguments"),
            "data_source": data.get("data_source", payload.get("data_source")),
            "classification": data.get("classification", payload.get("classification")),
            "status": data.get("status", payload.get("status")),
            "warnings": data.get("warnings", payload.get("warnings", [])),
            "interpretation": data.get("interpretation", payload.get("interpretation")),
            "metadata": data.get("metadata", payload.get("metadata", {})),
        })
        if rows:
            for row_number, row in enumerate(rows, start=1):
                evidence_id = f"{source_id}_R{row_number}"
                valid_ids.add(evidence_id)
                records.append({"evidence_id": evidence_id, "kind": "result_row", "data": row})
        else:
            valid_ids.add(source_id)
            records.append({"evidence_id": source_id, "kind": "source_result", "data": payload})
    return {"records": records}, valid_ids


def validate_candidate(candidate: Any, valid_ids: set[str]) -> list[str]:
    issues: list[str] = []
    if not isinstance(candidate, dict):
        return ["Analyst output is not a JSON object."]
    if not isinstance(candidate.get("answer"), str) or not candidate["answer"].strip():
        issues.append("answer must be a non-empty string")
    if not isinstance(candidate.get("claims"), list) or not candidate["claims"]:
        issues.append("claims must be a non-empty array")
    if not isinstance(candidate.get("limitations"), list) or not all(isinstance(x, str) for x in candidate.get("limitations", [])):
        issues.append("limitations must be an array of strings")
    if not isinstance(candidate.get("insufficient_evidence"), bool):
        issues.append("insufficient_evidence must be a boolean")
    for index, claim in enumerate(candidate.get("claims", []) if isinstance(candidate.get("claims"), list) else []):
        if not isinstance(claim, dict) or not isinstance(claim.get("text"), str) or not claim["text"].strip():
            issues.append(f"claim {index + 1} must contain non-empty text")
            continue
        references = claim.get("evidence_ids")
        if not isinstance(references, list) or not references:
            issues.append(f"claim {index + 1} has no evidence citations")
            continue
        unknown = [ref for ref in references if not isinstance(ref, str) or ref not in valid_ids]
        if unknown:
            issues.append(f"claim {index + 1} cites unknown evidence ID(s): {unknown}")
    return issues


def parse_json_object(text: Any) -> dict[str, Any] | None:
    if not isinstance(text, str):
        return None
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


def render_verified_analysis(candidate: dict[str, Any]) -> str:
    """Render the audited result with claims and caveats kept visible."""
    chunks = [candidate["answer"].strip()]
    claims = candidate.get("claims", [])
    if claims:
        chunks.extend(["", "**شواهد اصلی**"])
        for claim in claims:
            citations = ", ".join(claim["evidence_ids"])
            chunks.append(f"- {claim['text']} [{citations}]")
    limitations = candidate.get("limitations", [])
    if limitations:
        chunks.extend(["", "**محدودیت‌ها**"])
        chunks.extend(f"- {limitation}" for limitation in limitations)
    return "\n".join(chunks)


async def run_analysis_loop(
    question: str,
    evidence: Any,
    generate: Callable[[list[dict[str, str]]], Awaitable[str]],
    *,
    review: Callable[[list[dict[str, str]]], Awaitable[str]] | None = None,
    max_repairs: int = 1,
) -> dict[str, Any]:
    """Generate, audit, and optionally repair one analytical answer."""
    if max_repairs not in (0, 1):
        raise ValueError("max_repairs must be 0 or 1")
    packet, valid_ids = build_evidence_packet(evidence)
    review = review or generate
    if not valid_ids:
        return {"status": "rejected", "issues": ["No verified evidence was supplied."], "answer": None}
    user_payload = {"question": question, "evidence_packet": packet}
    candidate: dict[str, Any] | None = None
    last_issues: list[str] = []

    for attempt in range(max_repairs + 1):
        instruction = user_payload
        if attempt and last_issues:
            instruction = {
                **user_payload,
                "repair_feedback": last_issues,
                "previous_candidate": candidate,
                "task": "Correct the previous candidate. Keep every supported conclusion, fix every listed issue, and return the required JSON schema only.",
            }
        raw = await generate([
            {"role": "system", "content": ANALYST_SYSTEM},
            {"role": "user", "content": json.dumps(instruction, ensure_ascii=False)},
        ])
        candidate = parse_json_object(raw)
        last_issues = validate_candidate(candidate, valid_ids)

        critic_payload = {
            "question": question,
            "evidence_packet": packet,
            "candidate": candidate,
            "deterministic_validation_issues": last_issues,
        }
        critic_raw = await review([
            {"role": "system", "content": CRITIC_SYSTEM},
            {"role": "user", "content": json.dumps(critic_payload, ensure_ascii=False)},
        ])
        verdict = parse_json_object(critic_raw)
        if not isinstance(verdict, dict) or not isinstance(verdict.get("passed"), bool) or not isinstance(verdict.get("issues"), list):
            last_issues = [*last_issues, "Verifier returned an invalid response."]
        else:
            last_issues = [*last_issues, *(str(issue) for issue in verdict["issues"] if isinstance(issue, str))]
            if not verdict["passed"] and not last_issues:
                last_issues.append("Verifier rejected the analysis without specifying a correction.")
            if verdict["passed"] and not last_issues:
                return {
                    "status": "verified",
                    "answer": render_verified_analysis(candidate),
                    "candidate": candidate,
                    "attempts": attempt + 1,
                    "evidence_ids": sorted(valid_ids),
                }

    return {
        "status": "rejected",
        "answer": None,
        "candidate": candidate,
        "attempts": max_repairs + 1,
        "issues": last_issues or ["The analytical response did not pass verification."],
    }
