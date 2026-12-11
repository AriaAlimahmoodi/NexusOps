"""Publication-month and documented curriculum metrics for operational chat."""
import re
from collections import Counter
from datetime import date

from elasticsearch.helpers import scan
from tools.computational_engine.course_alignment import evaluate
from tools.computational_engine.monthly_demand import monthly_demand
from tools.computational_engine.operational_curriculum_coverage import CATALOG, national_mandatory_coverage
from tools.computational_engine.service import compute, DEFINITIONS, now
from tools.computational_engine.skill_comparison import _curriculum
from tools.computational_engine.skill_ids import ALIASES, canonical
from tools.dataset_registry import get_dataset_index
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
from tools.persian_ui.market_chat import JOBVISION, OTHER_SOURCE, _normalize

def trend_report(client, skill, dates, question):
    from datetime import date
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

    index = get_dataset_index(IRAN_CE_POSTINGS_ID, "synthetic")
    scope = {"source": IRAN_CE_POSTINGS_ID, "time_basis": "published_at",
             "classification": "synthetic"}
    query = {"term": {"data_classification": "synthetic"}}
    filters = {}
    for m in dates:
        day = date.fromisoformat(m + "-01")
        end = date(day.year + (day.month == 12), day.month % 12 + 1, 1)
        filters[m] = {"range": {"published_at": {"gte": day.isoformat(), "lt": end.isoformat()}}}
    response = client.search(index=index, size=0, allow_partial_search_results=False,
        query=query,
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
                scope={**scope, "index": index, "country": "Iran"})


def operational_report(client, question):
    """Compare exact national course evidence with the synthetic posting scenario."""
    from elasticsearch.helpers import scan
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

    catalog = get_dataset_index("national_curriculum_catalog", "real")
    evidence = get_dataset_index("course_skill_evidence", "real")
    market = get_dataset_index(IRAN_CE_POSTINGS_ID, "synthetic")
    course_ids = re.findall(r"\b(?:CSE-\d+|SCI-\d+|NCE-MSC-[A-Z_]+-P\d+)\b", question.upper())
    filters = [{"term": {"record_type": "course_membership"}}]
    if course_ids:
        filters.append({"terms": {"course_id": sorted(set(course_ids))}})

    def read(index, filters, fields):
        return (hit["_source"] for hit in scan(
            client, index=index,
            query={"query": {"bool": {"filter": filters}}, "_source": fields},
            allow_partial_search_results=False,
        ))

    courses = list(read(catalog, filters, [
        "program_id", "course_id", "course_name", "major", "collection_batch",
    ]))
    if not courses:
        return {"status": "unavailable", "limitation": "No matching national course identity."}
    identities = {(r["program_id"], r["course_id"]) for r in courses}
    if len(identities) != len(courses):
        raise ValueError("Duplicate national program/course identity.")
    witnesses = (
        row for row in read(evidence, [
            {"term": {"review_status": "approved"}},
            {"terms": {"course_id": sorted({key[1] for key in identities})}},
        ], ["program_id", "course_id", "term", "term_status", "skill_id",
            "source_phrase", "review_status", "source_document", "source_page"])
        if (row["program_id"], row["course_id"]) in identities
    )
    postings = read(market, [{"term": {"data_classification": "synthetic"}}],
                    ["collection_batch", "skills", "posting_title", "job_field", "source"])
    return {
        "computation_id": "gap_priority", "metric_version": "2.6.0",
        "metric_id": "documented_skill_alignment_shortfall",
        "course_index": catalog, "evidence_index": evidence, "market_index": market,
        "market_classification": "synthetic", "courses": evaluate(courses, postings, statements=witnesses),
    }

def _report(answer, dataset, **evidence):
    return {"answer": answer, "dataset_id": dataset, "evidence": evidence}


PUBLICATION_MONTHS = (
    "ژانویه", "فوریه", "مارس", "آوریل", "مه", "ژوئن",
    "ژوئیه", "اوت", "سپتامبر", "اکتبر", "نوامبر", "دسامبر",
)
NAMED_MONTH = "|".join(PUBLICATION_MONTHS)
MONTH_TOKEN = re.compile(
    rf"(?<!\w)(?:(?P<iso>\d{{4}}-(?:0[1-9]|1[0-2]))|"
    rf"(?P<month>{NAMED_MONTH})(?:[ٔ‌]*\s+(?P<year>\d{{4}}))?)(?!\w)"
)
SKILL_LABEL = r"[A-Za-z][A-Za-z0-9+#._/-]*(?: +[A-Za-z][A-Za-z0-9+#._/-]*)*"


