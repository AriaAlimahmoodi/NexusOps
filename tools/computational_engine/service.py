"""Versioned computations over Iranian JobVision market data."""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import math
import re

from tools.dataset_registry import get_dataset_index
from tools.metric_registry import V1, get_metric
from tools.computational_engine.jobvision_fpga import is_scope_question, market_evidence
from tools.computational_engine.monthly_demand import METRICS as MONTHLY_DEMAND_METRICS


def now():
    return datetime.now(timezone.utc).isoformat()


DEFINITIONS = {
    **MONTHLY_DEMAND_METRICS,
    **{(name, V1): get_metric(name, V1).definition
       for name in ("demand_count", "demand_share", "recorded_share", "demand_growth")},
}


def compute(name, numerator, denominator=None, *, version="1.0.0", limitation=None):
    definition = DEFINITIONS.get((name, version))
    if definition is None:
        raise ValueError("Unknown computation or version")
    values = [numerator] if denominator is None else [numerator, denominator]
    if any(isinstance(x, bool) or not isinstance(x, (float, int)) or not math.isfinite(x) for x in values):
        raise ValueError("Invalid metric inputs")
    if name != "demand_growth" and numerator < 0:
        raise ValueError("Negative count or credits")
    if name == "demand_count":
        if denominator is not None or not isinstance(numerator, int):
            raise ValueError("Demand count requires an integer count")
        result = dict(result=numerator, unit=definition.unit, formula=definition.formula,
                      numerator=numerator, denominator=None, status="computed", limitation=None)
    else:
        if denominator is None or denominator < 0 or (name != "demand_growth" and numerator > denominator):
            raise ValueError("Invalid denominator")
        result = definition.evaluate(numerator, denominator, limitation)
        result["percent"] = round(result["result"], 2) if result["result"] is not None else None
    return dict(result, computation_id=name, metric_version=version)


MARKET_BATCH = "5ea2992462bba91dd6afe2d48f7e3878cc3a11c800f16472d60a66b4d1c13293"


def plan(question):
    q = question.strip().replace("پایتون", "Python")
    dates = re.findall(r"(?<![0-9])[0-9]{4}-(?:0[1-9]|1[0-2])(?![0-9])", q)
    trend = bool(re.search(r"trend|growth|روند|رشد", q, re.I))
    if trend and (len(dates) != 2 or dates[0] >= dates[1]):
        raise ValueError("Supply two distinct YYYY-MM months, earlier month first.")
    if not trend and dates:
        raise ValueError("Monthly filters require a trend request.")
    if not re.search("jobvision|جاب.?ویژن", q, re.I):
        raise ValueError("Select the JobVision pilot.")
    words = re.findall(r"[a-zA-Z][a-zA-Z0-9+#.-]*", q)
    excluded = set("compare in and jobvision demand trend growth for between from to skill coverage market the of at".split())
    skills = [w.lower().rstrip(".") for w in words if w.lower().rstrip(".") not in excluded]
    if len(skills) != 1:
        raise ValueError("Specify one canonical skill ID, for example Python.")
    return skills[0], dates


def jobvision_fpga_demand(question):
    skill, evidence, snapshot = market_evidence(question)
    total = snapshot["total_postings"]
    missing = snapshot["missing"]
    source = snapshot["source"]
    return {
        "question": question,
        "executed_at": now(),
        "skill_id": skill,
        "market": {
            "scope": {
                "source": source["publisher"], "country": source["country"],
                "role": snapshot["role"]["id"], "selection_field": snapshot["role"]["selection_field"],
                "collection_batch": source["collection_batch_sha256"],
                "first_activation_month": snapshot["first_activation_month"],
                "last_activation_month": snapshot["last_activation_month"],
            },
            "demand_count": compute("demand_count", evidence["unique_postings"]),
            "all_postings": compute("demand_share", evidence["unique_postings"], total),
            "postings_with_recorded_skills": compute(
                "recorded_share", evidence["structured_skills"], total - missing["structured_skills"]
            ),
            "postings_without_recorded_skills": missing["structured_skills"],
            "postings_without_description": missing["description"],
            "posting_evidence": evidence,
        },
    }


