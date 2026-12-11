"""Generate synthetic episode plans against the verified national 1403 rules."""
from collections import Counter, defaultdict
from datetime import date
import hashlib
import re
from random import Random

from scripts.generate_completed_courses import BSC, BSC_HASH, BSC_PREREQUISITES, MSC, MSC_HASH, dump, key, read

VERSION = "1.0.0"
BATCH = "synthetic-iran-ce-academic-paths-v1"
EPISODE = "academic_path"
ATTEMPT = "academic_course_attempt"
COMPONENT = "academic_component"
CATALOG = "curriculum_catalog_national_real"
RULES = "curriculum_program_rules_national_real"


def _no_prerequisites(course):
    header = course.get("syllabus_text_fa", "").splitlines()[:30]
    normalized = [re.sub(r"\s+", "", line).replace("\u200c", "") for line in header]
    return all(any(re.search(r"[−–-].*" + mark + ":", line) for line in normalized)
               for mark in ("پیشنیاز", "همنیاز"))


def _component(base, name, credits, day, status, pages, *, topic=None):
    """Component identities are local to the cited curriculum, outside its catalog key space."""
    row = dict(base, record_type=COMPONENT, record_id=f"{base['degree_episode_id']}:{name}",
               component_id=f"{base['program_id']}:national-1403:{name}", component_type=name,
               component_status=status, observed_on=day, rule_source_pages=pages)
    if credits is not None:
        row["credits"] = credits
    if status == "completed":
        row["completed_on"] = day
    if topic:
        row["research_topic"] = topic
    return row


def _dated(start, end, fraction):
    return date.fromordinal(start.toordinal() + int((end - start).days * fraction)).isoformat()


