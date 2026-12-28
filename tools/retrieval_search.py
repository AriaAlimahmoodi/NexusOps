"""Native search preparation and response checks for the future shared read path."""

from collections.abc import Callable, Mapping
from dataclasses import replace
from html import unescape
from math import isfinite

from tools.adapters.elasticsearch_adapter import ElasticsearchAdapterError
from tools.analytical_access import ReadResult, _contract, _plan
from tools.retrieval_contract import (
    MAX_RESULTS, PreparedRetrieval, RetrievalRequest, RetrievalRequestError, prepare_retrieval,
)

HIGHLIGHT_PRE_TAG = "<nexusops-hit>"
HIGHLIGHT_POST_TAG = "</nexusops-hit>"
MAX_HIGHLIGHT_FRAGMENTS = 3
MAX_HIGHLIGHT_FRAGMENT_SIZE = 900


def prepare_retrieval_batch(
    requests: tuple[RetrievalRequest, ...], *, limit: int,
) -> tuple[PreparedRetrieval, ...]:
    """Reserve bounded per-source windows in request order, without pooling scores."""
    if (not isinstance(requests, tuple) or not requests or type(limit) is not int
            or not len(requests) <= limit <= MAX_RESULTS):
        raise RetrievalRequestError("invalid_request", "The total limit must cover every requested source.")
    sources = tuple(prepare_retrieval(request) for request in requests)
    if len({source.alias for source in sources}) != len(sources):
        raise RetrievalRequestError("invalid_request", "Request each source at most once.")

    sizes = [1] * len(sources)
    remaining = min(limit, sum(source.selection.limit for source in sources)) - len(sources)
    while remaining:
        for position, source in enumerate(sources):
            if sizes[position] < source.selection.limit:
                sizes[position] += 1
                remaining -= 1
                if not remaining:
                    break
    return tuple(
        replace(source, selection=replace(source.selection, limit=size))
        for source, size in zip(sources, sizes)
    )


def retrieval_search_args(
    request: PreparedRetrieval, compile_filters: Callable[[dict], dict], timeout: float,
) -> dict:
    """Build internal search arguments using the shared plan and filter compiler.

    The shared transport supplies the timeout and owns the client, retries and budget.
    This function accepts only the internal output of the preparation boundary.
    """
    contract = _contract(request.selection)
    plan = _plan(request.selection, contract)
    filters = compile_filters(plan["filters"])
    query = filters if request.text_query is None else {
        "bool": {"must": [request.text_query], "filter": [filters]},
    }
    args = {
        "index": plan["index"],
        "query": query,
        "source": list(plan["fields"]),
        "size": plan["limit"],
        "timeout": f"{max(1, int(timeout * 900))}ms",
        "allow_partial_search_results": False,
        "allow_no_indices": False,
        "ignore_unavailable": False,
        "track_total_hits": plan["limit"] + 1,
    }
    if request.text_query is not None:
        text_fields = tuple(
            field for field in request.selection.fields
            if contract["fields"][field]["type"] == "text"
        )
        if text_fields:
            args["highlight"] = {
                "pre_tags": [HIGHLIGHT_PRE_TAG],
                "post_tags": [HIGHLIGHT_POST_TAG],
                "encoder": "html",
                "require_field_match": True,
                "fields": {field: {
                    "fragment_size": MAX_HIGHLIGHT_FRAGMENT_SIZE,
                    "number_of_fragments": MAX_HIGHLIGHT_FRAGMENTS,
                    "boundary_scanner": "sentence",
                    "order": "score",
                } for field in text_fields},
            }
    return args


def _validated_highlights(value, source, allowed_fields):
    if value is None:
        return []
    if not isinstance(value, Mapping) or not set(value) <= allowed_fields:
        raise ValueError("Unexpected highlighted field.")
    excerpts = []
    for field, fragments in value.items():
        text = source.get(field)
        if not isinstance(text, str) or not isinstance(fragments, list) or len(fragments) > MAX_HIGHLIGHT_FRAGMENTS:
            raise ValueError("Invalid highlight response.")
        for fragment in fragments:
            if not isinstance(fragment, str) or len(fragment) > 16000:
                raise ValueError("Invalid highlight fragment.")
            plain = _strip_highlight_tags(fragment)
            if plain is None:
                continue
            if not plain or plain not in text:
                continue
            start = text.find(plain)
            excerpts.append({
                "field": field, "text": plain, "start_char": start,
                "end_char": start + len(plain), "method": "elasticsearch_highlight",
            })
    return excerpts