def is_legacy_syllabus_request(question):
    """Recognize FPGA syllabus lookups for coded courses outside the Iran catalog."""
    return bool(
        re.search(r"\bFPGA\b", question, re.I)
        and re.search(r"\b[A-Z]{2,}\s*\d{2,}\b", question, re.I)
        and re.search(r"syllabus|course\s+content|سرفصل|محتوای درس|شواهد درسی", question, re.I)
    )


def legacy_syllabus_unavailable(question):
    if re.search(r"[\u0600-\u06ff]", question):
        message = (
            "این پرسش به شواهد سرفصلِ کد درسی خارج از کاتالوگ ملی ایران اشاره دارد؛ "
            "چنین شاهدی در داده‌های فعلی ثبت نشده است. می‌توانم سرفصل‌های ثبت‌شده "
            "در کاتالوگ ملی ایران یا تقاضای بازار FPGA در ایران را بررسی کنم."
        )
    else:
        message = (
            "This asks for syllabus evidence for a course code outside Iran’s national catalog; "
            "that evidence is not present in the current data. I can check Iranian national "
            "curriculum entries or FPGA labor-market demand in Iran."
        )
    return {"status": "unavailable", "answer": message, "evidence": None}


def uses_local_evidence(question):
    return (
        is_legacy_syllabus_request(question)
        or is_scope_question(question)
    )






def answer(client, question):
    if is_legacy_syllabus_request(question):
        return legacy_syllabus_unavailable(question)
    if is_scope_question(question):
        return jobvision_fpga_demand(question)
    skill, dates = plan(question)
    if dates:
        return trend_report(client, skill, dates, question)
    raise ValueError("Use the market analytics tools for Iranian market rankings and comparisons.")





def trend_report(client, skill, dates, question):
    index = get_dataset_index("job_postings", "real")
    filters = {m: {"term": {"activation_month": m}} for m in dates}
    response = client.search(index=index, size=0, allow_partial_search_results=False,
        query={"term": {"collection_batch": MARKET_BATCH}},
        aggs={"months": {"filters": {"filters": filters}, "aggs": {
            "matched": {"filter": {"term": {"skills": skill}}},
            "missing": {"filter": {"term": {"skill_count": 0}}}
        }}})
    if response["timed_out"]:
        raise RuntimeError("Incomplete Elasticsearch response")
    months = {}
    for m in dates:
        bucket = response["aggregations"]["months"]["buckets"][m]
        months[m] = dict(share=compute("demand_share", bucket["matched"]["doc_count"], bucket["doc_count"]),
                         without_skills=bucket["missing"]["doc_count"])
    previous, current = [months[m]["share"]["result"] for m in dates]
    if previous is None or current is None:
        growth = dict(computation_id="demand_growth", metric_version="1.0.0", result=None,
                      percent=None, numerator=None, denominator=previous, unit="percent",
                      formula=DEFINITIONS["demand_growth", "1.0.0"].formula,
                      status="not_computable", limitation="empty_period")
    else:
        growth = compute("demand_growth", current - previous, previous)
    return dict(question=question, skill_id=skill, executed_at=now(), months=months, growth=growth,
                scope=dict(source="JobVision", country="Iran", collection_batch=MARKET_BATCH,
                           index=index, categories="Software development and network/DevOps pilot"))


