"""Generate and validate the local Iran CE student outcomes pilot; no ES client."""
from argparse import ArgumentParser
from calendar import monthrange
from collections import Counter, defaultdict
from datetime import date
import hashlib
import json
from pathlib import Path
from random import Random

from tools.computational_engine.skill_ids import canonical

ROOT = Path(__file__).resolve().parents[1] / "configs" / "mappings"
SETTINGS = ROOT / "student-outcomes-iran-ce-pilot.json"
MAIN_SETTINGS = ROOT / "student-outcomes-iran-ce-main-v1.json"
MAPPING = ROOT / "student-outcomes-iran-ce-v1-mapping.json"
GENERATOR = "scripts.generate_student_outcomes_iran_ce"
TYPES = ("student_profile", "student_status", "course_feedback", "graduate_outcome")


def add_months(day, months):
    absolute = day.year * 12 + day.month - 1 + months
    year, month = divmod(absolute, 12)
    return date(year, month + 1, min(day.day, monthrange(year, month + 1)[1]))


def load_config():
    return json.loads(SETTINGS.read_text(encoding="utf-8-sig"))


def load_main_config():
    base = load_config()
    main = json.loads(MAIN_SETTINGS.read_text(encoding="utf-8-sig"))
    if main["base_config"] != SETTINGS.name or main["dataset_id"] != base["dataset_id"]:
        raise ValueError("Unexpected main scenario reference.")
    quotas = main["program_quotas"]
    if set(quotas) != {p["program_id"] for p in base["programs"]}:
        raise ValueError("Main program quotas differ from the verified reference set.")
    return {**base, **main, "programs": [
        {**p, "people": quotas[p["program_id"]]} for p in base["programs"]
    ]}