def _strip_highlight_tags(fragment):
    """Strip only well-formed, non-nested native highlight tags."""
    pieces = []
    position = 0
    open_highlight = False
    pair_count = 0
    while position < len(fragment):
        pre = fragment.find(HIGHLIGHT_PRE_TAG, position)
        post = fragment.find(HIGHLIGHT_POST_TAG, position)
        candidates = [(index, tag, is_pre) for index, tag, is_pre in (
            (pre, HIGHLIGHT_PRE_TAG, True), (post, HIGHLIGHT_POST_TAG, False),
        ) if index >= 0]
        if not candidates:
            pieces.append(fragment[position:])
            position = len(fragment)
            break
        index, tag, is_pre = min(candidates, key=lambda candidate: candidate[0])
        pieces.append(fragment[position:index])
        if is_pre == open_highlight:
            return None
        open_highlight = is_pre
        if not is_pre:
            pair_count += 1
        position = index + len(tag)
    if open_highlight or pair_count == 0:
        return None
    return unescape("".join(pieces))


def verify_retrieval_backings(
    request: PreparedRetrieval, before: Mapping, after: Mapping,
) -> frozenset[str]:
    """Compare exact alias snapshots captured by the trusted transport.

    This detects observed membership or policy drift. Snapshot equality does
    not provide atomicity across the search and metadata requests.
    """
    def bindings(snapshot):
        if not isinstance(snapshot, Mapping) or not snapshot:
            raise ValueError("Missing alias snapshot.")
        policies = {}
        for index, metadata in snapshot.items():
            if (not isinstance(index, str) or not index or index == request.alias
                    or any(char.isspace() or char in "*,?" for char in index)
                    or not isinstance(metadata, Mapping)):
                raise ValueError("Invalid backing index.")
            aliases = metadata.get("aliases")
            if (not isinstance(aliases, Mapping) or not isinstance(aliases.get(request.alias), Mapping)):
                raise ValueError("Metadata does not resolve the requested alias.")
            policies[index] = dict(aliases[request.alias])
        return policies

    try:
        expected = bindings(before)
        if expected != bindings(after):
            raise ValueError("Alias membership or policy changed.")
    except ValueError as exc:
        raise ElasticsearchAdapterError(
            "The alias could not be verified for this retrieval.", details={"code": "alias_binding"},
        ) from exc
    return frozenset(expected)


def _hits(response: Mapping, limit: int) -> tuple[list, bool]:
    if not isinstance(response, Mapping) or "error" in response:
        raise ValueError("Invalid search response.")
    timed_out = response["timed_out"]
    terminated = response.get("terminated_early", False)
    shards = response["_shards"]
    total_shards, successful, failed = (shards[name] for name in ("total", "successful", "failed"))
    if (type(timed_out) is not bool or type(terminated) is not bool
            or any(type(value) is not int or value < 0 for value in (total_shards, successful, failed))
            or total_shards == 0 or successful + failed > total_shards):
        raise ValueError("Invalid search completion metadata.")
    if timed_out or terminated or failed or successful != total_shards:
        return [], True
    hits = response["hits"]
    rows = hits["hits"]
    total = hits["total"]["value"]
    relation = hits["total"]["relation"]
    if (not isinstance(rows, list) or type(total) is not int or total < 0
            or relation not in ("eq", "gte") or (relation == "gte" and total <= limit)):
        raise ValueError("Invalid search hit window.")
    if len(rows) < min(total, limit):
        return [], True
    if len(rows) != min(total, limit):
        raise ValueError("Search hits exceed the expected window.")
    return rows, False


