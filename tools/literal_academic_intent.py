"""Narrow literal course lookups; all data still goes through the V1 contracts."""
import re

from tools.semantic_relationships import CATALOG


def literal_documented_ranking(text):
    """Recognize an explicit documented alignment ranking over national courses."""
    match = re.fullmatch(
        r"(?P<limit>سه|چهار|پنج|شش|هفت|هشت|نه|ده|[0-9۰-۹٠-٩]+)\s+درس\s+با\s+بیشترین\s+"
        r"(?:هم[‌\s]*ترازی\s+مستند\s+با\s+بازار\s+کار\s+ایران|"
        r"شاخص\s+هم[‌\s]*ترازی\s+مستند\s+با\s+مهارت[‌\s]*های\s+بازار)"
        r"\s+کدام[‌\s]*اند[\s؟?!.]*", text.strip())
    if not match:
        return None
    words = {"سه": 3, "چهار": 4, "پنج": 5, "شش": 6, "هفت": 7, "هشت": 8, "نه": 9, "ده": 10}
    digits = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    span = match["limit"]
    limit = words.get(span) or int(span.translate(digits))
    if not 1 <= limit <= 50:
        return None
    return {"operation": "metric", "dataset": CATALOG, "scope": "operational", "goal_span": text,
            "metric": "documented_content_alignment_ranking", "limit": limit, "limit_span": span}


def literal_gap_ranking(text):
    """Resolve an unfiltered comparison of market frequency and course coverage."""
    patterns = (
        r"شکاف\s+مستند\s+میان\s+فراوانی\s+بازار\s+و\s+پوشش\s+درسی\s+مهارت[‌\s]*ها\s+چقدر\s+است",
        r"کدام\s+مهارت[‌\s]*ها\s+در\s+داده[ٔ‌\s]*ی?\s*بازار\s+فراوان[‌\s]*اند\s+و\s+در\s+شواهد\s+درسی\s+پوشش\s+مستند\s+کمتری\s+دارند",
    )
    if not any(re.fullmatch(pattern + r"[\s؟?!.]*", text.strip()) for pattern in patterns):
        return None
    from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
    return {"operation": "metric", "dataset": IRAN_CE_POSTINGS_ID, "scope": "operational",
            "goal_span": text, "metric": "documented_market_curriculum_gap_ranking"}


def literal_course_goal(text):
    """Resolve explicit course metadata or a topic in a named course."""
    if re.fullmatch(
        r"(?:آیا\s+منبع\s+درباره[ٔ‌\s]*ی?\s+احتساب\s+(?P<topic>سمینار)\s+پاسخ\s+قطعی\s+می[‌\s]*دهد|"
        r"(?:آیا\s+)?در\s+منابع\s+ثبت[‌\s]*شده\s+درباره[ٔ‌\s]*ی?\s+احتساب\s+(?P<topic2>سمینار)\s+"
        r"در\s+مجموع\s+واحدها\s+ابهام\s+وجود\s+دارد)[\s؟?!.]*", text.strip(), re.I):
        return {"operation": "retrieve", "dataset": "national_curriculum_program_rules",
                "scope": "operational", "goal_span": text, "query": "سمینار"}
    identifier = r"(?P<course>CSE-[0-9]{3,})"
    end = r"[\s؟?!.]*"
    match = re.fullmatch(rf"(?:please\s+)?retrieve\s+evidence\s+for\s+course\s+{identifier}"
                         rf"\s+and\s+cite\s+the\s+source{end}", text.strip(), re.I)
    if match:
        course = match["course"].upper()
        return {"operation": "retrieve", "dataset": "course_skill_evidence", "scope": "operational",
                "goal_span": text, "query": match["course"],
                "filters": [{"field": "course_id", "operator": "eq", "value": course,
                             "evidence": match["course"]}]}
    patterns = (
        (rf"درس\s+{identifier}\s+چند\s+واحد\s+دارد{end}", "credits"),
        (rf"نام\s+کامل\s+درس\s+{identifier}\s+چیست{end}", "course_name_fa"),
        (rf"منبع\s+ادعای\s+مربوط\s+به\s+تعداد\s+واحدهای\s+{identifier}\s+چیست{end}", "credits"),
    )
    for pattern, field in patterns:
        match = re.fullmatch(pattern, text.strip(), re.I)
        if match:
            course = match["course"]
            return {"operation": "select", "dataset": CATALOG, "scope": "operational",
                    "goal_span": text, "fields": ["course_id", "program_id", field,
                        "source_document", "syllabus_source_pages"],
                    "filters": [{"field": "course_id", "operator": "eq",
                                 "value": course, "evidence": course}]}
    match = re.fullmatch(
        rf"(?:شواهد\s+(?P<topic>[A-Za-z][A-Za-z0-9+#.-]{{0,39}})\s+در\s+(?:درس\s+)?{identifier}"
        rf"\s+چه\s+چیزی\s+را\s+نشان\s+می(?:‌|\s*)دهند|"
        rf"چه\s+شواهدی\s+درباره[ٔ‌\s]*ی?\s+(?P<topic2>[A-Za-z][A-Za-z0-9+#.-]{{0,39}})"
        rf"\s+در\s+درس\s+(?P<course2>CSE-[0-9]{{3,}})\s+وجود\s+دارد){end}", text.strip(), re.I)
    if match:
        topic, course = match["topic"] or match["topic2"], match["course"] or match["course2"]
        return {"operation": "retrieve", "dataset": "course_skill_evidence", "scope": "operational",
                "goal_span": text, "query": topic,
                "filters": [{"field": "course_id", "operator": "eq", "value": course, "evidence": course}]}
    return None


def literal_coverage_goal(text):
    """Use the registered course-coverage metric for an explicit skill."""
    end = r"[\s؟?!.]*"
    patterns = (
        rf"برای\s+مهارت\s+(?P<skill>[A-Za-z][A-Za-z0-9+#.-]{{0,39}})\s+"
        rf"چند\s+درس\s+دارای\s+شاهد\s+مستند\s+وجود\s+دارد{end}",
        rf"پوشش\s+مستند\s+مهارت\s+(?P<skill>[A-Za-z][A-Za-z0-9+#.-]{{0,39}})"
        rf"\s+در\s+برنامه[ٔ‌\s]*ی?\s+درسی\s+چقدر\s+است{end}",
    )
    match = next((m for pattern in patterns if (m := re.fullmatch(pattern, text.strip(), re.I))), None)
    if not match:
        return None
    skill = match["skill"]
    return {"operation": "metric", "dataset": "course_skill_evidence", "scope": "operational",
            "goal_span": text, "metric": "documented_course_coverage",
            "filters": [{"field": "skill_id", "operator": "eq", "value": skill, "evidence": skill}]}