def generate(config):
    rng = Random(config["seed"])
    start, end = map(date.fromisoformat, (config["window_start"], config["window_end"]))
    roles = list(config["roles"])
    masters = [p["program_id"] for p in config["programs"] if p["degree"] == "master"]
    scenario = config.get("scenario")
    pilot_keys = set()
    if scenario:
        terminal_by_person = {}
        for generated in generate(load_config()):
            if generated["record_type"] == "student_status":
                terminal_by_person[generated["person_id"]] = generated
        pilot_keys = {(r["program_id"], r["enrolled_on"], r["observed_on"], r["status"])
                      for r in terminal_by_person.values()}
    ordinal = 0
    for program in config["programs"]:
        for _ in range(program["people"]):
            i = ordinal
            ordinal += 1
            degree = program["degree"]
            if scenario:
                person = f'{config["id_prefix"]}-{ordinal:06}'
                kind = rng.choices(scenario["status_order"], scenario["status_weights"][degree], k=1)[0]
                ty = rng.choices(range(start.year, end.year + 1), scenario["terminal_year_weights"], k=1)[0]
                terminal = date(ty, rng.randint(1, 12), rng.randint(1, 28))
                if kind == "active":
                    ey = rng.choices(scenario["active_enrollment_years"],
                                     scenario["active_enrollment_year_weights"], k=1)[0]
                    enrolled = date(ey, rng.choice((2, 9, 10)), rng.randint(1, 28))
                else:
                    bounds = (scenario["graduation_duration_months"][degree] if kind == "graduated"
                              else scenario["withdrawal_duration_months"])
                    enrolled = add_months(terminal, -rng.randint(*bounds))
                # Independently drawn dates can coincide with a pilot timeline.
                # Rotate the enrollment day within its month to exclude those collisions.
                last = terminal if kind != "active" else end
                for _ in range(monthrange(enrolled.year, enrolled.month)[1]):
                    identity = (program["program_id"], enrolled.isoformat(), last.isoformat(), kind)
                    if identity not in pilot_keys and enrolled <= last:
                        break
                    enrolled = enrolled.replace(day=enrolled.day % monthrange(enrolled.year, enrolled.month)[1] + 1)
                else:
                    raise ValueError("No non-pilot enrollment day available.")
                role = rng.choice(roles)
                reported = sorted(rng.sample(config["roles"][role], rng.randint(1, len(config["roles"][role]))))
            else:
                person = f"ir-ce-syn-person-v1-{ordinal:04}"
                # Preserve the reviewed pilot bytes, including its original seed sequence.
                kind = ("withdrawn" if i % 10 == 0 else "active" if i % 5 == 0 else "graduated")
                terminal = date(2020 + i % 6, rng.randint(2, 11), rng.randint(1, 25))
                if kind == "active":
                    enrolled = date(2023 + i % 3, 9, rng.randint(1, 25))
                else:
                    months = program["duration_months"] if kind == "graduated" else rng.choice([8, 14, 20])
                    enrolled = add_months(terminal, -months)
                role = roles[i % len(roles)]
                reported = sorted(rng.sample(config["roles"][role], 2))
            base = {
                "person_id": person, "program_id": program["program_id"], "degree": degree,
                "enrolled_on": enrolled.isoformat(), "data_classification": "synthetic",
                "collection_batch": config["batch"], "generator_version": config["version"],
                "generator": GENERATOR,
            }
            def record(record_type, day, suffix, **fields):
                return {**base, "record_id": f"{person}:{record_type}:{suffix}",
                        "record_type": record_type, "observed_on": day.isoformat(), **fields}

            profile: dict[str, object] = {"self_reported_skill_ids": reported}
            if degree == "doctoral":
                track = rng.randrange(2) if scenario else i % 2
                area = ("parallel algorithms" if track else "software verification") if scenario else (
                    "software verification" if i % 2 else "parallel algorithms")
                profile.update(research_area=area,
                               matching_msc_program_id=masters[track], advisor_reviewed_plan=True,
                               fixed_course_catalog=False,
                               doctoral_plan_basis="research_area_and_advisor")
            first_observation = max(start, enrolled)
            yield record("student_profile", first_observation, "profile", **profile)

            last = terminal if kind != "active" else end
            anchors = {first_observation}
            for offset in range(0, 120, 6):
                anchor = add_months(enrolled, offset)
                if anchor >= last:
                    break
                if anchor >= start:
                    anchors.add(anchor)
            for anchor in sorted(anchors | {last}):
                status = kind if anchor == last else "active"
                yield record("student_status", anchor, anchor.isoformat(), status=status,
                             term_anchor_on=anchor.isoformat(),
                             elapsed_enrollment_days=(anchor - enrolled).days)

            # One response per selected exact national course, spaced three months apart.
            if program["courses"]:
                for j, course in enumerate(program["courses"]):
                    if scenario and rng.random() >= scenario["course_response_probability"]:
                        continue
                    offset = (scenario["feedback_month_offsets"][j] + rng.randint(*scenario["feedback_offset_jitter_months"])
                              if scenario else 4 + 3*j)
                    response_on = max(start, add_months(enrolled, offset))
                    if response_on < last:
                        term = f"{response_on.year}-{'H1' if response_on.month <= 6 else 'H2'}"
                        yield record("course_feedback", response_on, course, course_id=course,
                                     feedback_term_id=term, satisfaction_score=(
                                         rng.choices(range(1, 6), scenario["satisfaction_weights"], k=1)[0]
                                         if scenario else rng.randint(1, 5)))

            if kind != "graduated":
                continue
            graduation_fields: dict[str, object] = {"graduated_on": terminal.isoformat()}
            if degree == "doctoral":
                graduation_fields["completed_matching_msc_required_courses_msc_phd"] = rng.randint(4, 6)
            yield record("graduate_outcome", terminal, "graduation", horizon_months=0,
                         **graduation_fields)
            delay = (rng.choices(scenario["job_delay_months"], scenario["job_delay_weights"], k=1)[0]
                     if scenario else rng.choice([None, 2, 4, 6, 8, 11, 12, 15]))
            job = add_months(terminal, delay) if delay is not None else None
            for horizon in (6, 12):
                due = add_months(terminal, horizon)
                if due > end:
                    continue
                fields = dict(graduated_on=terminal.isoformat(), horizon_months=horizon,
                              follow_up_due_on=due.isoformat())
                missing = (rng.random() < scenario["missing_follow_up_probability"][str(horizon)]
                           if scenario else rng.randrange(5) == 0)
                if missing:
                    fields["first_job_state"] = "missing_follow_up"
                else:
                    fields["follow_up_observed_on"] = due.isoformat()
                    if job and job <= due:
                        fields.update(first_job_state="job_observed", employment_status="employed",
                                      job_field=role, first_job_on=job.isoformat(),
                                      days_to_first_job=(job-terminal).days)
                    else:
                        fields.update(first_job_state="no_job_observed", employment_status="not_employed")
                yield record("graduate_outcome", due, f"{horizon}m", **fields)