def read_skill_metric(access, name, skill, *, version=V1, filters=(), budget=None):
    """Evaluate retained skill-demand metrics through one existing typed read.

    The caller supplies a canonical/approved skill and base population filters.
    The skill itself is a numerator facet, never silently part of the denominator.
    No writes, schema mutations, raw Elasticsearch queries or language inference.
    """
    from tools.analytical_access import ReadRequest, validate_read_request
    from tools.analytics_engine.models import FilterCondition, FilterGroup, FilterOperator
    from tools.computational_engine.skill_ids import canonical
    from tools.conversation_semantics import PROTECTED_IDENTITY_FIELDS
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
    from tools.metric_registry import METRIC_ALIASES

    key = METRIC_ALIASES.get((name, version), (name, version))
    contract = get_metric(*key)
    if key not in {(metric, V1) for metric in ("demand_count", "demand_share", "recorded_share")}:
        raise ValueError("Metric is not connected to the typed skill-demand reader.")
    if not isinstance(skill, str) or not skill.strip() or len(skill) > 160:
        raise ValueError("Provide a nonempty approved skill label.")
    skill_id = canonical(skill)
    if not isinstance(filters, tuple):
        raise ValueError("Population filters must be typed and immutable.")

    def fields(nodes):
        for node in nodes:
            if isinstance(node, FilterGroup):
                yield from fields(node.conditions)
            elif isinstance(node, FilterCondition):
                yield node.field
            else:
                raise ValueError("Population filter must be a typed condition.")

    # Do not conflate a skill facet with a population restriction; a distinct
    # skill-conditioned metric needs its own approved denominator contract.
    if set(fields(filters)) & (PROTECTED_IDENTITY_FIELDS | {"skills", "raw_skill_labels", "skill_count"}):
        raise ValueError("Population filter is incompatible with this metric.")
    request = ReadRequest(
        IRAN_CE_POSTINGS_ID, "counts", record_type="posting", filters=filters,
        facets=(("matching", FilterCondition("skills", FilterOperator.EQ, skill_id)),
                ("recorded", FilterCondition("skills", FilterOperator.EXISTS))),
    )
    validate_read_request(request)
    evidence = access.execute(request, budget=budget)
    base = {"computation_id":key[0], "metric_version":key[1], "skill_id":skill_id,
            "formula":contract.definition.formula, "unit":contract.definition.unit,
            "denominator_scope":contract.denominator, "limitation":contract.limitation,
            "evidence":evidence}
    if (evidence.status != "success" or not evidence.complete or
            (evidence.dataset, evidence.scope, evidence.classification, evidence.source) !=
            (IRAN_CE_POSTINGS_ID, "operational", "synthetic", contract.source_aliases[0])):
        return {**base, "status":"unavailable", "result":None, "reason":"unverified_read"}
    counts = evidence.data.get("counts", {})
    total, matched, recorded = (evidence.data.get("total_documents"), counts.get("matching"),
                                 counts.get("recorded"))
    if any(type(value) is not int for value in (total, matched, recorded)) or not 0 <= matched <= recorded <= total:
        return {**base, "status":"unavailable", "result":None, "reason":"inconsistent_counts"}
    denominator = {"demand_count":None, "demand_share":total, "recorded_share":recorded}[key[0]]
    calculation = compute(key[0], matched, denominator, version=key[1])
    # Retain the registry limitation separately from the formula evaluator's
    # reason for a non-computable result (e.g. zero denominator).
    return {**base, **calculation, "scope_limitation":contract.limitation,
            "population_documents":total, "recorded_documents":recorded}


