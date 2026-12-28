"""Source selection and measured summaries for the Persian market chat."""
from collections import Counter
from itertools import combinations
import re
import unicodedata
from uuid import uuid4

from elasticsearch.helpers import scan

from tools.adapters.elasticsearch_adapter import ElasticsearchAdapter
from tools.analytical_access import AnalyticalAccess, ReadRequest
from tools.analytics_engine.models import FilterCondition, FilterOperator
from tools.computational_engine.skill_ids import ALIASES, canonical
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

JOBVISION = re.compile(r"job\s*vision|جاب[\s‌-]*ویژن", re.IGNORECASE)
OTHER_SOURCE = re.compile(r"iran\s*it\s*jobs|ایران[\s‌-]*آی[\s‌-]*تی[\s‌-]*جابز|آگهی.{0,12}واقعی|داده.{0,8}واقعی", re.IGNORECASE)
ACADEMIC = re.compile(r"برنامه.{0,5}درسی|دانشگاه|سرفصل|کاتالوگ دروس")
MARKET = re.compile(r"بازار.{0,4}کار|آگهی|پرتکرارترین.{0,12}مهارت|تقاضای.{0,8}مهارت")
JOBVISION_SOURCES = ("JobVision job postings", "JobVision hardware role candidates")


def _normalize(question):
    return unicodedata.normalize("NFKC", question).translate(str.maketrans(
        "يك۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "یک01234567890123456789"
    ))


def select_market(question):
    question = _normalize(question)
    if JOBVISION.search(question):
        if re.search(r"\bpython\b|پایتون", question, re.I) and re.search(r"چند|تعداد", question):
            return "jobvision_python_count"
        return None  # Preserve explicit source delegation.
    if OTHER_SOURCE.search(question) or ACADEMIC.search(question):
        return None
    if MARKET.search(question):
        return IRAN_CE_POSTINGS_ID
    return None


def jobvision_python_query():
    labels = sorted({"python"} | {label for label, skill in ALIASES.items() if skill == "python"})
    return {"bool": {"filter": [
        {"term": {"data_classification": "real"}},
        {"terms": {"source": list(JOBVISION_SOURCES)}},
        {"bool": {"should": [
            {"term": {"skills": {"value": label, "case_insensitive": True}}} for label in labels
        ], "minimum_should_match": 1}},
    ]}}


def answer_jobvision_python(client):
    response = client.count(index="job_postings_real", query=jobvision_python_query())
    if response["_shards"]["failed"]:
        raise RuntimeError("JobVision count returned failed shards.")
    n = response["count"]
    return {"answer": f"در داده‌های واقعی JobVision، Python در مهارت‌های ثبت‌شدهٔ {n:,} آگهی آمده است.",
            "dataset_id": "job_postings_real", "trace_id": "ui-" + uuid4().hex,
            "evidence": {"matched_postings": n, "source": "JobVision", "matching_field": "skills"}}


def _named_skill_metric(question):
    share = re.search(r"درصد|سهم|از\s+هر\s+100\s+آگهی|percent(?:age)?|share|%", question, re.I)
    frequency = re.search(r"فراوانی|frequency", question, re.I)
    count = re.search(r"چند|تعداد|شمار|how many|count", question, re.I)
    if not (share or frequency or count):
        return None

    # Prefer an explicit skill label. The structured query uses the canonical
    # ID, including multiword identifiers such as "rest api".
    label = re.search(
        r"(?:مهارت(?:[‌ ]های)?|skill(?:s)?)\s*[:«]?\s*"
        r"([a-z][a-z0-9+#./-]*(?:[ ]+[a-z][a-z0-9+#./-]*)*)",
        question, re.I,
    )
    if label:
        value = re.split(r"\s+(?:in|among|appear|is|was|were|and|or)\b", label[1], maxsplit=1, flags=re.I)[0]
    else:
        matches = {
            canonical(alias) for alias in ALIASES
            if re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", question, re.I)
        }
        if not matches and re.search(r"مهارت|دارای|شامل|آمده|ذکر|ثبت شده|سند آگهی", question):
            matches = {canonical(word) for word in re.findall(
                r"(?<![\w-])[A-Za-z][A-Za-z0-9+#.-]*(?![\w-])", question
            )}
        if len(matches) != 1:
            return None
        value = matches.pop()
    return canonical(value.rstrip(".")), "demand_share" if share else "posting_frequency" if frequency else "demand_count"


