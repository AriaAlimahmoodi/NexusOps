"""Read-only answers grounded in the national education aliases."""
import re
from uuid import uuid4

from elasticsearch.helpers import scan

from tools.computational_engine.skill_ids import ALIASES, canonical
from tools.datasets.job_postings import IRAN_CE_POSTINGS_ID
from tools.persian_ui.market_chat import JOBVISION, OTHER_SOURCE, _normalize

CATALOG = "curriculum_catalog_national_real"
RULES = "curriculum_program_rules_national_real"
WITNESSES = "course_skill_evidence_real"
_EXPLICIT = re.compile(r"دانشگاه|تهران|شریف|فردوسی|مصنوعی|\b(?:tehran|sharif|synthetic|train)\b", re.I)
_EDUCATION = re.compile(r"درس|دروس|سرفصل|برنامه.{0,6}درسی|دکتری|کارشناسی|ارشد")
_COURSE_CODE = re.compile(r"\b(?:CSE|SCI)-\d{3}\b", re.I)
_SKILL_LOOKUP = re.compile(r"^(.+?)\s+در\s+کدام\s+درس", re.I)


def select_education(question):
    q = _normalize(question)
    return bool(_EDUCATION.search(q) and not _EXPLICIT.search(q)
                and not JOBVISION.search(q) and not OTHER_SOURCE.search(q))


def _text(value):
    return " ".join(re.sub(r"[\s‌]+", " ", _normalize(value)).casefold().split())


def _rows(client, index, query=None, fields=None):
    body = {"query": query or {"match_all": {}}}
    if fields is not None:
        body["_source"] = fields
    return (h["_source"] for h in scan(client, index=index, query=body,
                                      allow_partial_search_results=False))


def _pair(row):
    return row["program_id"], row["course_id"]


def _pair_query(keys):
    return {"bool": {"should": [
        {"bool": {"filter": [{"term": {"program_id": p}}, {"term": {"course_id": c}}]}}
        for p, c in sorted(keys)
    ], "minimum_should_match": 1}}


def _cite(row, page_field="syllabus_source_pages"):
    pages = row.get(page_field)
    pages = pages if isinstance(pages, list) else (
        list(range(row["pdf_page_start"], row["pdf_page_end"] + 1))
        if row.get("pdf_page_start") is not None else []
    )
    return row["source_document"] + ("، ص. " + "–".join(map(str, pages)) if pages else "")


def _response(lines, sources, evidence):
    return {"answer": "\n".join(lines), "dataset_id": sources[0],
            "sources": sources, "trace_id": "ui-" + uuid4().hex, "evidence": evidence}


def _rules(client, degree):
    rules = list(_rows(client, RULES, {"term": {"degree_level": degree}}))
    lines = ["قواعد برنامهٔ ملی مهندسی و علم کامپیوتر"]
    for row in rules:
        rule = row.get("course_selection_rule") or ""
        if degree == "doctoral" and "research-area" in rule and "advisor" in rule:
            lines.append("درس‌ها بر اساس زمینهٔ پژوهش و با نظر استاد راهنما انتخاب می‌شوند.")
            if row.get("fixed_course_catalog") is False:
                lines.append("برنامهٔ ملی فهرست ثابت دروس دکتری ندارد.")
            if "at least four required courses" in (row.get("stated_course_selection_reference") or ""):
                lines.append("در مجموع دوره‌های ارشد و دکتری، گذراندن دست‌کم چهار درس الزامیِ گرایش متناظر ارشد لازم است.")
        elif rule:
            lines.append(rule)
        elif row.get("credits_note"):
            lines.append(row["credits_note"])
        lines.append("منبع: " + _cite(row, "requirements_source_pdf_pages"))
    if not rules:
        lines.append("قاعده‌ای برای مقطع درخواستی در برنامهٔ ملی ثبت نشده است.")
    return _response(lines, [RULES], {"program_ids": [r["program_id"] for r in rules]})


def _syllabus_topics(row):
    text = row.get("syllabus_text_fa") or ""
    section = re.split(r"سرفصل[‌\s]*ها", text, maxsplit=1)
    if len(section) == 1:
        return []
    body = re.split(r"روش ارزشیابی|منابع علمی پیشنهادی", section[1], maxsplit=1)[0]
    return [line.strip().lstrip("•").strip() for line in body.splitlines()
            if line.strip().startswith("•")]


