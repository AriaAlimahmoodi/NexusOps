"""Persian analyses for synthetic student and graduate outcomes."""
from collections import Counter, defaultdict
from datetime import date
import re
from uuid import uuid4

from elasticsearch.helpers import scan

from tools.dataset_registry import get_operational_alias
from tools.datasets.student_outcomes import DATASET_ID
from tools.semantic_relationships import CATALOG, entity_key
from tools.persian_ui.market_chat import _normalize

BSC = "iran_national_computer_engineering_bsc"
DEGREES = {"bachelor": "کارشناسی", "master": "کارشناسی ارشد", "doctoral": "دکتری"}
STATUSES = {"active": "فعال", "graduated": "فارغ‌التحصیل", "withdrawn": "انصراف"}


def _rows(client, *filters):
    query = {"query": {"bool": {"filter": [
        {"term": {"data_classification": "synthetic"}}, *filters,
    ]}}}
    return (hit["_source"] for hit in scan(client, index=get_operational_alias(DATASET_ID), query=query,
                                            allow_partial_search_results=False))


def _response(lines, evidence):
    return {"answer": "داده‌های سناریوی مصنوعی وضعیت دانشجویان و فارغ‌التحصیلان\n" + "\n".join(lines),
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


def _feedback(client, course_id, *, program=None):
    resolve_program = program is None and course_id != "CSE-112"
    program = program or BSC
    if resolve_program:
        courses = list(scan(client, index=get_operational_alias(CATALOG), query={
            "query": {"term": {"course_id": course_id}},
            "_source": ["program_id", "course_id"],
        }, allow_partial_search_results=False))
        pairs = {entity_key("program_course", h["_source"]) for h in courses}
        if len(pairs) != 1:
            raise ValueError("No unique national course/program key.")
        program, _ = pairs.pop()
    latest = {}
    for row in _rows(client, {"term": {"record_type": "course_feedback"}},
                     {"term": {"program_id": program}}, {"term": {"course_id": course_id}}):
        key = row["person_id"]
        old = latest.get(key)
        if old is None or (row["observed_on"], row["record_id"]) > (old["observed_on"], old["record_id"]):
            latest[key] = row
    n = len(latest)
    mean = round(sum(row["satisfaction_score"] for row in latest.values()) / n, 4) if n else None
    line = (f"رضایت {course_id} در برنامهٔ ملی: {mean:.4f} از ۵، با {n} پاسخ‌دهندهٔ یکتا."
            if mean is not None else f"برای {course_id} در برنامهٔ ملی هیچ بازخوردی ثبت نشده است.")
    return _response([line], {"program_id": program, "course_id": course_id,
                              "respondents": n, "mean_satisfaction_1_to_5": mean})


def _employment(client, year):
    groups = {n: Counter(eligible=0, observed=0, employed=0, no_job_observed=0, missing=0)
              for n in (6, 12)}
    seen = set()
    graduates = set()
    for row in _rows(client, {"term": {"record_type": "graduate_outcome"}},
                     {"range": {"graduated_on": {"gte": year + "-01-01", "lte": year + "-12-31"}}},
                     {"terms": {"horizon_months": [0, 6, 12]}}):
        horizon = row["horizon_months"]
        key = row["person_id"], horizon
        if key in seen:
            raise ValueError("Duplicate follow-up record.")
        seen.add(key)
        if horizon == 0:
            graduates.add(row["person_id"])
            continue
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
    if any(person not in graduates for person, _ in seen):
        raise ValueError("Follow-up without a matching graduation.")
    lines = [f"پیگیری اشتغال فارغ‌التحصیلان سال {year}:"]
    not_yet_eligible, rates = {}, {}
    for horizon, counts in groups.items():
        pending = len(graduates) - counts["eligible"]
        rate = round(100 * counts["employed"] / counts["observed"], 2) if counts["observed"] else None
        not_yet_eligible[horizon], rates[horizon] = pending, rate
        lines.append(f'{horizon} ماه: {counts["eligible"]} واجد شرایط، {counts["observed"]} دارای پیگیری، '
                     f'{counts["employed"]} شاغل، {counts["no_job_observed"]} بدون شغل مشاهده‌شده، '
                     f'{counts["missing"]} بدون دادهٔ پیگیری، {pending} هنوز واجد شرایط نشده‌اند.')
        lines.append("نرخ اشتغال قابل محاسبه نیست." if rate is None
                     else f"نرخ اشتغال در میان دارای پیگیری: {rate:.2f}٪.")
    lines.append("در شبیه‌سازی، اولین شغلِ مشاهده‌شده تا پیگیری‌های بعدی ادامه دارد.")
    return _response(lines, {"graduation_cohort": year, "employment": groups,
                             "not_yet_eligible": not_yet_eligible,
                             "employment_rate_pct_among_observed": rates,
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


def _parse_question(question):
    q = _normalize(question)
    course = re.search(r"\b(?:CSE-\d{3}|SCI-\d{3}|NCE-MSC-[A-Z_]+-P\d+)\b", q, re.I)
    if course and re.search(r"رضایت|بازخورد|پاسخ‌دهنده", q):
        return _feedback, course[0].upper()
    if re.search(r"اشتغال|شغل", q) and re.search(r"فارغ|دانش.{0,3}آموخت|پیگیری", q):
        year = re.search(r"(?<!\d)20\d\d(?!\d)", q)
        if year:
            return _employment, year[0]
    if re.search(r"وضعیت|دانشجو", q):
        day = _status_date(q)
        if day:
            return _status, day
    return None


def select_outcomes(question):
    selection = _parse_question(question)
    if selection is None:
        return False
    handler, _ = selection
    return handler is not _status or bool(re.search(r"دانشجو|تحصیل|مقطع", _normalize(question)))


def answer_selected(client, question):
    selection = _parse_question(question)
    if selection is None:
        raise ValueError("Specify a status date, course satisfaction, or a graduation cohort year.")
    handler, argument = selection
    return handler(client, argument)