def normalize_retrieval_result(
    request: PreparedRetrieval, response: Mapping | ElasticsearchAdapterError, *,
    trace_id: str, duration_ms: float, requests: int, verified_backings: frozenset[str] | None = None,
) -> ReadResult:
    """Validate one source reply and keep native ranking within that source."""
    selection = request.selection
    limitations = (["Bounded search window; relevance scores are source-local."]
                   if request.text_query is not None else
                   ["Bounded exact-filter selection; records follow registered identity ordering."])
    records = []
    error = None
    status = "backend_unavailable"
    raw_hit_count = None
    if isinstance(response, ElasticsearchAdapterError):
        code = response.details.get("code", "backend")
        if code in ("budget", "timeout", "partial"):
            status = "partial_retrieval"
        elif code == "authorization":
            status = "unauthorized_scope"
        error = {"code": code, "message": "Source read failed."}
    else:
        try:
            raw_hits = response.get("hits", {}).get("hits") if isinstance(response, Mapping) else None
            if isinstance(raw_hits, list):
                raw_hit_count = len(raw_hits)
            hits, partial = _hits(response, selection.limit)
            seen = set()
            missing_evidence = False
            positive_score = False
            contract = _contract(selection)
            text_fields = tuple(
                field for field in selection.fields if contract["fields"][field]["type"] == "text"
            )
            highlight_fields = set(text_fields) if request.text_query is not None else set()
            for hit in hits:
                identifier, index, source = hit["_id"], hit["_index"], hit["_source"]
                if (not isinstance(identifier, str) or not identifier.strip()
                        or not isinstance(index, str) or not index.strip()
                        or not isinstance(source, Mapping) or (index, identifier) in seen):
                    raise ValueError("Invalid hit identity or source.")
                if verified_backings is not None and index not in verified_backings:
                    raise ValueError("Unexpected physical index in search result.")
                score = hit.get("_score")
                if ((score is None and request.text_query is not None)
                        or (score is not None and
                            (type(score) not in (int, float) or not isfinite(score) or score < 0))):
                    raise ValueError("Invalid relevance score.")
                positive_score |= score is not None and score > 0
                seen.add((index, identifier))
                projected = {field: source[field] for field in selection.fields if field in source}
                highlights = _validated_highlights(hit.get("highlight"), source, highlight_fields)
                if "data_classification" in source and source["data_classification"] != request.classification:
                    raise ValueError("Hit classification differs from source scope.")
                required = ("review_status",) if "review_status" in selection.fields else ()
                if (not projected or (request.text_query is not None and not any(
                    isinstance(projected.get(field), str) and projected[field].strip() for field in text_fields
                )) or any(not isinstance(projected.get(field), str) or not projected[field].strip()
                          for field in required)):
                    missing_evidence = True
                    continue
                records.append({"id": identifier, "index": index, "score": score,
                                "data": projected, "highlights": highlights})
            unscored = request.text_query is not None and bool(hits) and not positive_score
            if unscored:
                records.clear()
                status = "partial_retrieval"
                error = {"code": "ranking_unavailable", "message": "Text search returned no positive relevance scores."}
            elif partial or missing_evidence:
                status = "partial_retrieval"
                code = "missing_evidence" if missing_evidence else "partial"
                error = {"code": code, "message": "The source did not return a complete evidence window."}
            else:
                status = "success_bounded" if records else "no_matches"
        except (KeyError, TypeError, ValueError, OverflowError):
            records.clear()
            error = {"code": "invalid_response", "message": "Invalid source response."}

    return ReadResult(
        status=status, operation="retrieve", dataset=selection.dataset, source=request.alias,
        scope=selection.scope, classification=request.classification,
        grain={}, count_unit="documents", data={"records": records, "limit": selection.limit},
        filters=tuple(item.to_dict() for item in selection.filters),
        complete=status == "no_matches",
        provenance={"alias": request.alias, "projected_fields": selection.fields,
                    "raw_hit_count": raw_hit_count, "normalized_record_count": len(records)},
        duration_ms=duration_ms, trace_id=trace_id, requests=requests,
        limitations=tuple(limitations), error=error,
    )