def _monthly_scope(question):
    label = re.search(
        rf"(?:مهارت|\bskill)\s*[:«]?\s*(?P<skill>{SKILL_LABEL})(?=[»\s؟?,]|$)"
        rf"|امتیاز\s+تقاضا(?:ی|ي)?(?:\s+ماهانه[ٔی‌]*)?\s+"
        rf"(?P<direct>{SKILL_LABEL})(?=[»\s؟?,]|$)",
        question, re.I,
    )
    skill = None
    if label:
        skill = canonical((label["skill"] or label["direct"]).rstrip("."))
    else:
        aliases = {
            canonical(alias) for alias in ALIASES
            if re.search(r"[\u0600-\u06ff]", alias)
            and re.search(r"(?<!\w)" + re.escape(alias) + r"(?!\w)", question)
        }
        if len(aliases) == 1:
            skill = aliases.pop()
    tokens = list(MONTH_TOKEN.finditer(question))
    years = re.findall(r"\b\d{4}\b", question) if not tokens else []
    if tokens:
        # A single explicit year also scopes a coordinated pair such as ژانویه و فوریهٔ ۲۰۲۳.
        supplied = {m["year"] or m["iso"][:4] for m in tokens if m["year"] or m["iso"]}
        shared = next(iter(supplied)) if len(supplied) == 1 else None
        months = []
        for token in tokens:
            if token["iso"]:
                months.append(token["iso"])
            elif year := token["year"] or shared:
                months.append(f"{year}-{PUBLICATION_MONTHS.index(token['month']) + 1:02d}")
            else:
                return skill, []
    elif 1 <= len(years) <= 2:
        months = [years[0] + "-01", years[-1] + "-12"]
    elif not years and re.search(r"کل سناریو|تمام سناریو|full scenario", question, re.I):
        months = ["2020-01", "2025-12"]
    else:
        months = []
    return skill, months


def answer_monthly_demand(client, question):
    q = _normalize(question)
    if not re.search(r"امتیاز\s+تقاضا|\b(?:average[ _])?demand[ _]score\b", q, re.I):
        return None
    if JOBVISION.search(q) or OTHER_SOURCE.search(q) or re.search(r"\blabor_market\b", q, re.I):
        return None
    skill, months = _monthly_scope(q)
    if not skill or not 1 <= len(months) <= 2 or months[0] > months[-1]:
        return {"status": "invalid_scope", **_report(
            "برای امتیاز تقاضا، مهارت و بازهٔ ماه انتشار را مشخص کنید.",
            IRAN_CE_POSTINGS_ID, status="invalid_scope", skill_id=skill, parsed_months=months,
        )}
    report = monthly_demand(client, skill, *(date.fromisoformat(m + "-01") for m in (months[0], months[-1])))
    average = report["average_demand_score"]
    display = f"{average:.2f}٪" if average is not None else "قابل محاسبه نیست"
    lines = [
        f"سناریوی مصنوعی بازار، {report['skill_id']}، ماه انتشار {months[0]} تا {months[-1]}.",
        f"میانگین امتیاز تقاضا: {display} ({report['computable_months']} ماه قابل محاسبه).",
        f"فراوانی در کل دوره: {report['frequency']:,} آگهی یکتا.",
    ]
    for row in report["months"]:
        score = row["demand_score"]
        value = f"{score:.2f}٪" if score is not None else "قابل محاسبه نیست"
        lines.append(f"{row['month']}: {value} ({row['numerator']}/{row['denominator']})")
    return _report("\n".join(lines), IRAN_CE_POSTINGS_ID, metric="average_demand_score", **report)