def generate_paths(profiles, statuses, old_courses, catalog, rules):
    profiles = list(profiles)
    people = {key(r) for r in profiles}
    if len(people) != len(profiles):
        raise ValueError("Duplicate episode identity")
    latest, catalog_by_program, prior = {}, defaultdict(dict), defaultdict(list)
    for row in statuses:
        k = key(row)
        if k not in people:
            raise ValueError("Orphan status")
        prev = latest.get(k)
        if not prev or row["observed_on"] > prev["observed_on"]:
            latest[k] = row
        elif row["observed_on"] == prev["observed_on"] and row != prev:
            raise ValueError("Ambiguous last status")
    for row in catalog:
        program = catalog_by_program[row["program_id"]]
        if row["course_id"] in program:
            raise ValueError("Duplicate national catalog key")
        program[row["course_id"]] = row
    indexed_rules = {}
    for rule in rules:
        if rule["program_id"] in indexed_rules:
            raise ValueError("Duplicate curriculum rule key")
        indexed_rules[rule["program_id"]] = rule
    for row in old_courses:
        if key(row) not in people:
            raise ValueError("Orphan historical completion")
        prior[key(row)].append(row)
    pool = {}
    for pid, program in catalog_by_program.items():
        if not pid.startswith(MSC + "_"):
            continue
        pool[pid] = sorted(
            (row for row in program.values() if row.get("study_level") == "master"
             and row.get("source_document_sha256") == MSC_HASH and row.get("credits") == 3
             and row.get("course_type") in {"core_required", "specialized_elective"} and _no_prerequisites(row)),
            key=lambda row: row["course_id"],
        )
    rows, counts, blockers = [], Counter(), Counter()
    combos, examples, topics = defaultdict(set), {}, defaultdict(set)
    for profile in sorted(profiles, key=key):
        k = key(profile)
        person, pid, enrolled = k
        status = latest.get(k)
        degree = profile["degree"]
        if not status or status["degree"] != degree:
            raise ValueError(f"Unresolved status for {k!r}")
        state = status["status"]
        first, last = map(date.fromisoformat, (enrolled, status["observed_on"]))
        if first > last:
            raise ValueError("Status predates enrollment")
        terminal = last.isoformat()
        episode = hashlib.sha256(dump(k).encode()).hexdigest()[:24]
        rng = Random(f"{BATCH}:{episode}")
        catalog_rows = catalog_by_program[pid]
        tracks = {r["specialization"] for r in catalog_rows.values() if r.get("specialization")}
        track = profile.get("track") or (next(iter(tracks)) if len(tracks) == 1 else None)
        if profile.get("track") and tracks and track not in tracks:
            raise ValueError("Recorded track disagrees with catalog")
        rule = indexed_rules.get(MSC if degree == "master" else pid, {})
        source_hash = BSC_HASH if pid == BSC else MSC_HASH
        source_url = ("https://www.syllab.ir/_media/programs/bs-cse.pdf" if pid == BSC
                      else "https://www.syllab.ir/_media/programs/grad-cse.pdf")
        base = dict(person_id=person, degree_episode_id=episode, program_id=pid, enrolled_on=enrolled,
                    degree=degree, rule_version=f"national-1403:{source_hash}", course_source_sha256=source_hash,
                    course_source_url=source_url, generator="scripts.generate_academic_paths",
                    generator_version=VERSION, collection_batch=BATCH, data_classification="synthetic",
                    status_record_id=status["record_id"], episode_status=state,
                    rule_applicability="synthetic_1403_scenario_for_all_enrollment_cohorts")
        if track:
            base["track"] = track
            base["track_provenance"] = "preserved" if profile.get("track") else "existing_program_track"
        if profile.get("research_area"):
            base["research_area"] = profile["research_area"]
        if profile.get("matching_msc_program_id"):
            base["matching_msc_program_id"] = profile["matching_msc_program_id"]
        problem, items, selected = None, [], set()
        for completion in prior[k]:
            cid = completion["course_id"]
            course = catalog_rows.get(cid)
            if (not course or course["credits"] != completion["credits"] or cid in selected
                    or completion["degree_episode_id"] != episode
                    or not enrolled <= completion["completed_on"] <= terminal):
                raise ValueError("Historical completion disagrees with the episode or catalog")
            selected.add(cid)
        schedule = sorted({r["completed_on"] for r in prior[k]})
        for completion in prior[k]:
            items.append(dict(base, record_type=ATTEMPT,
                record_id=f"{episode}:attempt:{completion['course_id']}", course_id=completion["course_id"],
                catalog_program_id=pid, credits=completion["credits"], observed_on=completion["completed_on"],
                completed_on=completion["completed_on"],
                term_number=schedule.index(completion["completed_on"])+1, attempt_status="completed",
                completion_record_id=completion["record_id"], requirement_category=completion["requirement_category"],
                choice_group=completion["choice_group"]))
        if degree == "master":
            eligible = pool.get(pid, [])
            required = [r for r in eligible if r["course_type"] == "core_required"]
            valid_rule = (rule.get("source_document_sha256") == MSC_HASH and rule.get("fixed_course_catalog") is True
                          and [rule.get(x) for x in ("total_credits", "required_credits", "elective_credits",
                                                     "thesis_credits", "seminar_credits_stated_separately")]
                          == [32, 14, 12, 6, 2])
            if valid_rule and track and eligible:
                focus = rng.choice(eligible)["course_name_en"]
                topic = f"{rng.choice(['Empirical evaluation', 'Reproducibility study', 'Benchmark design', 'Comparative analysis'])}: {focus}"
                topics[pid].add(topic)
                if state == "graduated" and len(required) >= 4 and len(eligible) >= 8 and (last-first).days >= 365:
                    if selected:
                        raise ValueError("Graduate already has unreviewed prior completions")
                    core = rng.sample(required, 4)
                    used = {r["course_id"] for r in core}
                    elective = rng.sample([r for r in eligible if r["course_id"] not in used], 4)
                    for term, group in enumerate((core, elective), 1):
                        day = _dated(first, last, (0.34, 0.67)[term-1])
                        for course in group:
                            cid = course["course_id"]
                            selected.add(cid)
                            items.append(dict(base, record_type=ATTEMPT, record_id=f"{episode}:attempt:{cid}",
                                course_id=cid, catalog_program_id=pid, credits=3, observed_on=day,
                                completed_on=day, term_number=term, attempt_status="completed",
                                requirement_category="required_choice" if term == 1 else "elective",
                                choice_group="msc_required_specialty" if term == 1 else "msc_specialty_elective"))
                    seminar_day = _dated(first, last, 0.82)
                    items.extend([_component(base, "seminar", 2, seminar_day, "completed", [8]),
                                  _component(base, "thesis", 6, terminal, "completed", [8], topic=topic)])
                    if len(selected) != 8 or sum(r["credits"] for r in items) != 32:
                        raise ValueError("Invalid MSc graduation credits")
                else:
                    if state == "graduated":
                        problem = "no_complete_prerequisite_verified_msc_schedule"
                    items.extend([_component(base, "seminar", 2, terminal, "planned", [8]),
                                  _component(base, "thesis", 6, terminal, "planned", [8], topic=topic)])
            else:
                problem = "unverified_msc_rule_track_or_catalog"
        elif degree == "doctoral":
            problem = "advisor_selected_course_identities_and_prior_msc_completions_unresolved"
            if (rule.get("fixed_course_catalog") is False and rule.get("source_document_sha256") == MSC_HASH
                    and [rule.get(x) for x in ("total_credits", "minimum_specialized_courses",
                                              "specialized_course_credits_each", "maximum_thesis_credits")]
                    == [36, 4, 3, 24] and profile.get("research_area")):
                topic = f"{rng.choice(['Verification methods', 'Scalability study', 'Reproducible benchmarks', 'Formal analysis'])}: {profile['research_area']}"
                topics[pid].add(topic)
                # The 24-credit dissertation is a synthetic choice of the stated maximum.
                for name in ("individual_study_plan", "comprehensive_exam", "proposal", "dissertation"):
                    items.append(_component(base, name, 24 if name == "dissertation" else None,
                                            terminal, "planned", [12, 13],
                                            topic=topic if name == "dissertation" else None))
        elif pid == BSC:
            items.append(_component(base, "project", 3, terminal, "planned", [7]))
            if state == "graduated":
                problem = "general_education_ids_and_complete_bsc_choice_plan_unresolved"
        else:
            problem = "unverified_degree_rule"
        # One synthetic unfinished attempt in a subsequent term when the
        # recorded status leaves time after existing completions.
        if state in {"active", "withdrawn"} and (not schedule or schedule[-1] < terminal) and last > first:
            if pid == BSC:
                options = [catalog_rows[cid] for cid, deps in BSC_PREREQUISITES.items()
                           if cid in catalog_rows and cid not in selected and set(deps) <= selected
                           and catalog_rows[cid].get("source_document_sha256") == BSC_HASH]
            elif degree == "master" and problem is None and len(selected) < 4:
                options = [r for r in required if r["course_id"] not in selected]
            else:
                options = []
            if options:
                course = rng.choice(sorted(options, key=lambda row: row["course_id"]))
                cid = course["course_id"]
                items.append(dict(base, record_type=ATTEMPT, record_id=f"{episode}:attempt:{cid}",
                    course_id=cid, catalog_program_id=pid, credits=course["credits"], observed_on=terminal,
                    term_number=len(schedule)+1, attempt_status="withdrawn" if state == "withdrawn" else "in_progress",
                    requirement_category="required_choice" if degree == "master" else "fixed_required",
                    choice_group="msc_required_specialty" if degree == "master" else "fixed"))
        complete = degree == "master" and state == "graduated" and not problem
        scope = "complete" if complete else "partial"
        if problem:
            blockers[(pid, state, problem)] += 1
        counts[(pid, state, scope)] += 1
        combos[pid].add(tuple(sorted(selected)))
        path = dict(base, record_type=EPISODE, record_id=f"{episode}:academic-path",
                    path_completeness=scope, observed_on=terminal,
                    completed_catalog_course_count=len(selected))
        if problem:
            path["path_blocker"] = problem
        items = [path, *items]
        examples.setdefault((pid, state, scope), dict(person_id=person, episode_id=episode,
                                                       course_ids=sorted(selected)))
        rows.extend(items)
    ids = {r["record_id"] for r in rows}
    if len(ids) != len(rows):
        raise ValueError("Duplicate academic path record ID")
    return sorted(rows, key=lambda x: x["record_id"]), dict(
        counts=[dict(program=p, status=s, completeness=c, episodes=n, **examples[p,s,c])
                for (p,s,c),n in counts.items()],
        blocked=[dict(program=p, status=s, reason=r, episodes=n) for (p,s,r),n in blockers.items()],
        combinations={p:len(c) for p,c in combos.items()}, topic_diversity={p:len(t) for p,t in topics.items()},
        record_types=dict(Counter(r["record_type"] for r in rows)),
    )


def from_live(client, outcome_index):
    def outcomes(kind):
        return read(client, outcome_index, {"term": {"record_type": kind}})
    return generate_paths(outcomes("student_profile"), outcomes("student_status"), outcomes("completed_course"),
                          read(client, CATALOG, {"term": {"record_type": "course_membership"}}),
                          read(client, RULES, {"term": {"data_classification": "real"}}))
