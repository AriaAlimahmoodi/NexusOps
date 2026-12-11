"""Join one synthetic completed path to exact national skill witnesses."""
import re

from tools.computational_engine.curriculum import METRIC_REGISTRY
from tools.computational_engine.skill_ids import canonical
from tools.datasets.student_outcomes import DATASET_ID
from scripts.generate_completed_courses import TYPE, read

EVIDENCE = "course_skill_evidence_real"


def completed_required_path(client, person_id, skill_id, degree_episode_id=None, *, include_research=False):
    skill = canonical(skill_id)
    filters = [{"term": {"record_type": TYPE}}, {"term": {"person_id": person_id}},
               {"term": {"data_classification": "synthetic"}}]
    if degree_episode_id:
        filters.append({"term": {"degree_episode_id": degree_episode_id}})
    academic = list(read(client, DATASET_ID, {"bool": {"filter": [
        {"terms": {"record_type": ["academic_path", "academic_course_attempt", "academic_component"]}},
        *filters[1:],
    ]}}))
    metadata = [r for r in academic if r["record_type"] == "academic_path"]
    if len(metadata) > 1:
        return dict(status="episode_required", episodes=sorted(r["degree_episode_id"] for r in metadata))
    if metadata:
        meta = metadata[0]
        paths = [r for r in academic if r["record_type"] == "academic_course_attempt"
                 and r["attempt_status"] == "completed"
                 and r["requirement_category"] in {"fixed_required", "required_choice"}]
        components = [r for r in academic if r["record_type"] == "academic_component"]
    else:
        meta, components = None, []
        paths = list(read(client, DATASET_ID, {"bool": {"filter": filters}}))
    episodes = {row["degree_episode_id"] for row in paths}
    if len(episodes) != 1 and not (meta and not paths):
        return dict(status="episode_required" if episodes else "no_completed_path",
                    episodes=sorted(episodes))
    program = meta["program_id"] if meta else next(iter({row["program_id"] for row in paths}))
    courses = {row["course_id"]: row for row in paths}
    if len(courses) != len(paths):
        raise ValueError("Duplicate course in completed episode")
    catalog_programs = {cid: row.get("catalog_program_id", program) for cid,row in courses.items()}
    witnesses = read(client, EVIDENCE, {"bool": {"filter": [
        {"terms": {"program_id": sorted(set(catalog_programs.values()))}}, {"terms": {"course_id": sorted(courses)}},
        {"term": {"review_status": "approved"}}, {"term": {"skill_id": skill}},
    ]}}, ["program_id", "course_id", "term_status", "skill_id"]) if courses else ()
    accepted, absent = set(), set()
    for row in witnesses:
        if catalog_programs.get(row["course_id"]) != row["program_id"] or row["skill_id"] != skill:
            continue
        if row["term_status"] == "explicit_textual_mention":
            accepted.add(row["course_id"])
        elif row["term_status"] == "reviewed_absent":
            absent.add(row["course_id"])
    unknown = sorted((courses.keys() - accepted - absent) | (accepted & absent))
    included = [r for r in components if include_research and r["component_status"] == "completed"
                and "credits" in r]
    unknown.extend(r["component_id"] for r in included)
    limitation = "unknown_skill_evidence" if unknown else None
    counts = METRIC_REGISTRY["mandatory_course_coverage"].evaluate(
        None if unknown else len(accepted), len(courses) + len(included), limitation,
    )
    credits = METRIC_REGISTRY["mandatory_credit_coverage"].evaluate(
        None if unknown else sum(courses[c]["credits"] for c in accepted),
        sum(row["credits"] for row in paths + included), limitation,
    )
    return dict(status="not_computable" if unknown or not paths else "computed",
                scope="completed_required_including_components" if include_research else "completed_required_courses_only",
                path_completeness=meta["path_completeness"] if meta else "partial",
                path_blocker=meta.get("path_blocker") if meta else None,
                linked_prior_episode_id=meta.get("linked_prior_episode_id") if meta else None,
                catalog_program_ids=catalog_programs,
                person_id=person_id, program_id=program,
                degree_episode_id=meta["degree_episode_id"] if meta else next(iter(episodes)),
                skill_id=skill, course_ids=sorted(courses),
                term_courses=[{k:r[k] for k in ("course_id","term_number","attempt_status","completed_on","credits","choice_group") if k in r}
                              for r in sorted((r for r in academic if r["record_type"] == "academic_course_attempt"),
                                              key=lambda x:(x["term_number"],x["course_id"]))],
                components=[{k:r[k] for k in ("component_id","component_type","component_status","credits","research_topic") if k in r}
                            for r in sorted(components,key=lambda x:x["component_id"])],
                accepted_credits=sum(courses[c]["credits"] for c in accepted - absent),
                accepted_course_ids=sorted(accepted - absent), unknown_course_ids=unknown,
                course_coverage=counts, credit_coverage=credits, sources=[DATASET_ID, EVIDENCE])


def answer_path_question(client, question):
    person = re.search(r"\bir-ce-syn-person-main-v[12]-\d{6}\b", question)
    if not person or "پوشش" not in question:
        return None
    episode = re.search(r"\b[a-f0-9]{24}\b", question)
    skill = re.search(r"مهارت\s+([A-Za-z][A-Za-z0-9_-]*)", question)
    if not skill:
        return None
    result = completed_required_path(client, person[0], skill[1], episode[0] if episode else None,
                                     include_research="با احتساب" in question)
    if "course_coverage" not in result:
        return dict(answer="یک دورهٔ تحصیلی یکتا با مسیر ثبت‌شده پیدا نشد.",
                    dataset_id=DATASET_ID, evidence=result)
    completeness = "کامل" if result["path_completeness"] == "complete" else "جزئی"
    lines = [f"مسیر {completeness} مصنوعی، مهارت {result['skill_id']}."]
    for label, key in (("درس", "course_coverage"), ("واحد", "credit_coverage")):
        m = result[key]
        value = f"{m['result']:.2f}٪" if m["result"] is not None else "قابل محاسبه نیست"
        lines.append(f"پوشش {label}: {value}؛ مخرج {m['denominator']:g}.")
    if result["unknown_course_ids"]:
        lines.append("شناسه‌های فاقد شاهد تعیین‌کننده: " + "، ".join(result["unknown_course_ids"]))
    if result["path_blocker"]:
        lines.append("الزامات مسیر کامل احراز نشده‌اند.")
    return dict(answer="\n".join(lines), dataset_id=DATASET_ID, evidence=result)