def read_publication_years(access, start, end, *, budget=None):
    """Count synthetic operational postings by publication year in a bounded window.

    The registry's publication_years contract is evaluated with the Phase 3
    calendar aggregation. A separate exact coverage read detects postings
    without published_at; they are reported as incomplete rather than assigned
    to an invented year or silently omitted.
    """
    from tools.analytical_access import ReadRequest, validate_read_request
    from tools.analytics_engine.models import FilterCondition, FilterOperator
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
    from tools.metric_registry import get_metric

    contract = get_metric("publication_years", V1)
    window_start = date.fromisoformat(start)
    window_end = date.fromisoformat(end)
    coverage_request = ReadRequest(
        MARKET, "counts", record_type="posting",
        facets=(("missing_publication_date",
                 FilterCondition("published_at", FilterOperator.NOT_EXISTS)),),
    )
    calendar_request = ReadRequest(
        MARKET, "calendar", record_type="posting",
        calendar=("published_at", "year", start, end), limit=500,
    )
    # Validate both contracts before performing either network request.
    validate_read_request(coverage_request)
    validate_read_request(calendar_request)
    coverage = access.execute(coverage_request, budget=budget)
    calendar = access.execute(calendar_request, budget=budget)
    base = {
        "computation_id": "publication_years", "metric_version": V1,
        "formula": contract.definition.formula, "unit": contract.definition.unit,
        "scope": contract.scope, "classification": "synthetic",
        "source": contract.source_aliases[0], "window": {"start": start, "end_exclusive": end},
        "limitation": contract.limitation, "evidence": {"coverage": coverage, "calendar": calendar},
    }
    if any(result.status != "success" or not result.complete for result in (coverage, calendar)):
        return {**base, "status": "unavailable", "result": None,
                "reason": "incomplete_read_evidence"}
    total = coverage.data.get("total_documents")
    missing = coverage.data.get("counts", {}).get("missing_publication_date")
    expected_evidence = (MARKET, "operational", "synthetic", contract.source_aliases[0])
    if (
        (coverage.dataset, coverage.scope, coverage.classification, coverage.source) != expected_evidence
        or type(total) is not int or total < 0
        or type(missing) is not int or not 0 <= missing <= total
        or (calendar.dataset, calendar.scope, calendar.classification, calendar.source) != expected_evidence
    ):
        return {**base, "status": "unavailable", "result": None,
                "reason": "inconsistent_read_evidence"}
    if missing:
        return {**base, "status": "unavailable", "result": None,
                "reason": "missing_publication_dates", "population_documents": total,
                "missing_publication_date_documents": missing}
    buckets = calendar.data.get("buckets")
    ranged_total = calendar.data.get("total_documents")
    if not isinstance(buckets, list) or type(ranged_total) is not int or ranged_total < 0:
        return {**base, "status": "unavailable", "result": None,
                "reason": "malformed_calendar_evidence"}
    years = {}
    for bucket in buckets:
        key = bucket.get("key") if isinstance(bucket, dict) else None
        count = bucket.get("documents") if isinstance(bucket, dict) else None
        if (not isinstance(key, tuple) or len(key) != 1 or not isinstance(key[0], str) or
                type(count) is not int or count < 0):
            return {**base, "status": "unavailable", "result": None,
                    "reason": "malformed_calendar_bucket"}
        try:
            date.fromisoformat(key[0])
        except ValueError:
            return {**base, "status": "unavailable", "result": None,
                    "reason": "malformed_calendar_bucket"}
        year = key[0][:4]
        if (key[0] != f"{year}-01-01" or
                not window_start.year <= int(year) <= (window_end - timedelta(days=1)).year):
            return {**base, "status": "unavailable", "result": None,
                    "reason": "malformed_calendar_bucket"}
        if year in years:
            return {**base, "status": "unavailable", "result": None,
                    "reason": "duplicate_calendar_year"}
        years[year] = count
    if sum(years.values()) != ranged_total:
        return {**base, "status": "unavailable", "result": None,
                "reason": "inconsistent_calendar_total"}
    return {**base, "status": "computed", "result": dict(sorted(years.items())),
            "window_documents": ranged_total, "population_documents": total,
            "missing_publication_date_documents": 0}