def validate(rows, config, mapping, *, require_cohort=True):
    """Fail closed on identity, mapping, reference or timeline problems."""
    def need(condition, label):
        if not condition:
            raise ValueError(label)

    programs = {p["program_id"]: p for p in config["programs"]}
    start, end = map(date.fromisoformat, (config["window_start"], config["window_end"]))
    vocabulary = {k for names in config["roles"].values() for k in names}
    ids = set()
    people = defaultdict(list)
    for r in rows:
        key = r["record_id"]
        need(key not in ids and key.startswith(r["person_id"] + ":" + r["record_type"] + ":"), "record identity")
        ids.add(key)
        need(r["record_type"] in TYPES and not (set(r) - mapping["properties"].keys()), "mapping/type")
        for field, value in r.items():
            kind = mapping["properties"][field]["type"]
            if kind == "keyword":
                values = value if isinstance(value, list) else [value]
                need(bool(values) and all(isinstance(v, str) and v for v in values), field)
            elif kind == "integer":
                need(type(value) is int, field)
            elif kind == "boolean":
                need(type(value) is bool, field)
            elif kind == "date":
                need(date.fromisoformat(value).isoformat() == value, field)
        need(r["data_classification"] == "synthetic" and r["collection_batch"] == config["batch"]
             and r["generator_version"] == config["version"] and r["generator"] == GENERATOR, "provenance")
        need(r["degree"] == programs[r["program_id"]]["degree"], "degree reference")
        observed, enrolled = map(date.fromisoformat, (r["observed_on"], r["enrolled_on"]))
        need(start <= observed <= end and enrolled <= observed, "observation chronology")
        people[r["person_id"]].append(r)

    if require_cohort:
        need(len(people) == sum(p["people"] for p in programs.values()), "people quota")
    if "scenario" in config:
        need(all(p.startswith(config["id_prefix"] + "-") for p in people), "main person namespace")
    profiles = Counter()
    base_fields = {"person_id", "program_id", "degree", "enrolled_on", "data_classification",
                   "collection_batch", "generator_version", "generator", "record_id", "record_type", "observed_on"}
    for person, records in people.items():
        by_type = defaultdict(list)
        for r in records:
            by_type[r["record_type"]].append(r)
        need(len(by_type["student_profile"]) == 1, "profile grain")
        profile = by_type["student_profile"][0]
        program = programs[profile["program_id"]]
        profiles[program["program_id"]] += 1
        phd = program["degree"] == "doctoral"
        profile_extra = {"self_reported_skill_ids"}
        if phd:
            profile_extra |= {"research_area", "matching_msc_program_id", "advisor_reviewed_plan",
                              "fixed_course_catalog", "doctoral_plan_basis"}
            need(profile["advisor_reviewed_plan"] is True and profile["fixed_course_catalog"] is False
                 and programs[profile["matching_msc_program_id"]]["degree"] == "master"
                 and profile["doctoral_plan_basis"] == "research_area_and_advisor", "doctoral plan")
        skills = profile["self_reported_skill_ids"]
        need(set(profile) == base_fields | profile_extra and isinstance(skills, list)
             and len(skills) == len(set(skills)) and set(skills) <= vocabulary
             and all(canonical(s) == s for s in skills), "self-reported skills")
        enrolled = date.fromisoformat(profile["enrolled_on"])
        need(profile["observed_on"] == max(start, enrolled).isoformat(), "profile observation")
        for r in records:
            need(all(r[k] == profile[k] for k in ("program_id", "degree", "enrolled_on")), "person scope")
        status = sorted(by_type["student_status"], key=lambda r: r["observed_on"])
        need(bool(status) and status[0]["observed_on"] == profile["observed_on"], "status coverage")
        need(len({r["observed_on"] for r in status}) == len(status)
             and all(r["status"] == "active" for r in status[:-1]), "status transitions")
        final = status[-1]
        need(final["status"] in {"active", "graduated", "withdrawn"}, "final status")
        for r in status:
            need(set(r) == base_fields | {"status", "term_anchor_on", "elapsed_enrollment_days"}
                 and r["term_anchor_on"] == r["observed_on"]
                 and r["elapsed_enrollment_days"] == (date.fromisoformat(r["observed_on"])-enrolled).days,
                 "term/status interval")
        feedback = by_type["course_feedback"]
        need(len({r["course_id"] for r in feedback}) == len(feedback), "feedback grain")
        for r in feedback:
            day = date.fromisoformat(r["observed_on"])
            need(set(r) == base_fields | {"course_id", "feedback_term_id", "satisfaction_score"}
                 and r["course_id"] in program["courses"] and not phd
                 and 1 <= r["satisfaction_score"] <= 5 and r["observed_on"] < final["observed_on"]
                 and r["feedback_term_id"] == f"{day.year}-{'H1' if day.month <= 6 else 'H2'}",
                 "course feedback reference or date")
        outcomes = sorted(by_type["graduate_outcome"], key=lambda r: r["horizon_months"])
        if final["status"] != "graduated":
            need(not outcomes, "outcome for non-graduate")
            continue
        grad = date.fromisoformat(final["observed_on"])
        expected = [0] + [n for n in (6, 12) if add_months(grad, n) <= end]
        need([r["horizon_months"] for r in outcomes] == expected, "follow-up eligibility")
        known_job = None
        for r in outcomes:
            h = r["horizon_months"]
            fields = base_fields | {"horizon_months", "graduated_on"}
            need(r["graduated_on"] == grad.isoformat(), "graduation identity")
            if h == 0:
                if phd:
                    k = "completed_matching_msc_required_courses_msc_phd"
                    fields.add(k)
                    need(r[k] >= 4, "doctoral matching MSc rule")
                need(set(r) == fields and r["observed_on"] == r["graduated_on"], "graduation fields")
                continue
            due = add_months(grad, h)
            fields |= {"follow_up_due_on", "first_job_state"}
            need(r["follow_up_due_on"] == r["observed_on"] == due.isoformat(), "follow-up dates")
            state = r["first_job_state"]
            if state != "missing_follow_up":
                fields |= {"follow_up_observed_on", "employment_status"}
                need(r["follow_up_observed_on"] == due.isoformat(), "observed horizon")
                if state == "job_observed":
                    fields |= {"first_job_on", "days_to_first_job", "job_field"}
                    job = date.fromisoformat(r["first_job_on"])
                    need(grad < job <= due and (known_job is None or known_job == job)
                         and r["days_to_first_job"] == (job-grad).days and r["job_field"] in config["roles"]
                         and r["employment_status"] == "employed"
                         and set(skills) <= set(config["roles"][r["job_field"]]), "job chronology and fields")
                    known_job = job
                else:
                    need(state == "no_job_observed" and known_job is None
                         and r["employment_status"] == "not_employed", "negative observation")
            need(set(r) == fields, "conditional outcome fields")
    if require_cohort:
        need(profiles == {p["program_id"]: p["people"] for p in programs.values()}, "cohort quotas")


