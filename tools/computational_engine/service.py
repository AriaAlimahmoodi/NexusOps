"""Versioned computations over the published JobVision and Purdue pilot scopes."""
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
import json
import os
import math
import re

from tools.dataset_registry import get_dataset_index
from tools.computational_engine.published_fpga import answer_published, is_published_question
from tools.computational_engine.curriculum import METRIC_REGISTRY, MetricDefinition
from tools.computational_engine.fpga_course_evidence import course_evidence_report, is_fpga_course_question
from tools.computational_engine.indicators import fpga_indicators, is_indicator_question
from tools.computational_engine.jobvision_fpga import SNAPSHOT, is_scope_question, market_evidence


def now():
    return datetime.now(timezone.utc).isoformat()


DEFINITIONS = {(name, metric.version): metric for name, metric in METRIC_REGISTRY.items()}
for name, unit, formula in [
    ("demand_count", "postings", "count scoped postings containing skill"),
    ("demand_share", "percent", "100 × matching postings / scoped postings"),
    ("recorded_share", "percent", "100 × matching postings / postings with recorded skills"),
    ("demand_growth", "percent", "100 × (current share - previous share) / previous share"),
]:
    DEFINITIONS[name, "1.0.0"] = MetricDefinition("1.0.0", unit, formula)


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
    if re.search(r"\bpurdue\b|\u067e\u0631\u062f\u0648", q, re.I):
        raise ValueError("Purdue curriculum data is outside the Iran-only deployment scope.")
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


def is_course_alignment(question):
    return bool(re.search(r"gap\s*priority|course.market alignment|همسویی دروس با بازار|ارتباط دروس با بازار", question, re.I))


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


def uses_local_evidence(question):
    if is_published_question(question):
        return False
    return is_indicator_question(question) or is_fpga_course_question(question) or is_scope_question(question)


@lru_cache(maxsize=1)
def _verified_course_report(csv_path):
    """Use the pinned, hash-verified market snapshot for this server process."""
    from scripts.profile_jobvision_role import profile

    review = SNAPSHOT.with_name("jhu-525.677.81-assessments.json")
    assessments = json.loads(review.read_text(encoding="utf-8"))
    report = fpga_indicators(role_profile=profile(csv_path, "fpga"), assessments=assessments)
    report["competency_scope"] = {
        "institution": "Johns Hopkins University",
        "course_id": "525.677.81",
        "term": "Fall 2026",
        "assessment_reference": "configs/evidence/" + review.name,
    }
    return report


def is_purdue_question(question):
    return bool(re.search(r"\bpurdue\b|\u067e\u0631\u062f\u0648", question, re.I))


def answer(client, question):
    if is_purdue_question(question):
        return {
            "question": question,
            "status": "unavailable",
            "answer": "Purdue curriculum and graduate outcomes are outside the Iran-only deployment scope.",
        }
    if (
        is_published_question(question)
        or is_indicator_question(question)
        or is_fpga_course_question(question)
    ):
        return {
            "question": question,
            "status": "unavailable",
            "answer": (
                "\u0634\u0648\u0627\u0647\u062f \u0622\u0645\u0648\u0632\u0634\u06cc FPGA "
                "\u0628\u0631\u0627\u06cc \u0627\u06cc\u0646 "
                "\u062f\u0631\u062e\u0648\u0627\u0633\u062a "
                "\u062f\u0631 \u062f\u0627\u0645\u0646\u0647\u0654 "
                "\u0627\u06cc\u0631\u0627\u0646 "
                "\u062f\u0631 \u062f\u0633\u062a\u0631\u0633 "
                "\u0646\u06cc\u0633\u062a."
            ),
        }
    if is_scope_question(question):
        return jobvision_fpga_demand(question)
    if is_course_alignment(question):
        from tools.computational_engine.course_alignment import live_report
        return live_report(client)

    skill, dates = plan(question)
    if dates:
        return trend_report(client, skill, dates, question)

    skill_filter = {"term": {"skills": skill}}
    market_index = get_dataset_index("job_postings", "real")
    market = client.search(
        index=market_index, size=0, track_total_hits=True,
        allow_partial_search_results=False,
        query={"term": {"collection_batch": MARKET_BATCH}},
        aggs={
            "skill": {"filter": skill_filter},
            "missing_skills": {"filter": {"term": {"skill_count": 0}}},
            "categories": {"terms": {"field": "job_field", "size": 10}},
            "first_month": {
                "terms": {"field": "activation_month", "size": 1, "order": {"_key": "asc"}}
            },
            "last_month": {
                "terms": {"field": "activation_month", "size": 1, "order": {"_key": "desc"}}
            },
        },
    )
    if market["timed_out"]:
        raise RuntimeError("Elasticsearch timed out while reading the evidence.")

    market_total = market["hits"]["total"]["value"]
    if not market_total:
        raise ValueError("Required Iran JobVision evidence is missing from its registered alias.")

    jobs = market["aggregations"]
    posted = jobs["skill"]["doc_count"]
    missing = jobs["missing_skills"]["doc_count"]
    return {
        "question": question,
        "executed_at": now(),
        "skill_id": skill,
        "market": {
            "scope": {
                "source": "JobVision",
                "country": "Iran",
                "index": market_index,
                "collection_batch": MARKET_BATCH,
                "categories": [bucket["key"] for bucket in jobs["categories"]["buckets"]],
                "first_activation_month": jobs["first_month"]["buckets"][0]["key"],
                "last_activation_month": jobs["last_month"]["buckets"][0]["key"],
            },
            "demand_count": compute("demand_count", posted),
            "all_postings": compute("demand_share", posted, market_total),
            "postings_with_recorded_skills": compute(
                "recorded_share", posted, market_total - missing
            ),
            "postings_without_recorded_skills": missing,
        },
    }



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
