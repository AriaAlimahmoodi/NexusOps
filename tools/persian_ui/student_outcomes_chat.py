"""Persian analyses for the explicitly selected synthetic outcomes pilot."""
from collections import Counter, defaultdict
from datetime import date
import re
from uuid import uuid4

from elasticsearch.helpers import scan

from tools.datasets.student_outcomes import DATASET_ID
from tools.persian_ui.market_chat import _normalize

BSC = "iran_national_computer_engineering_bsc"
DEGREES = {"bachelor": "کارشناسی", "master": "کارشناسی ارشد", "doctoral": "دکتری"}
STATUSES = {"active": "فعال", "graduated": "فارغ‌التحصیل", "withdrawn": "انصراف"}


def _rows(client, *filters):
    query = {"query": {"bool": {"filter": [
        {"term": {"data_classification": "synthetic"}}, *filters,
    ]}}}
    return (hit["_source"] for hit in scan(client, index=DATASET_ID, query=query,
                                            allow_partial_search_results=False))


def _response(lines, evidence):
    return {"answer": "داده‌های پایلوت مصنوعی پیامدهای دانشجویی\n" + "\n".join(lines),
            "dataset_id": DATASET_ID, "trace_id": "ui-" + uuid4().hex,
            "evidence": {"data_classification": "synthetic", **evidence}}


def _status(client, as_of):
    latest = {}
    for row in _rows(client, {"term": {"record_type": "student_status"}},
                     {"range": {"observed_on": {"lte": as_of}}}):
        key = row["person_id"]
        old = latest.get(key)
        if old is None or (row["observed_on"], row["record_id"]) > (old["observed_on"], old["record_id"]):
            latest[key] = row
    groups = defaultdict(Counter)
    for row in latest.values():
        groups[row["degree"]][row["status"]] += 1
    lines = [f"تا {as_of}، {len(latest)} نفر یکتا بر اساس آخرین وضعیت ثبت‌شده:"]
    for degree, statuses in groups.items():
        lines.append(DEGREES[degree] + ": " + "، ".join(
            f"{STATUSES[status]} {statuses[status]}" for status in STATUSES
        ))
    return _response(lines, {"as_of": as_of, "distinct_people": len(latest), "degree_status": groups})


def _feedback(client):
    latest = {}
    for row in _rows(client, {"term": {"record_type": "course_feedback"}},
                     {"term": {"program_id": BSC}}, {"term": {"course_id": "CSE-112"}}):
        key = row["person_id"]
        old = latest.get(key)
        if old is None or (row["observed_on"], row["record_id"]) > (old["observed_on"], old["record_id"]):
            latest[key] = row
    n = len(latest)
    mean = round(sum(row["satisfaction_score"] for row in latest.values()) / n, 4) if n else None
    line = (f"رضایت CSE-112 در برنامهٔ ملی کارشناسی: {mean:.4f} از ۵، با {n} پاسخ‌دهندهٔ یکتا."
            if mean is not None else "برای CSE-112 در برنامهٔ ملی کارشناسی پاسخ ثبت نشده است.")
    return _response([line], {"program_id": BSC, "course_id": "CSE-112",
                              "respondents": n, "mean_satisfaction_1_to_5": mean})


def _employment(client, year):
    groups = {n: Counter(eligible=0, observed=0, employed=0, no_job_observed=0, missing=0)
              for n in (6, 12)}
    seen = set()
    for row in _rows(client, {"term": {"record_type": "graduate_outcome"}},
                     {"range": {"graduated_on": {"gte": year + "-01-01", "lte": year + "-12-31"}}},
                     {"terms": {"horizon_months": [6, 12]}}):
        horizon = row["horizon_months"]
        key = row["person_id"], horizon
        if key in seen:
            raise ValueError("Duplicate follow-up record.")
        seen.add(key)
        counts = groups[horizon]
        counts["eligible"] += 1
        state = row["first_job_state"]
        if state == "missing_follow_up":
            counts["missing"] += 1
        elif state in ("no_job_observed", "job_observed"):
            counts["observed"] += 1
            counts["employed" if state == "job_observed" else "no_job_observed"] += 1
        else:
            raise ValueError("Unknown follow-up state.")
    lines = [f"پیگیری اشتغال فارغ‌التحصیلان سال {year}:"]
    for horizon, counts in groups.items():
        lines.append(f'{horizon} ماه: {counts["eligible"]} واجد شرایط، {counts["observed"]} دارای پیگیری، '
                     f'{counts["employed"]} شاغل، {counts["no_job_observed"]} بدون شغل مشاهده‌شده، '
                     f'{counts["missing"]} بدون دادهٔ پیگیری.')
    lines.append("در شبیه‌سازی، اولین شغلِ مشاهده‌شده تا پیگیری‌های بعدی ادامه دارد.")
    return _response(lines, {"graduation_cohort": year, "employment": groups,
                             "first_job_persistence_assumed": True})


_GREGORIAN_MONTHS_FA = {name: month for month, name in enumerate(
    ("ژانویه", "فوریه", "مارس", "آوریل", "مه", "ژوئن", "ژوئیه", "اوت",
     "سپتامبر", "اکتبر", "نوامبر", "دسامبر"), 1
)}


def _status_date(question):
    iso = re.search(r"\b\d{4}-\d{2}-\d{2}\b", question)
    if iso:
        return date.fromisoformat(iso[0]).isoformat()
    months = "|".join(_GREGORIAN_MONTHS_FA)
    written = re.search(rf"(?<!\d)(\d{{1,2}})\s+({months})\s+(\d{{4}})(?!\d)", question)
    if written:
        day, month, year = written.groups()
        return date(int(year), _GREGORIAN_MONTHS_FA[month], int(day)).isoformat()
    return None


def answer_selected(client, question):
    q = _normalize(question)
    if re.search(r"رضایت|رضایتمندی", q) and re.search(r"\bCSE-112\b", q, re.I):
        return _feedback(client)
    if re.search(r"اشتغال|شغل", q) and re.search(r"فارغ|دانش.{0,3}آموخت|پیگیری", q):
        year = re.search(r"(?<!\d)20\d\d(?!\d)", q)
        if year:
            return _employment(client, year[0])
    if re.search(r"وضعیت|دانشجو", q):
        day = _status_date(q)
        if day:
            return _status(client, day)
    raise ValueError("Specify a status date, CSE-112 satisfaction, or a graduation cohort year.")