def read_skill_frequency_ranking(access, *, limit=10, budget=None):
    """Return an exact bounded ranking from the typed composite grouping read.

    A single composite page is intentionally required. More than 500 distinct
    skills, incomplete reads, missing indexed skill values, or any evidence of
    a terms approximation makes the ranking unavailable; no partial top-N is
    presented as exact.
    """
    from tools.analytical_access import ReadBudget, ReadRequest, validate_read_request
    from tools.computational_engine.skill_ids import canonical
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
    from tools.metric_registry import get_metric

    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("Ranking limit must be an integer from 1 through 50.")
    contract = get_metric("skill_frequency_ranking", V1)
    request = ReadRequest(
        MARKET, "group", record_type="posting", keys=("skills",), limit=500,
    )
    validate_read_request(request)
    result = access.execute(request, budget=budget if budget is not None else ReadBudget())
    base = {
        "computation_id": "skill_frequency_ranking", "metric_version": contract.definition.version,
        "formula": contract.definition.formula, "unit": contract.definition.unit,
        "scope": contract.scope, "classification": "synthetic",
        "source": contract.source_aliases[0], "limitation": contract.limitation,
        "evidence": result,
    }

    def unavailable(reason, **details):
        return {**base, "status": "unavailable", "result": None,
                "reason": reason, **details}

    expected = (MARKET, "operational", "synthetic", contract.source_aliases[0])
    if result.status != "success" or result.operation != "group":
        return unavailable("incomplete_or_unavailable_aggregation")
    if ((result.dataset, result.scope, result.classification, result.source) != expected or
            not isinstance(result.data, dict)):
        return unavailable("source_or_scope_mismatch")
    if result.data.get("next") is not None:
        return unavailable("skill_bucket_limit_exceeded", maximum_skill_buckets=500)
    if result.complete is not True:
        return unavailable("incomplete_or_unavailable_aggregation")
    diagnostics = result.diagnostics if isinstance(result.diagnostics, dict) else {}
    if (result.warnings or diagnostics.get("approximate") is True or
            diagnostics.get("doc_count_error_upper_bound", 0) not in (0, None) or
            diagnostics.get("sum_other_doc_count", 0) not in (0, None) or
            result.data.get("doc_count_error_upper_bound", 0) not in (0, None) or
            result.data.get("sum_other_doc_count", 0) not in (0, None)):
        return unavailable("approximate_or_omitted_aggregation_evidence")
    total = result.data.get("total_documents")
    buckets = result.data.get("buckets")
    if type(total) is not int or total < 0 or not isinstance(buckets, list):
        return unavailable("malformed_aggregation_evidence")
    if len(buckets) > 500:
        return unavailable("skill_bucket_limit_exceeded", population_documents=total,
                           returned_skill_buckets=len(buckets), maximum_skill_buckets=500)

    counts = {}
    missing_documents = 0
    for bucket in buckets:
        key = bucket.get("key") if isinstance(bucket, dict) else None
        count = bucket.get("documents") if isinstance(bucket, dict) else None
        if (not isinstance(key, tuple) or len(key) != 1 or type(count) is not int or
                count < 0 or count > total):
            return unavailable("malformed_skill_bucket")
        skill = key[0]
        if skill is None:
            missing_documents = count
            continue
        if not isinstance(skill, str) or not skill or len(skill) > 160:
            return unavailable("invalid_skill_identifier")
        if canonical(skill) != skill:
            return unavailable("noncanonical_indexed_skill_identifier")
        if skill in counts:
            return unavailable("duplicate_skill_bucket")
        counts[skill] = count
    if missing_documents:
        return unavailable("missing_indexed_skill_values", population_documents=total,
                           missing_skill_documents=missing_documents)
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:limit]
    rows = [{"rank": position, "skill_id": skill, "posting_count": count}
            for position, (skill, count) in enumerate(ranked, start=1)]
    return {**base, "status": "computed", "result": rows,
            "population_documents": total, "skill_buckets": len(counts),
            "missing_skill_documents": 0, "trace_id": result.trace_id}


