"""Bounded recovery for explicit, single-goal market questions.

Only complete, unambiguous forms are accepted. Values are still grounded and
executed by the normal registered contract. Other requests use the model path.
"""
import re

from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID

_SKILL = r"[A-Za-z][A-Za-z0-9+#.-]{0,39}"
_YEAR = r"(?:19|20)[0-9۰-۹٠-٩]{2}|[۱۲١٢][۹٩۰٠][0-9۰-۹٠-٩]{2}"
_NUMBERS = {"سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "هفت": 7,
            "هشت": 8, "نه": 9, "ده": 10}
_END = r"[\s؟?!.]*"
_POSTINGS = r"آگهی(?:‌?های?)?(?:\s+مصنوعی)?"


def literal_skill_comparison(text):
    """Resolve two explicit skill frequencies through ordinary bounded counts."""
    match = re.fullmatch(
        rf"تفاوت\s+فراوانی\s+(?P<a>{_SKILL})\s+و\s+(?P<b>{_SKILL})\s+(?:را\s+)?"
        rf"در\s+داده[ٔ‌\s]*ی?\s*مصنوعی\s+توضیح\s+بده{_END}", text.strip(), re.I)
    if not match or match["a"].casefold() == match["b"].casefold():
        return None
    return [{"operation": "count", "dataset": IRAN_CE_POSTINGS_ID, "scope": "operational",
             "goal_span": text, "filters": [{"field": "skills", "operator": "eq",
                 "value": skill, "evidence": skill}]} for skill in (match["a"], match["b"])]


def literal_market_course_coverage(text):
    """Resolve an explicit posting count plus documented course coverage."""
    match = re.fullmatch(
        rf"چند\s+{_POSTINGS}\s+(?P<skill>{_SKILL})\s+را\s+ذکر\s+کرده[‌\s]*اند\s+و\s+"
        rf"چند\s+درس\s+برای\s+آن\s+شاهد\s+مستند\s+دارند{_END}", text.strip(), re.I)
    if not match:
        return None
    skill = match["skill"]
    common = {"scope": "operational", "goal_span": text}
    return [dict(common, operation="count", dataset=IRAN_CE_POSTINGS_ID,
                 filters=[{"field": "skills", "operator": "eq", "value": skill, "evidence": skill}]),
            dict(common, operation="metric", dataset="course_skill_evidence", metric="documented_course_coverage",
                 filters=[{"field": "skill_id", "operator": "eq", "value": skill, "evidence": skill}])]


def is_all_skill_ranking(text):
    """Recognize an explicit unfiltered ranking with no requested top-N."""
    normalized = text.translate(str.maketrans("يك", "یک")).replace("\u200c", " ").strip()
    return bool(re.fullmatch(
        r"مهارت\s*ها\s+را\s+بر\s+اساس\s+تعداد\s+آگهی(?:\s*های)?\s+"
        r"ذکر\s*کننده[ٔۀ\sی]*\s+آن\s*ها\s+رتبه\s*بندی\s+کن[\s؟?!.]*",
        normalized))


