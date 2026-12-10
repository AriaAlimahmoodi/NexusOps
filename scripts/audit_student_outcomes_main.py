"""Generate, validate and audit the main local student outcomes scenario."""
from argparse import ArgumentParser
from collections import Counter, defaultdict
from datetime import date
import hashlib
import json
from pathlib import Path
import sqlite3
from unittest.mock import patch

from scripts import generate_student_outcomes_iran_ce as generator
from tools.persian_ui import student_outcomes_chat as chat

QUESTIONS = (
    "تا پایان ۳۱ دسامبر ۲۰۲۴ چند نفر در داده‌ها وضعیت ثبت‌شده دارند؟",
    "میانگین رضایت درس CSE-112 و تعداد پاسخ‌دهندگان چقدر است؟",
    "وضعیت اشتغال فارغ‌التحصیلان سال ۲۰۲۴ در پیگیری‌های ۶ و ۱۲ماهه چگونه است؟",
)


def status_at(db, cutoff):
    result = defaultdict(dict)
    for degree, status, count in db.execute("""
        WITH ranked AS (
            SELECT degree,status,ROW_NUMBER() OVER (
                PARTITION BY person ORDER BY day DESC,id DESC
            ) AS position
            FROM statuses WHERE day<=?
        )
        SELECT degree,status,COUNT(*) FROM ranked WHERE position=1 GROUP BY degree,status
    """, (cutoff,)):
        result[degree][status] = count
    return dict(result)


def audit(rows, config):
    with sqlite3.connect(":memory:") as db:
        db.executescript("""
          CREATE TABLE statuses(id TEXT, person TEXT, program TEXT, degree TEXT, day TEXT, status TEXT);
          CREATE TABLE feedback(id TEXT, person TEXT, program TEXT, course TEXT, day TEXT, score INTEGER);
          CREATE TABLE outcomes(person TEXT, graduation TEXT, horizon INTEGER, state TEXT);
        """)
        db.executemany("INSERT INTO statuses VALUES(?,?,?,?,?,?)", (
            (r["record_id"], r["person_id"], r["program_id"], r["degree"], r["observed_on"], r["status"])
            for r in rows if r["record_type"] == "student_status"))
        db.executemany("INSERT INTO feedback VALUES(?,?,?,?,?,?)", (
            (r["record_id"], r["person_id"], r["program_id"], r["course_id"], r["observed_on"],
             r["satisfaction_score"]) for r in rows if r["record_type"] == "course_feedback"))
        db.executemany("INSERT INTO outcomes VALUES(?,?,?,?)", (
            (r["person_id"], r["graduated_on"], r["horizon_months"], r.get("first_job_state"))
            for r in rows if r["record_type"] == "graduate_outcome"))
        cutoff = config["window_end"]
        status = status_at(db, cutoff)
        acceptance_status = status_at(db, "2024-12-31")
        program = defaultdict(dict)
        for key, state, n in db.execute("""
            WITH ranked AS (
                SELECT program,status,ROW_NUMBER() OVER (
                    PARTITION BY person ORDER BY day DESC,id DESC
                ) AS position FROM statuses WHERE day<=?
            ) SELECT program,status,COUNT(*) FROM ranked WHERE position=1 GROUP BY program,status
        """, (cutoff,)):
            program[key][state] = n
        feedback = [
            {"program_id": p, "course_id": c, "respondents": n, "mean": round(mean, 4),
             "rating_values": ratings}
            for p,c,n,mean,ratings in db.execute("""
                WITH ranked AS (
                    SELECT *, ROW_NUMBER() OVER (
                        PARTITION BY person,program,course ORDER BY day DESC,id DESC
                    ) AS position FROM feedback
                ) SELECT program,course,COUNT(*),AVG(score),COUNT(DISTINCT score)
                  FROM ranked WHERE position=1 GROUP BY program,course
            """)
        ]
        respondents = db.execute("SELECT COUNT(DISTINCT person) FROM feedback").fetchone()[0]
        cohorts = defaultdict(dict)
        for year,total in db.execute("""
            SELECT substr(graduation,1,4), COUNT(*) FROM outcomes WHERE horizon=0 GROUP BY 1
        """):
            for h in (6,12):
                eligible, observed, employed, none, missing = db.execute("""
                    SELECT COUNT(*),
                           COUNT(CASE WHEN state IN ('job_observed','no_job_observed') THEN 1 END),
                           COUNT(CASE WHEN state='job_observed' THEN 1 END),
                           COUNT(CASE WHEN state='no_job_observed' THEN 1 END),
                           COUNT(CASE WHEN state='missing_follow_up' THEN 1 END)
                    FROM outcomes WHERE substr(graduation,1,4)=? AND horizon=?
                """, (year,h)).fetchone()
                cohorts[year][h] = dict(eligible=eligible, observed=observed, employed=employed,
                                        no_job_observed=none, missing=missing,
                                        not_yet_eligible=total-eligible)
        comments = verify_chat(rows, acceptance_status, feedback, cohorts["2024"])
    counts = defaultdict(Counter)
    for r in rows:
        counts[r["observed_on"][:4]][r["record_type"]] += 1
    return {
        "batch": config["batch"], "window": [config["window_start"], cutoff],
        "records": len(rows),
        "people_by_degree": Counter(r["degree"] for r in rows if r["record_type"]=="student_profile"),
        "records_by_type": Counter(r["record_type"] for r in rows),
        "records_by_year": counts,
        "latest_status_at_cutoff": status, "program_coverage_at_cutoff": program,
        "feedback": {"unique_respondents": respondents, "exact_course_keys": len(feedback),
                     "by_course": feedback},
        "employment_by_graduation_cohort": cohorts,
        "first_job_persistence_assumed": config["scenario"]["first_job_persistence_assumed"],
        "analytics_checks": comments,
        "validation": {"unique_ids": True, "exact_program_and_course_references": True,
                       "chronology": True, "conditional_fields": True, "strict_mapping": True},
    }