def _answer_named_skill(client, question, job_field, skill, metric):
    filters = (FilterCondition("job_field", FilterOperator.EQ, job_field),) if job_field else ()
    facets = [("matching", FilterCondition("skills", FilterOperator.EQ, skill))]
    recorded = metric == "demand_share" and re.search(
        r"(?:دارای|با)\s+مهارت(?:[‌ ]های)?\s+ثبت|recorded skills", question, re.I,
    )
    if recorded:
        facets.append(("recorded", FilterCondition("skills", FilterOperator.EXISTS)))
    result = AnalyticalAccess(ElasticsearchAdapter(client)).execute(ReadRequest(
        IRAN_CE_POSTINGS_ID, "counts", record_type="posting", filters=filters, facets=tuple(facets),
    ))
    if result.status != "success":
        raise RuntimeError("Scenario count could not be completed.")
    matched = result.data["counts"]["matching"]
    evidence = {
        "metric": metric, "skill_id": skill, "index": IRAN_CE_POSTINGS_ID,
        "matched_postings": matched, "matching_field": "skills", "data_classification": "synthetic",
    }
    numeric_only = re.search(r"فقط\s+(?:عدد|رقم|تعداد|مقدار عددی)|(?:number|numeric) only|only (?:the )?number", question, re.I)
    if metric == "demand_share":
        total = result.data["counts"]["recorded"] if recorded else result.data["total_documents"]
        share = round(100 * matched / total, 2) if total else None
        evidence.update(numerator=matched, denominator=total, percent=share,
                        denominator_scope="postings_with_recorded_skills" if recorded else "all_scoped_postings")
        if share is None:
            answer = "در این دامنه درصد قابل محاسبه نیست."
        elif re.search(r"از\s+هر\s+100\s+آگهی", question) and not numeric_only:
            answer = f"در سناریوی مصنوعی، به‌طور میانگین {share:.2f} آگهی از هر ۱۰۰ آگهی مهارت {skill} دارند."
        else:
            answer = f"{share:.2f}" if numeric_only else (
                f"در سناریوی مصنوعی، {skill} در {matched:,} آگهی از {total:,} آگهی این دامنه ثبت شده است ({share:.2f}٪)."
            )
    else:
        answer = str(matched) if numeric_only else f"در سناریوی مصنوعی، مهارت {skill} در {matched:,} آگهی ثبت شده است."
    return {"answer": answer, "dataset_id": IRAN_CE_POSTINGS_ID, "trace_id": "ui-" + uuid4().hex,
            "evidence": evidence}


def posting_skill_pairs(labels):
    return combinations(sorted({canonical(skill) for skill in labels}), 2)


def leading_skill_pair(pairs):
    if not pairs:
        return None
    pair, count = min(pairs.items(), key=lambda item: (-item[1], item[0]))
    return {"skills": list(pair), "posting_count": count}


def answer_scenario(client, question):
    q = _normalize(question)
    yearly = bool(re.search(r"هر سال|سالانه|به تفکیک سال|کدام سال", q))
    pair_requested = bool(re.search(r"جفت|هم.{0,3}رخداد|هم.{0,3}وقوع", q))
    top_requested = bool(re.search(r"پرتکرار|پرتقاضا|بیشترین.{0,8}مهارت|(?:پنج|5)\s+مهارت\s+اول", q))
    conditions: list[dict] = [{"term": {"data_classification": "synthetic"}}]
    job_field = "امنیت سایبری" if "امنیت سایبری" in q else None
    if job_field:
        conditions.append({"term": {"job_field": job_field}})
    years_in_question = re.findall(r"(?<!\d)20\d{2}(?!\d)", q)
    if yearly and len(years_in_question) == 2:
        first, last = sorted(years_in_question)
        conditions.append({"range": {"published_at": {"gte": first + "-01-01",
                                                       "lte": last + "-12-31"}}})
    if not (yearly or pair_requested or top_requested):
        named = _named_skill_metric(q)
        if named:
            return _answer_named_skill(client, q, job_field, *named)
    years, skills, pairs = Counter(), Counter(), Counter()
    total = 0
    fields = (["published_at"] if yearly else []) + (["skills"] if top_requested or pair_requested else [])
    query = {"query": {"bool": {"filter": conditions}}, "_source": fields or False}
    for hit in scan(client, index=IRAN_CE_POSTINGS_ID, query=query,
                    allow_partial_search_results=False):
        total += 1
        row = hit.get("_source") or {}
        if yearly:
            years[row["published_at"][:4]] += 1
        if top_requested or pair_requested:
            if pair_requested:
                pairs.update(posting_skill_pairs(row["skills"]))
            else:
                skills.update({canonical(skill) for skill in row["skills"]})
    def ranked(counts, limit):
        return sorted(counts.items(), key=lambda item: (-item[1], item[0]))[:limit]
    evidence = {"row_count": total, "data_classification": "synthetic"}
    lines = [f"در داده‌های سناریوی مصنوعی بازار کار ایران، {total:,} آگهی در این دامنه وجود دارد."]
    if years:
        evidence["publication_years"] = dict(sorted(years.items()))
        peak = ranked(years, 1)[0][0]
        evidence["peak_year"] = peak
        lines.append("سال انتشار: " + "، ".join(f"{year}: {count:,}" for year, count in sorted(years.items())))
        lines.append(f"بیشترین تعداد در سال {peak} است.")
    if skills:
        top = ranked(skills, 5)
        evidence.update(metric="skill_frequency_ranking", index=IRAN_CE_POSTINGS_ID,
                        limit=5, top_skills=dict(top))
        lines.append("پنج مهارت پرتکرار: " + "، ".join(f"{skill}: {n:,}" for skill, n in top))
    top_pair = leading_skill_pair(pairs)
    if top_pair is not None:
        evidence["top_pair"] = top_pair
        left, right = top_pair["skills"]
        n = top_pair["posting_count"]
        lines.append(f"پرتکرارترین جفت مهارت: {left} + {right} در {n:,} آگهی.")
    return {"answer": "\n".join(lines), "dataset_id": IRAN_CE_POSTINGS_ID,
            "trace_id": "ui-" + uuid4().hex, "evidence": evidence}