def query_examples(rows, as_of="2024-12-31", cohort="2024"):
    latest = {}
    feedback = {}
    horizons = {h: Counter(eligible=0, observed=0, employed=0, missing=0,
                           no_job_observed=0) for h in (6, 12)}
    for r in rows:
        person = r["person_id"]
        if r["record_type"] == "student_status" and r["observed_on"] <= as_of:
            if person not in latest or latest[person]["observed_on"] < r["observed_on"]:
                latest[person] = r
        if (r["record_type"] == "course_feedback" and r["course_id"] == "CSE-112"
                and r["program_id"] == "iran_national_computer_engineering_bsc"):
            feedback[person] = r["satisfaction_score"]
        if r["record_type"] == "graduate_outcome" and r["graduated_on"].startswith(cohort):
            h = r["horizon_months"]
            if h in horizons:
                c = horizons[h]
                c["eligible"] += 1
                state = r["first_job_state"]
                c["missing"] += state == "missing_follow_up"
                c["observed"] += state != "missing_follow_up"
                c["employed"] += state == "job_observed"
                c["no_job_observed"] += state == "no_job_observed"
    status = defaultdict(Counter)
    for r in latest.values():
        status[r["degree"]][r["status"]] += 1
    return {"as_of": as_of, "distinct_people": len(latest), "degree_status": status,
            "course_feedback": {"program_id": "iran_national_computer_engineering_bsc",
                                "course_id": "CSE-112", "respondents": len(feedback),
                                "mean_satisfaction_1_to_5": round(sum(feedback.values()) / len(feedback), 4)},
            "graduation_cohort": cohort, "employment": horizons}


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    output = args.output.resolve()
    repo = ROOT.parents[1]
    if output.is_relative_to(repo):
        parser.error("Generated output must be outside the repository.")
    config = load_config()
    mapping = json.loads(MAPPING.read_bytes())
    rows = list(generate(config))
    validate(rows, config, mapping)
    with output.open("x", encoding="utf-8", newline="\n") as f:
        for record in rows:
            f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
    with output.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    counts = defaultdict(Counter)
    for r in rows:
        counts[r["observed_on"][:4]][r["record_type"]] += 1
    summary = {"records": len(rows), "people": 120, "sha256": digest, "counts_by_observation_year": counts,
               "counts_by_type": Counter(r["record_type"] for r in rows), "examples": query_examples(rows)}
    output.with_suffix(".summary.json").write_text(json.dumps(summary, indent=2)+"\n", encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