def verify_chat(rows, status, feedback, employment):
    def fake_scan(client, *, index, query, **kwargs):
        if index != chat.DATASET_ID:
            raise ValueError("Unexpected analytics index.")
        def matches(row, f):
            op, operands = next(iter(f.items()))
            field, value = next(iter(operands.items()))
            actual = row.get(field)
            if op == "term":
                return actual == value
            if op == "terms":
                return actual in value
            if op != "range":
                raise ValueError(f"Unexpected query operator {op}")
            return actual is not None and ("gte" not in value or actual >= value["gte"]) and (
                "lte" not in value or actual <= value["lte"])
        filters = query["query"]["bool"]["filter"]
        for row in rows:
            if all(matches(row, f) for f in filters):
                yield {"_source": row}
    with patch.object(chat, "scan", fake_scan):
        results = [chat.answer_selected(object(), question) for question in QUESTIONS]
    a,b,c = (r["evidence"] for r in results)
    course = next(r for r in feedback if r["program_id"] == chat.BSC and r["course_id"] == "CSE-112")
    expected = {k:{f:v for f,v in x.items() if f!="not_yet_eligible"} for k,x in employment.items()}
    if not (a["degree_status"] == status and a["distinct_people"] == sum(map(sum, (v.values() for v in status.values())))
            and b["respondents"] == course["respondents"] and b["mean_satisfaction_1_to_5"] == course["mean"]
            and c["employment"] == expected and c["first_job_persistence_assumed"]
            and all(r["evidence"]["data_classification"] == "synthetic" for r in results)):
        raise ValueError("Chat analytics disagree with independent SQL.")
    return [dict(question=q, answer=r["answer"], evidence=r["evidence"]) for q,r in zip(QUESTIONS,results)]


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    if output.is_relative_to(generator.ROOT.parents[1]):
        parser.error("Generated output must be outside the repository.")
    config = generator.load_main_config()
    mapping = json.loads(generator.MAPPING.read_bytes())
    with output.open("x", encoding="utf-8", newline="\n") as f:
        for record in generator.generate(config):
            f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    with output.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    with output.open(encoding="utf-8") as f:
        rows = [json.loads(line) for line in f]
    generator.validate(rows, config, mapping)
    summary = audit(rows, config)
    if summary["people_by_degree"] != {"bachelor":8400,"master":3000,"doctoral":600}:
        raise ValueError("Main degree quotas do not match.")
    summary["sha256"] = digest
    summary["earliest_enrollment"] = min(r["enrolled_on"] for r in rows)
    output.with_suffix(".summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2)+"\n",
                                                     encoding="utf-8")
    print(json.dumps({k:summary[k] for k in ("records","people_by_degree","records_by_type","sha256")}))


if __name__ == "__main__":
    main()
