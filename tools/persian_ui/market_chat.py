"""Source selection and measured summaries for the Persian market chat."""
from collections import Counter
from itertools import combinations
import re
import unicodedata
from uuid import uuid4

from elasticsearch.helpers import scan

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


def answer_scenario(client, question):
    q = _normalize(question)
    yearly = bool(re.search(r"هر سال|سالانه|به تفکیک سال|کدام سال", q))
    pair_requested = bool(re.search(r"جفت|هم.{0,3}رخداد|هم.{0,3}وقوع", q))
    top_requested = bool(re.search(r"پرتکرار|پرتقاضا|بیشترین.{0,8}مهارت", q))
    conditions = [{"term": {"data_classification": "synthetic"}}]
    if "امنیت سایبری" in q:
        conditions.append({"term": {"job_field": "امنیت سایبری"}})
    years_in_question = re.findall(r"(?<!\d)20\d{2}(?!\d)", q)
    if yearly and len(years_in_question) == 2:
        first, last = sorted(years_in_question)
        conditions.append({"range": {"published_at": {"gte": first + "-01-01",
                                                       "lte": last + "-12-31"}}})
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
            skill_set = {canonical(skill) for skill in row["skills"]}
            if pair_requested:
                pairs.update(combinations(sorted(skill_set), 2))
            else:
                skills.update(skill_set)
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
        evidence["top_skills"] = dict(top)
        lines.append("پنج مهارت پرتکرار: " + "، ".join(f"{skill}: {n:,}" for skill, n in top))
    if pairs:
        (left, right), n = ranked(pairs, 1)[0]
        evidence["top_pair"] = {"skills": [left, right], "posting_count": n}
        lines.append(f"پرتکرارترین جفت مهارت: {left} + {right} در {n:,} آگهی.")
    return {"answer": "\n".join(lines), "dataset_id": IRAN_CE_POSTINGS_ID,
            "trace_id": "ui-" + uuid4().hex, "evidence": evidence}
