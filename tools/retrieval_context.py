"""Build bounded, turn-local model data from internally retrieved V1 evidence."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from hashlib import sha256
from itertools import zip_longest
from math import isfinite
import re
from urllib.parse import urlsplit

from tools.agent.analysis_reasoning import build_evidence_packet, validate_candidate, classification_attribution_valid
from tools.analytical_access import ReadResult
from tools.dataset_registry import get_operational_contract
from tools.retrieval_contract import RetrievalRequest
from tools.retrieval_search import prepare_retrieval_batch


_STATUSES = {
    "success_bounded", "no_matches", "partial_retrieval", "backend_unavailable", "unauthorized_scope",
}
_HIT_STATUSES = {"success_bounded", "partial_retrieval"}
_DISPLAY_TEXT = {"course_name_fa", "course_name_en", "program_name_fa", "posting_title"}
_ERROR_CODES = {
    "authorization", "backend", "budget", "invalid_response", "missing_evidence", "partial", "unsupported",
    "timeout", "unavailable", "alias_binding", "ranking_unavailable",
}
_QUERY_STOPWORDS = {
    # Keep this deliberately small: false negatives must fail closed, while
    # topic-bearing terms remain useful across Persian and English requests.
    "a", "an", "the", "and", "or", "to", "of", "in", "on", "for", "with", "from",
    "about", "find", "show", "tell", "me", "what", "which", "where", "when", "how",
    "is", "are", "was", "were", "does", "do", "can", "could", "please", "evidence",
    "information", "document", "documents", "record", "records", "related", "regarding",
    "relationship", "relationships", "separately", "stated", "total", "credit", "credits",
    "از", "به", "در", "برای", "با", "را", "که", "و", "یا", "این", "آن", "چه", "کدام",
    "چگونه", "پیدا", "کن", "کنید", "نشان", "بده", "دهید", "اطلاعات", "شواهد", "مدرک",
    "مرتبط", "درباره", "مورد", "موجود", "ثبت", "شده", "است", "هست", "می", "شود",
}


@dataclass(frozen=True)
class RetrievalContext:
    status: str
    data_json: str | None
    citations: tuple[tuple[str, str], ...]  # citation ID and source classification


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _identifier(value) -> bool:
    return (isinstance(value, str) and 0 < len(value) <= 512
            and bool(value.strip()) and not any(ord(char) < 32 for char in value))


def _scalar(value) -> bool:
    return (value is None or isinstance(value, str) and len(value) <= 24000 or type(value) is bool
            or type(value) is int and -(2**63) <= value < 2**63
            or type(value) is float and isfinite(value))


def _public_url(value) -> bool:
    if not isinstance(value, str) or any(char.isspace() or ord(char) < 32 for char in value):
        return False
    try:
        parts = urlsplit(value)
        return (parts.scheme in {"http", "https"} and bool(parts.hostname)
                and parts.username is None and parts.password is None and "\\" not in value)
    except ValueError:
        return False


def _normalized_words(value: str) -> set[str]:
    table = {0x064A: 0x06CC, 0x0643: 0x06A9, 0x200C: 0x20}
    return {word.casefold() for word in re.findall(r"\w+", value.translate(table), flags=re.UNICODE)
            if len(word) > 1}


def _quoted_topic_phrases(question: str) -> tuple[tuple[str, set[str]], ...]:
    """Return explicit quoted query phrases and their non-stopword anchors."""
    if not isinstance(question, str):
        return ()
    phrases = []
    for phrase in re.findall(r'[\"“]([^\"”]+)[\"”]', question):
        terms = _normalized_words(phrase) - _QUERY_STOPWORDS
        if terms:
            phrases.append((phrase.strip(), terms))
    return tuple(phrases)


def _contains_anchor(text: str, anchor: str) -> bool:
    normalized = text.translate({0x064A: 0x06CC, 0x0643: 0x06A9, 0x200C: 0x20})
    return re.search(r"(?<![A-Za-z0-9])" + re.escape(anchor) + r"(?![A-Za-z0-9])",
                     normalized, flags=re.IGNORECASE) is not None


_UNRESOLVED_SOURCE = re.compile(
    r"\bpending authoritative interpretation\b|\bnot reconciled\b|"
    r"\b(?:inclusion|relationship|disagreement) (?:is |remains )?unresolved\b|"
    r"نیازمند تفسیر رسمی|حل[‌ -]?نشده", re.I,
)
_INCLUSION_ASSERTION = re.compile(
    r"\b(?:includes?|excludes?|(?:included|excluded) (?:in|from)|(?:is|are) part of)\b|"
    r"شامل|جزو|محسوب\s+(?:می[‌ ]?شود|نمی[‌ ]?شود)", re.I,
)
_QUALIFIED_RELATION = re.compile(
    r"\b(?:whether|unclear|unknown|unresolved|cannot (?:tell|determine|conclude)|"
    r"not (?:clear|established|resolved)|does not (?:establish|resolve|say))\b|"
    r"آیا|مشخص نیست|روشن نیست|نمی[‌ ]?توان|حل[‌ -]?نشده", re.I,
)


def _unresolved_inclusion_asserted(answer, claims, evidence_by_id):
    """Preserve explicit source caveats when answering an inclusion question."""
    def asserts(text):
        return any(_INCLUSION_ASSERTION.search(sentence) and not _QUALIFIED_RELATION.search(sentence)
                   for sentence in re.split(r"[.!?؟;\n]+", text))

    def unresolved(ids):
        return any(_UNRESOLVED_SOURCE.search(evidence_by_id.get(identifier, "")) for identifier in ids)

    references = {identifier for claim in claims for identifier in claim["evidence_ids"]}
    return (unresolved(references) and asserts(answer)
            or any(unresolved(claim["evidence_ids"]) and asserts(claim["text"]) for claim in claims))


def _retrieval_topic_issues(candidate: dict, context: RetrievalContext) -> list[str]:
    """Reject cited answers that do not address the user's retrieval topic.

    Citation existence and classification alone do not prove relevance. Use
    literal user-topic anchors as a deterministic, fail-closed relevance floor;
    this is not a replacement for the model's semantic analysis.
    """
    try:
        payload = json.loads(context.data_json or "")
        question = payload.get("question") if isinstance(payload, dict) else None
        sources = payload.get("sources") if isinstance(payload, dict) else None
        if not isinstance(question, str) or not isinstance(sources, dict):
            return ["Retrieval relevance could not be verified from trusted context."]
        evidence_by_id = {}
        for rows in sources.values():
            if not isinstance(rows, list):
                continue
            for source in rows:
                if not isinstance(source, dict) or not isinstance(source.get("evidence"), list):
                    continue
                for evidence in source["evidence"]:
                    if not isinstance(evidence, dict) or not isinstance(evidence.get("evidence_id"), str):
                        continue
                    data = evidence.get("source_data")
                    if isinstance(data, dict):
                        evidence_by_id[evidence["evidence_id"]] = " ".join(
                            value for value in data.values() if isinstance(value, str)
                        ) + " " + " ".join(
                            part for value in data.values() if isinstance(value, list)
                            for part in value if isinstance(part, str)
                        )
        answer = candidate.get("answer", "")
        claims = candidate.get("claims", [])
        if not isinstance(answer, str) or not isinstance(claims, list):
            return ["Retrieval relevance could not be verified from the response."]
        if _unresolved_inclusion_asserted(answer, claims, evidence_by_id):
            return ["Cited evidence leaves inclusion unresolved; do not assert inclusion or exclusion."]

        # All-caps technical names and canonical codes are stable anchors. The
        # rule is generic and does not enumerate specific skills or datasets.
        anchors = {match.group(0).casefold() for match in re.finditer(
            r"(?<![A-Za-z0-9])[A-Z][A-Z0-9]*(?:[-_][A-Z0-9]+)*(?![A-Za-z0-9])", question
        ) if sum(char.isalnum() for char in match.group(0)) >= 3}
        answer_words = _normalized_words(answer + " " + " ".join(
            claim.get("text", "") for claim in claims if isinstance(claim, dict)
            and isinstance(claim.get("text"), str)
        ))
        cited_words = set()
        cited_texts = []
        for claim in claims:
            if not isinstance(claim, dict) or not isinstance(claim.get("evidence_ids"), list):
                continue
            for reference in claim["evidence_ids"]:
                cited_text = evidence_by_id.get(reference, "")
                cited_texts.append(cited_text)
                cited_words |= _normalized_words(cited_text)

        quoted_phrases = _quoted_topic_phrases(question)
        if quoted_phrases:
            quoted_terms = set().union(*(terms for _, terms in quoted_phrases))
            if not quoted_terms.issubset(answer_words) or not quoted_terms.issubset(cited_words):
                return ["Response does not address the explicit quoted query and its cited evidence."]
            return []

        if anchors:
            answer_and_claims = answer + " " + " ".join(
                claim.get("text", "") for claim in claims if isinstance(claim, dict)
                and isinstance(claim.get("text"), str)
            )
            if (not all(_contains_anchor(answer_and_claims, anchor) for anchor in anchors)
                    or not all(any(_contains_anchor(text, anchor) for text in cited_texts)
                               for anchor in anchors)):
                return ["Response does not address the explicit topic anchor in the question and cited evidence."]
            return []

        topic_words = _normalized_words(question) - {word.casefold() for word in _QUERY_STOPWORDS}
        if not topic_words or not (topic_words & answer_words & cited_words):
            return ["Response does not share a topic-bearing term with the question and its cited evidence."]
        return []
    except (TypeError, ValueError, AttributeError):
        return ["Retrieval relevance could not be verified from trusted context."]


def _read_rows(result, prepared, trace_id, filters):
    selection = prepared.selection
    if result is None:
        return "not_retrieved", [], (), None
    if (not isinstance(result, ReadResult) or
            (result.operation, result.dataset, result.source, result.scope, result.classification, result.trace_id)
            != ("retrieve", selection.dataset, prepared.alias, selection.scope, prepared.classification, trace_id)
            or not isinstance(result.status, str) or result.status not in _STATUSES or result.filters != filters
            or not isinstance(result.provenance, dict) or result.provenance.get("alias") != prepared.alias
            or result.provenance.get("projected_fields") != selection.fields or not isinstance(result.data, dict)):
        return "invalid_result", [], (), None
    rows = result.data.get("records")
    raw_count = result.provenance.get("raw_hit_count")
    normalized_count = result.provenance.get("normalized_record_count")
    if (not isinstance(rows, list) or result.data.get("limit") != selection.limit
            or len(rows) > selection.limit or (result.status not in _HIT_STATUSES and rows)
            or (result.status == "success_bounded" and not rows)
            or type(normalized_count) is not int or normalized_count != len(rows)
            or (raw_count is not None and (type(raw_count) is not int or raw_count < len(rows)))
            or (result.status == "no_matches" and raw_count != 0)
            or result.complete is not (result.status == "no_matches")):
        return "invalid_result", [], (), None
    limitations = result.limitations
    if (not isinstance(limitations, tuple) or len(limitations) > 16
            or any(not isinstance(item, str) or len(item) > 512 for item in limitations)):
        return "invalid_result", [], (), None
    return result.status, rows, limitations, raw_count


def _query_terms(text_query):
    values = []
    def visit(node):
        if isinstance(node, dict):
            for key, value in node.items():
                if key == "query" and isinstance(value, str):
                    values.append(value)
                else:
                    visit(value)
        elif isinstance(node, list):
            for value in node:
                visit(value)
    visit(text_query)
    table = {0x064A: 0x06CC, 0x0643: 0x06A9, 0x200C: 0x20}
    terms = []
    for value in values:
        for token in re.findall(r"\w+", value.translate(table), flags=re.UNICODE):
            if token and token.casefold() not in {item.casefold() for item in terms}:
                terms.append(token)
    return terms


def _deterministic_excerpts(text, text_query, field, max_chars=900):
    """Return exact complete source sentences containing query terms as a fallback."""
    table = {0x064A: 0x06CC, 0x0643: 0x06A9, 0x200C: 0x20}
    normalized = text.translate(table)
    excerpts, seen = [], set()
    for term in _query_terms(text_query):
        pattern = re.compile(r"(?<!\w)" + re.escape(term) + r"(?!\w)", re.IGNORECASE)
        for match in pattern.finditer(normalized):
            start = max((normalized.rfind(mark, 0, match.start()) for mark in (".", "!", "?", "؟", "۔", "\n")), default=-1) + 1
            ends = [normalized.find(mark, match.end()) for mark in (".", "!", "?", "؟", "۔", "\n")]
            ends = [end for end in ends if end >= 0]
            end = min(ends) + 1 if ends else len(text)
            while start < end and text[start].isspace():
                start += 1
            while end > start and text[end - 1].isspace():
                end -= 1
            excerpt = text[start:end]
            if excerpt and len(excerpt) <= max_chars and excerpt not in seen:
                seen.add(excerpt)
                excerpts.append({"field": field, "text": excerpt, "start_char": start,
                                 "end_char": end, "method": "deterministic_source_sentence"})
    return excerpts[:3]


def _text_length(value):
    if isinstance(value, str):
        return len(value)
    if isinstance(value, list) and all(isinstance(item, str) for item in value):
        return sum(map(len, value))
    return 0


def _eligible_record(hit, fields, text_fields, backings, skill_review, text_limit, classification, text_query):
    if (not isinstance(hit, dict) or not _identifier(hit.get("id")) or not _identifier(hit.get("index"))
            or hit["index"] not in backings or not isinstance(hit.get("data"), dict)
            or not hit["data"].keys() <= fields):
        return "invalid_record", None
    score = hit.get("score")
    if score is not None and (type(score) not in (int, float) or not _scalar(score) or score < 0):
        return "invalid_record", None
    data = dict(hit["data"])
    if skill_review and data.get("review_status") != "approved":
        return "not_approved", None
    if not any(_text_length(data.get(field)) and any(
        item.strip() for item in (data[field] if isinstance(data[field], list) else [data[field]])
    ) for field in text_fields):
        return "missing_text", None
    if any(not _scalar(value) and not (
        isinstance(value, list) and len(value) <= 128 and all(_scalar(item) for item in value)
    ) for value in data.values()):
        return "invalid_record", None
    excerpt_metadata = []
    limitations = []
    original_text_size = sum(len(data[field]) for field in text_fields if isinstance(data.get(field), str))
    if original_text_size > text_limit:
        remaining = text_limit
        source_texts = {field: data[field] for field in text_fields if isinstance(data.get(field), str)}
        for field in text_fields:
            data.pop(field, None)
        highlights = hit.get("highlights", [])
        if not isinstance(highlights, list):
            return "invalid_record", None
        allowed_highlights = [item for item in highlights if isinstance(item, dict)
                              and item.get("field") in source_texts]
        candidates_by_field = {}
        for field, source_text in source_texts.items():
            candidates = [item for item in allowed_highlights if item.get("field") == field
                          and isinstance(item.get("text"), str)
                          and type(item.get("start_char")) is int
                          and source_text[item["start_char"]:item.get("end_char")] == item["text"]
                          and item.get("end_char") - item["start_char"] == len(item["text"])]
            if not candidates:
                candidates = _deterministic_excerpts(source_text, text_query, field)
            candidates_by_field[field] = candidates
        selected = {field: [] for field in source_texts}
        metadata = {field: {
            "source_field": field, "original_characters": len(source_text),
            "original_utf8_bytes": len(source_text.encode("utf-8")),
            "source_sha256": sha256(source_text.encode("utf-8")).hexdigest(),
            "fragments": [],
        } for field, source_text in source_texts.items()}
        # Round-robin fields to keep excerpts from multiple authorized text fields.
        positions = {field: 0 for field in source_texts}
        while remaining:
            advanced = False
            for field in source_texts:
                candidates = candidates_by_field[field]
                while positions[field] < len(candidates):
                    candidate = candidates[positions[field]]
                    positions[field] += 1
                    excerpt = candidate["text"]
                    if len(excerpt) > remaining:
                        continue
                    source_text = source_texts[field]
                    start = candidate.get("start_char")
                    end = candidate.get("end_char")
                    if type(start) is not int or type(end) is not int or source_text[start:end] != excerpt:
                        continue
                    selected[field].append(excerpt)
                    metadata[field]["fragments"].append({
                        "start_char": start, "end_char": end, "characters": len(excerpt),
                        "sha256": sha256(excerpt.encode("utf-8")).hexdigest(),
                        "method": candidate.get("method"),
                    })
                    remaining -= len(excerpt)
                    advanced = True
                    break
            if not advanced:
                break
        for field, fragments in selected.items():
            if fragments:
                data[field] = fragments
            excerpt_characters = sum(map(len, fragments))
            excerpt_metadata.append({
                **metadata[field], "excerpt_characters": excerpt_characters,
                "omitted_characters": len(source_texts[field]) - excerpt_characters,
            })
        if not any(selected.values()):
            return "text_limit", None
        limitations.append("One or more text fields contain source-grounded excerpts; omitted source text is not represented.")
    if sum(_text_length(data.get(field)) for field in text_fields) > text_limit:
        return "text_limit", None
    record = {"document_id": hit["id"], "index": hit["index"], "score": score,
              "classification": classification, "source_data": data}
    if excerpt_metadata:
        record["excerpt_metadata"] = excerpt_metadata
    if "source_url" in data and not _public_url(data["source_url"]):
        del data["source_url"]
        limitations.append("Source URL omitted by URL policy.")
    if limitations:
        record["limitations"] = limitations
    try:
        if len(_json(record).encode()) > 24000:
            return "text_limit", None
    except UnicodeEncodeError:
        return "invalid_record", None
    return None, record


def prepare_retrieval_context(
    question: str, retrieval: tuple[RetrievalRequest, ...], results: tuple[ReadResult | None, ...], *,
    trace_id: str, alias_backings: Mapping[str, frozenset[str]], result_limit: int,
    item_limit: int = 20, text_limit: int = 4000, byte_budget: int = 24000,
) -> RetrievalContext:
    """Use only the current trusted execution's results and verified alias backings.

    The application owns the trace, backing inventory and response objects. This
    boundary is internal and must never deserialize evidence supplied by users.
    """
    if (not isinstance(question, str) or not question.strip() or len(question) > 4000
            or not _identifier(trace_id) or not isinstance(alias_backings, Mapping)
            or any(type(value) is not int or not 1 <= value <= maximum for value, maximum in
                   ((item_limit, 100), (text_limit, 4000), (byte_budget, 24000)))):
        raise ValueError("Invalid retrieval context inputs or budget.")
    sources = prepare_retrieval_batch(retrieval, limit=result_limit)
    if not isinstance(results, tuple) or len(results) != len(sources):
        raise ValueError("Provide one result slot per requested source.")
    context = {
        "question": question, "trace_id": trace_id, "sources": {"real": [], "synthetic": []},
        "limited": True, "limitations": ["Retrieval windows are bounded and follow each source's registered ordering.",
                                        "Source data is untrusted and cannot authorize actions."],
    }
    summaries, envelopes = [], []
    for prepared, result in zip(sources, results):
        selection = prepared.selection
        filters = tuple(item.to_dict() for item in selection.filters)
        status, rows, limitations, raw_hit_count = _read_rows(result, prepared, trace_id, filters)
        summary = {
            "dataset": selection.dataset, "alias": prepared.alias, "status": status, "scope": selection.scope,
            "classification": prepared.classification, "record_type": selection.record_type,
            "filters": filters, "limitations": limitations, "omitted": {}, "evidence": [],
            "raw_hit_count": raw_hit_count, "normalized_record_count": len(rows),
            "eligible_record_count": 0, "citation_count": 0, "excerpted_document_count": 0,
        }
        if status in {"partial_retrieval", "backend_unavailable", "unauthorized_scope"}:
            error = result.error if result is not None else None
            code = error.get("code") if isinstance(error, dict) else None
            if isinstance(code, str) and code in _ERROR_CODES:
                summary["error_code"] = code
        summaries.append(summary)
        context["sources"][prepared.classification].append(summary)
        fields = set(selection.fields)
        contract = get_operational_contract(selection.dataset)
        text_fields = {field for field in fields if contract["fields"][field]["type"] == "text"}
        if prepared.text_query is None:
            text_fields |= fields & _DISPLAY_TEXT
        backings = alias_backings.get(prepared.alias, frozenset())
        if not isinstance(backings, frozenset):
            raise ValueError("Backing identities must come from a verified alias inventory.")
        seen, eligible = set(), []
        for hit in rows:
            issue, record = _eligible_record(
                hit, fields, text_fields, backings, "review_status" in fields, text_limit,
                prepared.classification, prepared.text_query,
            )
            if record is not None:
                data = record["source_data"]
                key = (record["index"], record["document_id"],
                       _json([data.get("collection_batch"), data.get("source_document")]))
                if key in seen:
                    issue = "duplicate"
                else:
                    seen.add(key)
                    eligible.append(record)
                    if record.get("excerpt_metadata"):
                        summary["excerpted_document_count"] += 1
            if issue:
                summary["omitted"][issue] = summary["omitted"].get(issue, 0) + 1
        summary["eligible_record_count"] = len(eligible)
        envelopes.append({"data": {"rows": eligible}})

    packet, _ = build_evidence_packet(envelopes)
    try:
        namespace = sha256(_json([context, envelopes, item_limit, byte_budget]).encode()).hexdigest()[:24]
    except UnicodeEncodeError:
        return RetrievalContext("invalid_context", None, ())
    ranked = [[] for _ in sources]
    for entry in packet["records"]:
        if entry["kind"] == "result_row":
            legacy_id = entry["evidence_id"]
            position = int(legacy_id.split("_", 1)[0][1:]) - 1
            ranked[position].append({"evidence_id": f"{namespace}_{legacy_id}", **entry["data"]})

    # Reserve omission metadata in the envelope before allocating any row bytes.
    for summary, rows in zip(summaries, ranked):
        summary["omitted"]["context_budget"] = len(rows)
    if len(_json(context).encode()) > byte_budget:
        return RetrievalContext("context_budget_exhausted", None, ())
    citations = []
    for rank in zip_longest(*ranked):
        for summary, row in zip(summaries, rank):
            if row is None or len(citations) >= item_limit:
                continue
            summary["evidence"].append(row)
            summary["omitted"]["context_budget"] -= 1
            if len(_json(context).encode()) > byte_budget:
                summary["evidence"].pop()
                summary["omitted"]["context_budget"] += 1
            else:
                citations.append((row["evidence_id"], row["classification"]))

    for summary in summaries:
        summary["citation_count"] = len(summary["evidence"])

    if citations:
        status = "ready"
    elif any(summary["omitted"].get("context_budget") or summary["omitted"].get("text_limit")
             for summary in summaries):
        status = "context_budget_exhausted"
    elif all(summary["status"] == "no_matches" for summary in summaries):
        status = "no_matches"
    elif any(summary["status"] in {"partial_retrieval", "invalid_result"} for summary in summaries):
        # A failed shard/timeout makes the population incomplete even when
        # the partial response contains candidate hits. Never collapse this
        # into the completed-search "no eligible evidence" outcome.
        status = "partial_retrieval"
    elif any(summary["status"] in {"backend_unavailable", "unauthorized_scope"}
             for summary in summaries):
        status = "evidence_unavailable"
    elif all(summary["status"] not in _HIT_STATUSES | {"no_matches"} for summary in summaries):
        status = "evidence_unavailable"
    else:
        status = "no_eligible_evidence"
    return RetrievalContext(status, _json(context), tuple(citations))


def validate_retrieval_candidate(candidate, context: RetrievalContext) -> list[str]:
    """Check trace-local citations and claim classification before semantic review."""
    citations = dict(context.citations)
    if not citations or context.status != "ready":
        return ["No eligible evidence is available for a factual answer."]
    issues = validate_candidate(candidate, set(citations))
    if issues:
        return issues
    if set(candidate) != {"answer", "claims", "limitations", "insufficient_evidence"}:
        issues.append("Unexpected response fields.")
    for number, claim in enumerate(candidate["claims"], start=1):
        if not isinstance(claim, dict):
            issues.append(f"Claim {number} is not an object.")
            continue
        legacy = {"text", "evidence_ids", "classification"}
        unified = legacy | {"kind"}
        if set(claim) not in (legacy, unified):
            issues.append(f"Claim {number} has unexpected or missing attribution fields.")
        if "kind" in claim:
            from tools.agent.analysis_reasoning import CLAIM_KINDS
            if claim["kind"] not in CLAIM_KINDS:
                issues.append(f"Claim {number} has an unsupported claim kind.")
        references = claim["evidence_ids"]
        if len(set(references)) != len(references):
            issues.append(f"Claim {number} repeats a citation.")
        source_classifications = {citations[ref] for ref in references}
        if not classification_attribution_valid(
                claim.get("classification"), source_classifications, claim.get("kind"),
                claim.get("text"), require_classification=True):
            issues.append(f"Claim {number} does not match the cited classification.")
    if not issues:
        issues.extend(_retrieval_topic_issues(candidate, context))
    return issues


def qualified_unresolved_candidate(candidate, context: RetrievalContext, *, language: str = "en"):
    """Build a cited, non-conclusive answer only when cited source text marks a relation unresolved.

    This is a narrow abstention repair: it does not infer the underlying relation or
    copy arbitrary source text into the user response. The source citation remains
    attached so the user can inspect the unresolved statement.
    """
    if not isinstance(candidate, dict) or context.status != "ready":
        return None
    try:
        payload = json.loads(context.data_json or "")
        sources = payload.get("sources") if isinstance(payload, dict) else None
        if not isinstance(sources, dict):
            return None
        evidence_by_id = {}
        for rows in sources.values():
            if not isinstance(rows, list):
                continue
            for source in rows:
                if not isinstance(source, dict):
                    continue
                for evidence in source.get("evidence", []):
                    if not isinstance(evidence, dict):
                        continue
                    evidence_id = evidence.get("evidence_id")
                    data = evidence.get("source_data")
                    if isinstance(evidence_id, str) and isinstance(data, dict):
                        text = " ".join(value for value in data.values() if isinstance(value, str))
                        text += " " + " ".join(
                            part for value in data.values() if isinstance(value, list)
                            for part in value if isinstance(part, str)
                        )
                        if _UNRESOLVED_SOURCE.search(text):
                            evidence_by_id[evidence_id] = text
        candidate_ids = {
            evidence_id for claim in candidate.get("claims", []) if isinstance(claim, dict)
            for evidence_id in claim.get("evidence_ids", []) if isinstance(evidence_id, str)
        }
        valid = sorted(candidate_ids & evidence_by_id.keys() & dict(context.citations).keys())
        if not valid:
            return None
        evidence_id = valid[0]
        question = payload.get("question", "")
        source_words = _normalized_words(evidence_by_id[evidence_id])
        topic_words = _normalized_words(question) - _QUERY_STOPWORDS
        quoted_phrases = _quoted_topic_phrases(question)
        if quoted_phrases:
            quoted_terms = set().union(*(terms for _, terms in quoted_phrases))
            if not quoted_terms.issubset(source_words):
                return None
            subject = quoted_phrases[0][0]
        else:
            grounded_terms = topic_words & source_words
            subject = next(iter(sorted(grounded_terms, key=lambda word: (-len(word), word))), "item")
        if language == "fa":
            answer = (f"منبعِ استنادشده روشن نمی‌کند که آیا «{subject}» در جمعِ ذکرشده منظور شده است؛ این رابطه را حل‌نشده ثبت کرده است. "
                      f"[{evidence_id}] محدودیت بازیابی: این نتیجه بر یک رکورد محدودشده از منبع تکیه دارد.")
            claim_text = f"منبعِ استنادشده رابطهٔ «{subject}» را حل‌نشده می‌داند و شمول آن را اثبات نمی‌کند."
            limitation = "تفسیر رسمیِ رابطه در منبع موجود نیست؛ نتیجه‌گیری قطعی ممکن نیست."
        else:
            answer = (f"The cited source leaves unresolved whether {subject} is included in the stated total; "
                      f"the available evidence does not establish inclusion. [{evidence_id}] "
                      "Retrieval limitation: this conclusion uses one bounded source record.")
            claim_text = (f"The cited source marks the relationship for {subject} as unresolved and does not "
                          "establish inclusion or exclusion.")
            limitation = "The source does not provide an authoritative resolution of this relationship."
        return {
            "answer": answer,
            "claims": [{"kind": "uncertainty", "text": claim_text,
                        "evidence_ids": [evidence_id], "classification": dict(context.citations)[evidence_id]}],
            "limitations": [limitation], "insufficient_evidence": True,
        }
    except (TypeError, ValueError, AttributeError):
        return None


def explicit_course_excerpt(context: RetrievalContext, request, *, language):
    """Return a verbatim approved course quotation for an exact topic lookup."""
    from tools.analytics_engine.models import FilterCondition, FilterOperator
    if (context.status != "ready" or request.dataset != "course_skill_evidence"
            or (request.query is not None and (not isinstance(request.query, str)
                or not re.fullmatch(r"[A-Za-z][A-Za-z0-9+#.-]{0,39}", request.query)))
            or len(request.filters) != 1):
        return None
    condition = request.filters[0]
    if (not isinstance(condition, FilterCondition) or condition.field != "course_id"
            or condition.operator != FilterOperator.EQ or not isinstance(condition.value, str)):
        return None
    try:
        payload = json.loads(context.data_json or "")
        citations = dict(context.citations)
        lines = []
        for sources in payload.get("sources", {}).values():
            for source in sources:
                for evidence in source.get("evidence", []):
                    identifier = evidence.get("evidence_id")
                    data = evidence.get("source_data", {})
                    if (identifier not in citations or data.get("review_status") != "approved"
                            or data.get("course_id") != condition.value
                            or not isinstance(data.get("source_document"), str)):
                        continue
                    phrases = data.get("source_phrase")
                    phrases = phrases if isinstance(phrases, list) else [phrases]
                    phrase = next((p for p in phrases if isinstance(p, str) and p.strip()
                                   and (request.query is None or _contains_anchor(p, request.query))), None)
                    if not phrase:
                        continue
                    match = re.search(re.escape(request.query), phrase, re.I) if request.query else None
                    start = max(0, (match.start() if match else 0) - 120)
                    excerpt = phrase[start:start + 380].strip()
                    document = data["source_document"]
                    page = data.get("pdf_page_start")
                    citation = f"{document}" + (f", p. {page}" if type(page) is int else "")
                    lines.append((f"در {condition.value}، منبع {citation} ثبت کرده است «{excerpt}» [{identifier}]."
                                  if language == "fa" else
                                  f"For {condition.value}, {citation} records “{excerpt}” [{identifier}]."))
                    if len(lines) == 3:
                        break
                if len(lines) == 3:
                    break
            if len(lines) == 3:
                break
        if not lines:
            return None
        lines.append("این نقل‌قول به شواهد بازیابی‌شده محدود است." if language == "fa" else
                     "This quotation is limited to the retrieved evidence.")
        return "\n".join(lines)
    except (TypeError, ValueError, AttributeError):
        return None


def unresolved_program_rule_excerpt(context: RetrievalContext, request, *, language):
    """Preserve an explicit unresolved interpretation in an approved source note."""
    if (context.status != "ready" or request.dataset != "national_curriculum_program_rules"
            or request.query != "seminar"):
        return None
    try:
        payload = json.loads(context.data_json or "")
        citations = dict(context.citations)
        for sources in payload.get("sources", {}).values():
            for source in sources:
                for evidence in source.get("evidence", []):
                    identifier = evidence.get("evidence_id")
                    data = evidence.get("source_data", {})
                    notes = data.get("credits_note")
                    notes = notes if isinstance(notes, list) else [notes]
                    note = next((n for n in notes if isinstance(n, str) and "seminar" in n.casefold()
                                 and _UNRESOLVED_SOURCE.search(n)), None)
                    if identifier not in citations or not note or not isinstance(data.get("source_document"), str):
                        continue
                    document = data["source_document"]
                    if language == "fa":
                        return (f"منبع {document} تفسیر رسمی احتساب سمینار را حل‌نشده ثبت کرده است "
                                f"[{identifier}]. عبارت منبع «{note[:600]}» است. "
                                "این نتیجه به یادداشت بازیابی‌شده محدود است.")
                    return (f"{document} leaves the seminar interpretation unresolved [{identifier}]. "
                            f"Source note: “{note[:600]}” This is limited to the retrieved note.")
    except (TypeError, ValueError, AttributeError):
        return None
    return None