def _courses(client, q):
    code = _COURSE_CODE.search(q)
    if code:
        rows = list(_rows(client, CATALOG, {"term": {"course_id": code[0].upper()}}))
    else:
        catalog = list(_rows(client, CATALOG, fields=["program_id", "course_id", "course_name_fa"]))
        matches = [r for r in catalog if r.get("course_name_fa") and _text(r["course_name_fa"]) in _text(q)]
        longest = max((len(_text(r["course_name_fa"])) for r in matches), default=0)
        keys = {_pair(r) for r in matches if len(_text(r["course_name_fa"])) == longest}
        rows = list(_rows(client, CATALOG, _pair_query(keys))) if keys else []
        if not rows and re.search(r"فهرست|لیست", q):
            names = [f'{r["course_id"]} — {r["course_name_fa"]}' for r in
                     sorted(catalog, key=_pair)[:12]]
            return _response(["نمونه‌ای از فهرست برنامهٔ ملی:", *names],
                             [CATALOG], {"catalog_rows": len(catalog), "shown": len(names)})
    if len(rows) != 1:
        return _response(["برای تشخیص درس در برنامهٔ ملی، کد درس یا نام کامل آن را وارد کنید."],
                         [CATALOG], {"matching_courses": len(rows)})
    row = rows[0]
    evidence = list(_rows(client, WITNESSES, _pair_query({_pair(row)})))
    lines = [f'برنامهٔ ملی، {row["course_name_fa"]} ({row["course_id"]}) — {_cite(row)}']
    topics = _syllabus_topics(row)
    if topics:
        lines.append("سرفصل‌ها: " + "؛ ".join(topics))
    if evidence:
        lines.append("شاهدهای ثبت‌شدهٔ مهارت:")
        lines.extend(f'- {e["skill_id"]} — {_cite(e)}' for e in sorted(evidence, key=lambda e: e["skill_id"]))
    else:
        lines.append("برای این درس در برنامهٔ ملی هیچ شاهد مهارتی ثبت نشده است.")
    return _response(lines, [CATALOG, WITNESSES], {"program_id": row["program_id"],
                     "course_id": row["course_id"], "witness_count": len(evidence),
                     "skill_ids": sorted({e["skill_id"] for e in evidence})})


def _skill_courses(client, q, requested):
    catalog = {_pair(r): r for r in _rows(client, CATALOG,
                                         fields=["program_id", "course_id", "course_name_fa"])}
    label = canonical(requested)
    query = {"bool": {"should": [{"term": {"skill_id": label}},
                                {"term": {"skill_name_fa": requested}}],
                      "minimum_should_match": 1}}
    matches = [e for e in _rows(client, WITNESSES, query) if _pair(e) in catalog]
    matches.sort(key=_pair)
    lines = ["شاهدهای مهارت در برنامهٔ ملی:"]
    lines.extend(f'- {catalog[_pair(e)]["course_name_fa"]} ({e["course_id"]}) — {_cite(e)}' for e in matches)
    if not matches:
        lines.append("شاهدی برای این نام مهارت در برنامهٔ ملی پیدا نشد.")
    sources = [CATALOG, WITNESSES]
    evidence = {"witness_count": len(matches), "course_ids": [e["course_id"] for e in matches],
                "skill_ids": sorted({e["skill_id"] for e in matches})}
    if re.search(r"بازار.{0,4}کار|آگهی", q):
        sources.append(IRAN_CE_POSTINGS_ID)
        # Exact shared canonical IDs or reviewed aliases qualify as a match.
        # Underscore-to-space conversion alone is not a reviewed crosswalk.
        ids = evidence["skill_ids"]
        labels = sorted({*ids, *(k for k, v in ALIASES.items() if v in ids)})
        count = client.count(index=IRAN_CE_POSTINGS_ID, query={"bool": {"filter": [
            {"term": {"data_classification": "synthetic"}}, {"terms": {"skills": labels}}
        ]}}) if labels else None
        if count and count["_shards"]["failed"]:
            raise RuntimeError("Scenario skill count returned failed shards.")
        if count and count["count"]:
            evidence["market_posting_count"] = count["count"]
            lines.append(f'در سناریوی مصنوعی بازار کار، {count["count"]:,} آگهی با همان شناسهٔ مهارت ثبت شده است.')
        else:
            evidence["market_mapping"] = "unverified"
            lines.append("در داده‌های سناریوی مصنوعی بازار کار، نگاشت تأییدشده‌ای برای شمارش آگهی‌های این مهارت پیدا نشد؛ تعداد قابل گزارش نیست.")
    return _response(lines, sources, evidence)


def answer_education(client, question):
    q = _normalize(question)
    skill = _SKILL_LOOKUP.match(q)
    if skill and re.search(r"شاهد|مهارت|آگهی", q):
        return _skill_courses(client, q, skill[1].strip())
    if not _COURSE_CODE.search(q) and re.search(r"چگونه انتخاب|قواعد|ضوابط|شرایط انتخاب", q):
        if "دکتری" in q:
            return _rules(client, "doctoral")
        if "ارشد" in q:
            return _rules(client, "master")
    return _courses(client, q)