def answer_metric(client, question):
    q = _normalize(question)
    if re.search(r"پوشش.*(?:الزامی|اجباری)|mandatory_(?:course|credit)_coverage", q, re.I):
        labels = re.findall(r"(?<![\w-])[A-Za-z][A-Za-z0-9_+#.-]*", q)
        excluded = {"mandatory_course_coverage", "mandatory_credit_coverage", "bachelor", "master", "doctoral"}
        skills = {canonical(label) for label in labels
                  if label.casefold() not in excluded and not label.startswith("iran_national_")}
        report = national_mandatory_coverage(client, q, next(iter(skills)) if len(skills) == 1 else None)
        messages = {
            "unresolved_program_or_track": "برای محاسبه، یک مقطع و در صورت نیاز یک گرایش را مشخص کنید.",
            "unverified_required_course_inventory": "فهرست دقیق درس‌های الزامی برای این برنامه احراز نشد.",
            "unknown_required_course_evidence": "وضعیت شواهد مهارتی برخی درس‌های الزامی مشخص نیست.",
            "skill_not_in_reviewed_vocabulary": "مهارت درخواست‌شده در واژگان بازبینی‌شده احراز نشد.",
            "missing_required_course_credits": "تعداد واحد بعضی درس‌های الزامی ثبت نشده است.",
        }
        inventory_messages = {
            "bsc_required_selection_not_specified": "جدول ۴ برنامهٔ ملی انتخاب ۷ درس از ۱۴ گزینه را الزامی می‌داند. فهرست درس‌های منتخب احراز نشده است.",
            "advisor_selected_courses_no_fixed_catalog": "برنامهٔ دکتری فهرست ثابت ندارد و درس‌ها با نظر استاد راهنما انتخاب می‌شوند.",
            "track_course_selection_not_specified": "جدول گرایش گزینه‌های مجاز را دارد، اما درس‌های الزامیِ منتخب مشخص نشده‌اند.",
            "no_verified_complete_required_course_list": "فهرست کامل و تأییدشدهٔ درس‌های الزامی در داده‌های فعلی موجود نیست.",
        }
        if report.get("inventory_issue") in inventory_messages:
            messages["unverified_required_course_inventory"] = inventory_messages[report["inventory_issue"]]
        lines = []
        for name, title in (("mandatory_course_coverage", "پوشش درس‌های الزامی"),
                            ("mandatory_credit_coverage", "پوشش واحدهای الزامی")):
            item = report["indicators"][name]
            value = item["result"]
            detail = (f"{value:.2f}٪ ({item['numerator']:g}/{item['denominator']:g})" if value is not None
                      else messages.get(item["limitation"], "شواهد کافی برای محاسبه وجود ندارد."))
            lines.append(f"{title} — {detail}")
        return _report("\n".join(lines), CATALOG, metric="mandatory_curriculum_coverage", **report)
    result = answer_monthly_demand(client, question)
    if result is not None:
        return result
    trend = re.search(r"رشد|تغییر سهم", q)
    frequency_share = "سهم فراوانی" in q and "رخداد" in q
    coverage = "پوشش مستند" in q
    gap = "شکاف مستند" in q
    alignment = bool(re.search(r"همسویی محتوای مستند|هم‌ترازی محتوای مستند", q))
    if not any((trend, frequency_share, coverage, gap, alignment)):
        return None

    if alignment:
        if not re.search(r"\b(?:CSE|SCI)-\d+\b", q, re.I):
            raise ValueError("A course identifier is required for documented alignment.")
        report = operational_report(client, q)
        rows = report.get("courses", [])
        if len(rows) != 1:
            raise ValueError("A unique national program-course and market batch are required.")
        row = rows[0]
        metric = row["content_alignment"]
        value = metric["result"]
        return _report(
            f"هم‌ترازی محتوای مستند {row['course_id']} با سناریوی مصنوعی: {value:g}٪." if value is not None
            else "شواهد کافی برای محاسبهٔ هم‌ترازی محتوای مستند وجود ندارد.",
            IRAN_CE_POSTINGS_ID, metric="documented_content_alignment", content_alignment=value,
            numerator=metric["numerator"], denominator=metric["denominator"], program_id=row["program_id"],
            course_id=row["course_id"], sources=[report["course_index"], report["evidence_index"], report["market_index"]],
        )

    label = re.search(r"(?<![\w-])[A-Za-z][A-Za-z0-9+#.-]*", q)
    skill = canonical(label[0]) if label else "digital_design" if "طراحی دیجیتال" in q else None
    if not skill:
        raise ValueError("A verified canonical skill is required.")
    if trend:
        months = re.findall(r"(?<!\d)20\d{2}-(?:0[1-9]|1[0-2])(?!\d)", q)
        if len(months) != 2 or months[0] >= months[1]:
            raise ValueError("Two increasing publication months are required.")
        report = trend_report(client, skill, months, q)
        growth = report["growth"]
        percent = growth["percent"]
        return _report(
            f"رشد نسبی سهم {skill} بر اساس ماه انتشار در سناریوی مصنوعی: {percent:.2f}٪." if percent is not None
            else "رشد سهم در این دو ماه انتشار قابل محاسبه نیست.",
            IRAN_CE_POSTINGS_ID, metric="demand_growth", **growth, skill_id=skill,
            time_basis="published_at", months=report["months"], index=report["scope"]["index"],
        )

    national = _curriculum(client, skill) if coverage or gap else {}
    if coverage and not gap:
        return _report(f"پوشش مستند {skill}: {national['matching_count']} از {national['total_count']} درس ملی.",
                       national["catalog_index"], metric="documented_course_coverage", **national)
    index = get_dataset_index(IRAN_CE_POSTINGS_ID, "synthetic")
    frequencies = Counter()
    for hit in scan(client, index=index,
                    query={"query": {"term": {"data_classification": "synthetic"}}, "_source": ["skills"]},
                    allow_partial_search_results=False):
        frequencies.update({canonical(label) for label in hit["_source"]["skills"]})
    denominator = sum(frequencies.values())
    if not denominator:
        raise ValueError("No recorded skill occurrences in the synthetic market scope.")
    share = 100 * frequencies[skill] / denominator
    details = dict(skill_id=skill, numerator=frequencies[skill], denominator=denominator,
                   market_frequency_share_pct=round(share, 4), index=index, data_classification="synthetic")
    if gap:
        course_share = 100 * national["matching_count"] / national["total_count"]
        value = round(share - course_share, 4)
        return _report(f"شکاف مستند {skill} در سناریوی بازار و برنامهٔ ملی: {value:.4f} واحد درصد.",
                       index, metric="documented_market_curriculum_gap", market_gap_percentage_points=value,
                       national=national, **details)
    return _report(f"سهم {skill} از رخدادهای مهارت در سناریوی مصنوعی: {share:.4f}٪.",
                   index, metric="market_frequency_share", **details)