def literal_market_goal(text):
    """Return a contract-shaped goal only for a fully matched literal request."""
    original = text.strip()
    if re.fullmatch(
        rf"(?:تعداد\s+(?:کل\s+)?{_POSTINGS}\s+(?:بازار\s+کار\s+ایران\s+)?چند\s+است|"
        rf"چند\s+{_POSTINGS}\s+(?:در\s+بازار\s+کار\s+ایران\s+)?وجود\s+دارد){_END}", original, re.I
    ) and "مصنوعی" in original:
        return {"operation": "count", "dataset": IRAN_CE_POSTINGS_ID, "scope": "operational",
                "classification": "synthetic", "goal_span": original}
    if re.fullmatch(r"کدام\s+دو\s+مهارت\s+بیشتر\s+از\s+سایر\s+جفت[‌\s]*ها\s+در\s+یک\s+آگهی\s+با\s+هم\s+دیده\s+می[‌\s]*شوند[\s؟?!.]*", original):
        return {"operation": "metric", "dataset": IRAN_CE_POSTINGS_ID, "scope": "operational",
                "goal_span": original, "metric": "top_pair"}
    year_metric = None
    if re.fullmatch(r"در\s+کدام\s+سال\s+بیشترین\s+تعداد\s+آگهی\s+ثبت\s+شده[\s‌]*است[\s؟?!.]*", original):
        year_metric = "peak_year"
    elif re.fullmatch(r"تعداد\s+آگهی[\s‌]*ها\s+به\s+تفکیک\s+سال\s+انتشار\s+چقدر\s+است[\s؟?!.]*", original):
        year_metric = "publication_years"
    if year_metric:
        return {"operation": "metric", "dataset": IRAN_CE_POSTINGS_ID, "scope": "operational",
                "goal_span": original, "metric": year_metric}
    if is_all_skill_ranking(original):
        # The reader enforces its bounded composite-page limit and reports
        # incompleteness if the full ranking exceeds it.
        return {"operation": "rank", "dataset": IRAN_CE_POSTINGS_ID, "scope": "operational",
                "goal_span": original, "keys": ["skills"], "rank_by": "document_count",
                "limit": 500}
    english_rank = re.fullmatch(
        r"rank\s+(?:the\s+)?top\s+(?P<limit>[0-9]+|five|ten)\s+skills\s+by\s+posting\s+count[.!?]?",
        original, re.I)
    if english_rank:
        span = english_rank["limit"]
        limit = {"five": 5, "ten": 10}.get(span.casefold())
        limit = limit if limit is not None else int(span)
        if 1 <= limit <= 500:
            return {"operation": "rank", "dataset": IRAN_CE_POSTINGS_ID, "scope": "operational",
                    "goal_span": original, "keys": ["skills"], "rank_by": "document_count",
                    "limit": limit, "limit_span": span}
    body = original
    year = None
    prefix = re.match(rf"در\s+سال\s+(?P<year>{_YEAR})\s+", body, re.I)
    suffix = re.search(rf"\s+در\s+سال\s+(?P<year>{_YEAR}){_END}$", body, re.I)
    if prefix and suffix:
        return None
    if prefix:
        year, body = prefix["year"], body[prefix.end():]
    elif suffix:
        year, body = suffix["year"], body[:suffix.start()]

    skill = None
    operation = "count"
    metric = None
    count_patterns = (
        rf"چند\s+{_POSTINGS}\s+دارای\s+مهارت\s+(?P<skill>{_SKILL})\s+(?:هستند|بوده(?:‌|\s*)است|بودند){_END}",
        rf"چند\s+{_POSTINGS}\s+دارای\s+(?P<skill>{_SKILL})\s+منتشر\s+شده(?:‌|\s*)است{_END}",
        rf"چند\s+{_POSTINGS}\s+(?:مهارت\s+)?(?P<skill>{_SKILL})\s+را\s+ذکر\s+کرده(?:‌|\s*)اند{_END}",
        rf"چند\s+{_POSTINGS}\s+به\s+مهارت\s+(?P<skill>{_SKILL})\s+نیاز\s+دارند{_END}",
        rf"(?:how\s+many)\s+(?:synthetic\s+)?(?:job\s+)?postings?\s+(?:mention|list|require)\s+(?P<skill>{_SKILL}){_END}",
    )
    match = next((m for pattern in count_patterns if (m := re.fullmatch(pattern, body, re.I))), None)
    if match:
        skill = match["skill"]
    else:
        recorded_share = re.fullmatch(
            rf"سهم\s+(?P<skill>{_SKILL})\s+از\s+آگهی(?:‌|\s*)هایی\s+که\s+مهارت\s+"
            rf"ثبت(?:‌|\s*)شده\s+دارند\s+چقدر\s+است{_END}", body, re.I)
        share = re.fullmatch(rf"سهم\s+(?:{_POSTINGS}\s+دارای\s+(?:مهارت\s+)?)?(?P<skill>{_SKILL})"
                             rf"\s+از\s+کل\s+{_POSTINGS}\s+چقدر\s+است{_END}", body, re.I)
        if recorded_share:
            skill, operation, metric = recorded_share["skill"], "metric", "recorded_share"
        elif share:
            skill, operation, metric = share["skill"], "metric", "demand_share"
        else:
            demand_rank = re.fullmatch(
                rf"(?P<limit>[0-9۰-۹٠-٩]+|{'|'.join(_NUMBERS)})\s+مهارت\s+با\s+بیشترین\s+تقاضا\s+"
                rf"کدام(?:‌|\s*)اند{_END}", body, re.I)
            field_rank = re.fullmatch(
                rf"(?P<limit>[0-9۰-۹٠-٩]+|{'|'.join(_NUMBERS)})\s+"
                rf"(?P<field>حوزه[ٔ‌\s]*شغلی)\s+برتر\s+را\s+"
                rf"بر\s+اساس\s+تعداد\s+آگهی\s+نشان\s+بده{_END}", body, re.I)
            chart_rank = re.fullmatch(
                rf"(?P<limit>[0-9۰-۹٠-٩]+|{'|'.join(_NUMBERS)})\s+مهارت\s+"
                rf"دارای\s+بیشترین\s+فراوانی\s+را\s+همراه\s+نمودار\s+نشان\s+بده{_END}",
                body, re.I)
            if not year and (demand_rank or field_rank or chart_rank):
                chosen = demand_rank or field_rank or chart_rank
                assert chosen is not None
                span = chosen["limit"]
                digits = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
                limit = _NUMBERS.get(span) or int(span.translate(digits))
                if 1 <= limit <= 500:
                    return {"operation": "rank", "dataset": IRAN_CE_POSTINGS_ID, "scope": "operational",
                            "goal_span": original, "keys": ["skills" if demand_rank or chart_rank else "job_field"],
                            "rank_by": "document_count", "limit": limit, "limit_span": span}
                return None
            rank = re.fullmatch(
                rf"(?P<limit>[0-9۰-۹٠-٩]+|{'|'.join(_NUMBERS)})\s+"
                rf"(?P<field>مهارت|حوزه(?:‌|\s*)شغلی)(?:‌های|های)?\s+"
                rf"(?:پرتکرار|برتر)(?:\s+در\s+آگهی(?:‌های|های)?\s+مصنوعی)?"
                rf"(?:\s+را\s+رتبه(?:‌|\s*)بندی\s+کن|\s+کدام(?:‌|\s*)اند)?{_END}", body, re.I)
            if not rank or year:
                return None
            span = rank["limit"]
            digits = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
            limit = _NUMBERS.get(span) or int(span.translate(digits))
            if not 1 <= limit <= 500:
                return None
            field = "skills" if rank["field"].startswith("مهارت") else "job_field"
            return {"operation": "rank", "dataset": IRAN_CE_POSTINGS_ID, "scope": "operational",
                    "goal_span": original, "keys": [field], "rank_by": "document_count",
                    "limit": limit, "limit_span": span}
    goal = {"operation": operation, "dataset": IRAN_CE_POSTINGS_ID, "scope": "operational",
            "goal_span": original, "filters": [{"field": "skills", "operator": "eq",
                                                "value": skill, "evidence": skill}]}
    if metric:
        goal["metric"] = metric
    if year:
        goal.update(date_field="published_at", date_span=year)
    return goal