def read_monthly_demand(access, skill, start, end, *, budget=None):
    """Use typed monthly composite facets and the registered shared calculator."""
    from tools.analytical_access import MAX_REQUESTS, ReadBudget, ReadRequest, validate_read_request
    from tools.analytics_engine.models import FilterCondition, FilterOperator
    from tools.computational_engine.monthly_demand import (
        VERSION as monthly_version, prepare_monthly_demand,
        summarize_monthly_demand,
    )
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID as MARKET
    from tools.metric_registry import get_metric

    skill_id, months, exclusive_end = prepare_monthly_demand(skill, start, end)
    monthly_contract = get_metric("demand_score", monthly_version)
    average_contract = get_metric("average_demand_score", monthly_version)
    budget = budget if budget is not None else ReadBudget()
    coverage_request = ReadRequest(
        MARKET, "counts", record_type="posting",
        facets=(("missing_publication_date",
                 FilterCondition("published_at", FilterOperator.NOT_EXISTS)),),
    )
    calendar_request = ReadRequest(
        MARKET, "calendar", record_type="posting", keys=("posting_id",),
        facets=(("recorded", FilterCondition("skills", FilterOperator.EXISTS)),
                ("matching", FilterCondition("skills", FilterOperator.EQ, skill_id))),
        calendar=("published_at", "month", start.isoformat(), exclusive_end.isoformat()),
        limit=500,
    )
    validate_read_request(coverage_request)
    validate_read_request(calendar_request)
    coverage = access.execute(coverage_request, budget=budget)

    source = monthly_contract.source_aliases[0]
    expected = (MARKET, "operational", "synthetic", source)

    def unavailable(reason, **details):
        return {
            "status": "unavailable", "result": None, "reason": reason,
            "computation_ids": ("demand_score", "average_demand_score"),
            "metric_version": monthly_version, "scope": monthly_contract.scope,
            "classification": "synthetic", "source": source,
            "limitations": (monthly_contract.limitation, average_contract.limitation),
            "window": {"start_month": start.isoformat()[:7], "end_month": end.isoformat()[:7],
                       "end_exclusive": exclusive_end.isoformat()},
            "evidence": {"coverage_trace_id": getattr(coverage, "trace_id", None), **details},
        }

    def valid_envelope(read, operation):
        return ((read.dataset, read.scope, read.classification, read.source) == expected and
                read.operation == operation)

    if (coverage.status != "success" or coverage.complete is not True or
            not valid_envelope(coverage, "counts") or not isinstance(coverage.data, dict)):
        return unavailable("incomplete_publication_date_coverage")
    population = coverage.data.get("total_documents")
    coverage_counts = coverage.data.get("counts")
    if not isinstance(coverage_counts, dict):
        return unavailable("malformed_publication_date_coverage")
    missing_dates = coverage_counts.get("missing_publication_date")
    if (type(population) is not int or population < 0 or type(missing_dates) is not int or
            not 0 <= missing_dates <= population):
        return unavailable("malformed_publication_date_coverage")
    if missing_dates:
        return unavailable("missing_publication_dates", population_documents=population,
                           missing_publication_date_documents=missing_dates)

    after = None
    page_results = []
    seen = set()
    grouped_documents = 0
    window_documents = None
    maximum_pages = min(59, max(0, MAX_REQUESTS - budget.requests))
    complete = False
    for _ in range(maximum_pages):
        request = replace(calendar_request, after=after)
        page = access.execute(request, budget=budget)
        page_results.append(page)
        if (page.status != "success" or not valid_envelope(page, "calendar") or
                not isinstance(page.data, dict)):
            return unavailable("incomplete_monthly_aggregation", calendar_pages=len(page_results))
        total = page.data.get("total_documents")
        buckets = page.data.get("buckets")
        if type(total) is not int or total < 0 or not isinstance(buckets, list):
            return unavailable("malformed_monthly_aggregation", calendar_pages=len(page_results))
        if window_documents is None:
            window_documents = total
        elif total != window_documents:
            return unavailable("monthly_population_changed_between_pages", calendar_pages=len(page_results))
        if page.warnings or (page.diagnostics.get("approximate") is True
                             if isinstance(page.diagnostics, dict) else False):
            return unavailable("approximate_or_incomplete_monthly_aggregation",
                               calendar_pages=len(page_results))

        for bucket in buckets:
            key = bucket.get("key") if isinstance(bucket, dict) else None
            documents = bucket.get("documents") if isinstance(bucket, dict) else None
            facets = bucket.get("facets") if isinstance(bucket, dict) else None
            if (not isinstance(key, tuple) or len(key) != 2 or
                    not isinstance(key[0], str) or not isinstance(key[1], str) or
                    not key[1].strip() or len(key[1]) > 1024 or
                    type(documents) is not int or documents <= 0 or documents > total or
                    not isinstance(facets, dict)):
                return unavailable("malformed_monthly_bucket", calendar_pages=len(page_results))
            try:
                bucket_date = date.fromisoformat(key[0])
            except ValueError:
                return unavailable("malformed_month_bucket", calendar_pages=len(page_results))
            month_name = key[0][:7]
            if (key[0] != f"{month_name}-01" or month_name not in months or
                    bucket_date.day != 1):
                return unavailable("month_bucket_outside_requested_window",
                                   calendar_pages=len(page_results))
            identity = (month_name, key[1])
            if identity in seen:
                return unavailable("duplicate_month_posting_bucket", calendar_pages=len(page_results))
            seen.add(identity)
            recorded = facets.get("recorded")
            matched = facets.get("matching")
            if (type(recorded) is not int or type(matched) is not int or
                    not 0 <= matched <= recorded <= documents):
                return unavailable("inconsistent_monthly_facets", calendar_pages=len(page_results))
            grouped_documents += documents
            if recorded:
                months[month_name][0].add(key[1])
            if matched:
                months[month_name][1].add(key[1])

        next_after = page.data.get("next")
        if page.complete is True:
            if next_after is not None:
                return unavailable("inconsistent_composite_completion", calendar_pages=len(page_results))
            complete = True
            break
        if (next_after is None or not isinstance(next_after, tuple) or len(next_after) != 2 or
                not isinstance(next_after[0], str) or not isinstance(next_after[1], str) or
                after is not None and next_after <= after):
            return unavailable("invalid_composite_continuation", calendar_pages=len(page_results))
        after = next_after
    if not complete:
        return unavailable("monthly_bucket_page_limit_exceeded", calendar_pages=len(page_results),
                           maximum_pages=maximum_pages)
    if grouped_documents != window_documents:
        return unavailable("monthly_bucket_population_mismatch", calendar_pages=len(page_results),
                           grouped_documents=grouped_documents,
                           window_documents=window_documents)
    if window_documents > population:
        return unavailable("monthly_window_exceeds_population", calendar_pages=len(page_results),
                           window_documents=window_documents, population_documents=population)

    calculation = summarize_monthly_demand(skill_id, start, end, months)
    return {
        **calculation, "status": "computed", "result": calculation,
        "computation_ids": ("demand_score", "average_demand_score"),
        "scope": monthly_contract.scope, "classification": "synthetic",
        "source": source, "limitations": (monthly_contract.limitation, average_contract.limitation),
        "monthly_formula": monthly_contract.definition.formula,
        "average_formula": average_contract.definition.formula,
        "population_documents": population, "window_documents": window_documents,
        "missing_publication_date_documents": 0,
        "evidence": {
            "coverage_trace_id": coverage.trace_id,
            "calendar_trace_ids": tuple(page.trace_id for page in page_results),
            "read_requests": budget.requests,
            "read_limitations": tuple(dict.fromkeys(
                limitation for page in page_results for limitation in page.limitations
            )),
        },
    }


