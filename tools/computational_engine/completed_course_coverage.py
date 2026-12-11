"""Join one synthetic completed path to exact national skill witnesses."""
from tools.computational_engine.curriculum import METRIC_REGISTRY
from tools.computational_engine.skill_ids import canonical
from tools.datasets.student_outcomes import DATASET_ID
from scripts.generate_completed_courses import TYPE, read

EVIDENCE = "course_skill_evidence_real"


def completed_required_path(client, person_id, skill_id, degree_episode_id=None):
    skill = canonical(skill_id)
    filters = [{"term": {"record_type": TYPE}}, {"term": {"person_id": person_id}},
               {"term": {"data_classification": "synthetic"}}]
    if degree_episode_id:
        filters.append({"term": {"degree_episode_id": degree_episode_id}})
    paths = list(read(client, DATASET_ID, {"bool": {"filter": filters}}))
    episodes = {row["degree_episode_id"] for row in paths}
    if len(episodes) != 1:
        return dict(status="episode_required" if episodes else "no_completed_path",
                    episodes=sorted(episodes))
    program, = {row["program_id"] for row in paths}
    courses = {row["course_id"]: row for row in paths}
    if len(courses) != len(paths):
        raise ValueError("Duplicate course in completed episode")
    witnesses = read(client, EVIDENCE, {"bool": {"filter": [
        {"term": {"program_id": program}}, {"terms": {"course_id": sorted(courses)}},
        {"term": {"review_status": "approved"}}, {"term": {"skill_id": skill}},
    ]}}, ["program_id", "course_id", "term_status", "skill_id"])
    accepted, absent = set(), set()
    for row in witnesses:
        if row["program_id"] != program or row["course_id"] not in courses or row["skill_id"] != skill:
            continue
        if row["term_status"] == "explicit_textual_mention":
            accepted.add(row["course_id"])
        elif row["term_status"] == "reviewed_absent":
            absent.add(row["course_id"])
    unknown = sorted((courses.keys() - accepted - absent) | (accepted & absent))
    limitation = "unknown_skill_evidence" if unknown else None
    counts = METRIC_REGISTRY["mandatory_course_coverage"].evaluate(
        None if unknown else len(accepted), len(courses), limitation,
    )
    credits = METRIC_REGISTRY["mandatory_credit_coverage"].evaluate(
        None if unknown else sum(courses[c]["credits"] for c in accepted),
        sum(row["credits"] for row in paths), limitation,
    )
    return dict(status="not_computable" if unknown else "computed",
                scope="completed_required_courses_only", person_id=person_id, program_id=program,
                degree_episode_id=next(iter(episodes)), skill_id=skill, course_ids=sorted(courses),
                accepted_course_ids=sorted(accepted - absent), unknown_course_ids=unknown,
                course_coverage=counts, credit_coverage=credits, sources=[DATASET_ID, EVIDENCE])