def read_peak_year(access, start, end, *, budget=None):
    """Derive the registered peak-year metric from verified publication-year counts."""
    from tools.metric_registry import get_metric

    contract = get_metric("peak_year", V1)
    years = read_publication_years(access, start, end, budget=budget)
    base = {
        "computation_id": "peak_year", "metric_version": V1,
        "formula": contract.definition.formula, "unit": contract.definition.unit,
        "scope": contract.scope, "classification": years.get("classification"),
        "source": years.get("source"), "window": years.get("window"),
        "limitation": contract.limitation, "evidence": years.get("evidence"),
    }
    if years.get("status") != "computed":
        return {**base, "status": years.get("status", "unavailable"), "result": None,
                "reason": years.get("reason", "unverified_year_counts")}
    counts = years.get("result")
    if not isinstance(counts, dict) or any(
        not isinstance(year, str) or not year.isdigit() or type(count) is not int or count < 0
        for year, count in counts.items()
    ):
        return {**base, "status": "unavailable", "result": None,
                "reason": "malformed_year_counts"}
    if not counts or max(counts.values()) == 0:
        peak = None
        status = "not_computable"
    else:
        peak = min(year for year, count in counts.items() if count == max(counts.values()))
        status = "computed"
    return {**base, "status": status, "result": peak, "year_counts": counts,
            "window_documents": years["window_documents"],
            "population_documents": years["population_documents"],
            "missing_publication_date_documents": years["missing_publication_date_documents"]}
