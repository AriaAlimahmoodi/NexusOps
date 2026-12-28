"""Extend the pinned synthetic academic release under the national 1403 scenario."""
import hashlib
import re
from collections import Counter, defaultdict
from datetime import date, timedelta
from random import Random
from typing import Any

from scripts.generate_academic_paths import (
    ATTEMPT, BSC, BSC_HASH, COMPONENT, EPISODE, MSC, MSC_HASH, _component,
    _dated, _no_prerequisites, generate_paths,
)
from scripts.generate_completed_courses import BSC_PREREQUISITES, dump, key
from scripts.generate_student_outcomes_iran_ce import add_months, generate, load_main_config, validate

BATCH = "synthetic-iran-ce-academic-paths-v2"
TRACKS = {
    "artificial_intelligence": 334, "computer_architecture": 334, "computer_networks": 333,
    "secure_computing": 333, "data_science": 333, "internet_of_things": 333,
}
# bs-cse.pdf tables 2–6. Only the listed elective subset is sampled.
FIXED = {**BSC_PREREQUISITES, "CSE-107": ("CSE-102",), "CSE-120": ("CSE-107",)}
CHOICES = {
    201: (110,), 202: (108,), 203: (110,), 204: (106,), 205: (110,), 206: (106, 111),
    207: (110, "SCI-104"), 208: ("SCI-103",), 209: (121,), 210: (114, 111), 211: ("SCI-104",),
    212: (113, 108), 213: (121,), 214: (113, 111),
}
ELECTIVES = {301: (110,), 303: (121,), 304: (121,), 305: (115, 116), 306: (106,), 313: (104,),
             319: (110,), 320: (110, "SCI-104"), 321: (103,)}
PROFESSIONAL = {401: (), 402: (106,), 403: (120,)}
LEGACY_FIELDS = ("record_id", "person_id", "program_id", "degree", "enrolled_on", "observed_on",
                 "record_type", "data_classification", "collection_batch", "generator_version", "generator")
PATH_FIELDS = ("person_id", "program_id", "degree", "enrolled_on", "degree_episode_id", "status_record_id",
               "episode_status", "rule_version", "rule_applicability", "course_source_sha256", "course_source_url",
               "track", "track_provenance", "research_area", "matching_msc_program_id")


def _deps(values):
    return tuple(f"CSE-{x}" if isinstance(x, int) else x for x in values)


def _attempt(base, course, term, day, category, group) -> dict[str, Any]:
    cid = course["course_id"]
    return dict(base, record_type=ATTEMPT, record_id=f"{base['degree_episode_id']}:attempt:{cid}",
                catalog_program_id=course["program_id"], course_id=cid, credits=course["credits"],
                observed_on=day, completed_on=day, term_number=term, attempt_status="completed",
                requirement_category=category, choice_group=group)


def _bsc(path, catalog, rng):
    base = _base(path)
    if len(FIXED) != 32:
        raise ValueError("Unexpected fixed BSc inventory")
    subjects = {cid: (deps, "fixed_required", "basic" if cid.startswith("SCI-") else "fixed_specialist")
                for cid, deps in FIXED.items()}
    for n in rng.sample(sorted(CHOICES), 7):
        subjects[f"CSE-{n}"] = _deps(CHOICES[n]), "required_choice", "mandatory_choice"
    for n in rng.sample(sorted(ELECTIVES), 3):
        subjects[f"CSE-{n}"] = _deps(ELECTIVES[n]), "required_choice", "specialist_elective"
    subjects["CSE-327"] = ("CSE-112",), "required_choice", "specialist_elective"
    for n, prerequisites in PROFESSIONAL.items():
        subjects[f"CSE-{n}"] = _deps(prerequisites), "fixed_required", "professional"
    expected = {"basic":20,"fixed_specialist":59,"mandatory_choice":21,"specialist_elective":10,"professional":5}
    actual = Counter()
    for cid, (_, _, group) in subjects.items():
        row = catalog[cid]
        category = {"basic":"foundation","fixed_specialist":"core_required","mandatory_choice":"core_required",
                    "specialist_elective":"specialized_elective","professional":"employability"}[group]
        if row["source_document_sha256"] != BSC_HASH or row["course_type"] != category:
            raise ValueError("BSc catalog provenance or category drift")
        actual[group] += row["credits"]
    if actual != expected or catalog["CSE-327"]["credits"] != 1:
        raise ValueError(f"BSc official credits drifted: {actual}")
    start, end = map(date.fromisoformat, (path["enrolled_on"], path["observed_on"]))
    remaining, done, rows = set(subjects), set(), []
    for term in range(1,9):
        day = _dated(start,end,term/8)
        # Two general units per modeled selection, spread over the first six terms.
        general = [i for i in range(1,12) if (i+1)//2 == term]
        capacity = 20 - 2*len(general) - (3 if term == 8 else 0)
        available = sorted(cid for cid in remaining if set(subjects[cid][0]) <= done
                           and (cid != "CSE-107" or term > 1))
        rng.shuffle(available)
        # Prioritize the longest remaining dependency chains to finish by term 8.
        def unlock_depth(cid):
            return max((1 + unlock_depth(other) for other in remaining if cid in subjects[other][0]), default=0)
        ready = []
        for cid in sorted(available,key=unlock_depth,reverse=True):
            credits = catalog[cid]["credits"]
            if credits <= capacity:
                capacity -= credits
                ready.append(cid)
                _, category, group = subjects[cid]
                rows.append(_attempt(base,catalog[cid],term,day,category,group))
        done.update(ready)
        remaining.difference_update(ready)
        for n in general:
            row: dict[str, Any] = _component(base,f"general_selection_{n:02}",2,day,"completed",[7])
            row.update(component_type="synthetic_general_education_selection", term_number=term,
                       requirement_category="fixed_required", choice_group="general_education",
                       selection_provenance=("synthetic_general_english_prerequisite" if n==1 else
                                             "synthetic_two_credit_slot_for_official_22_credit_category"))
            rows.append(row)
    if remaining:
        raise ValueError(f"BSc schedule exceeded eight terms: {sorted(remaining)}")
    project: dict[str, Any] = _component(base,"project",3,end.isoformat(),"completed",[7])
    project.update(term_number=8,requirement_category="fixed_required",choice_group="project")
    rows.append(project)
    if sum(r["credits"] for r in rows) != 140:
        raise ValueError("BSc path does not total 140")
    return rows


def _base(path):
    return {**{k:path[k] for k in PATH_FIELDS if k in path}, "data_classification":"synthetic",
            "collection_batch":BATCH,"generator":"scripts.generate_academic_paths_v2","generator_version":"2.0.0"}


def _master_config(catalog):
    config = load_main_config()
    return {**config, "version":"3.0.0", "batch":"synthetic-iran-ce-six-msc-v1", "seed":20261212,
            "id_prefix":"ir-ce-syn-person-main-v2", "program_quotas":{f"{MSC}_{k}":v for k,v in TRACKS.items()},
            "programs":[dict(program_id=f"{MSC}_{k}",people=v,degree="master",courses={},
                document="grad-cse.pdf",sha256=MSC_HASH) for k,v in TRACKS.items()]}


def _doctorate(path, profile, catalog, rules, eligible_by_program, qualifying_count, rng):
    bachelor = date.fromisoformat(path["enrolled_on"])
    end = date.fromisoformat(path["observed_on"])
    pid = profile.get("matching_msc_program_id")
    options = eligible_by_program.get(pid, [])
    legal = [r for r in options if r["course_type"] == "core_required"]
    rule = next((r for r in rules if r["program_id"] == path["program_id"]), {})
    if (rule.get("source_document_sha256") != MSC_HASH or rule.get("fixed_course_catalog") is not False
            or tuple(rule.get(f) for f in ("total_credits","minimum_specialized_courses",
                "specialized_course_credits_each","maximum_thesis_credits")) != (36,4,3,24)
            or not profile.get("research_area") or len(legal) < 6 or not 4 <= qualifying_count <= 6):
        raise ValueError("Doctoral source, research area or qualifying-course rule unresolved")
    prior_end = bachelor - timedelta(days=30)
    prior_start = add_months(prior_end,-24)
    person = path["person_id"]
    profile_msc = dict(person_id=person,program_id=pid,degree="master",enrolled_on=prior_start.isoformat(),
                       observed_on=prior_start.isoformat(),record_type="student_profile")
    episode = hashlib.sha256(dump(key(profile_msc)).encode()).hexdigest()[:24]
    profile_msc.update(record_id=f"{episode}:prior-profile",data_classification="synthetic",
                       collection_batch=BATCH,generator="scripts.generate_academic_paths_v2",generator_version="2.0.0")
    status_msc = dict(profile_msc,record_id=f"{episode}:prior-status",record_type="student_status",
                      observed_on=prior_end.isoformat(),status="graduated",
                      term_anchor_on=prior_end.isoformat(),elapsed_enrollment_days=(prior_end-prior_start).days)
    # Prior history is stored under separate record types to keep the original
    # cohort status and employment aggregations scoped as before.
    msc_rule = next((r for r in rules if r["program_id"]==MSC),{})
    if (msc_rule.get("source_document_sha256")!=MSC_HASH or msc_rule.get("fixed_course_catalog") is not True
            or tuple(msc_rule.get(f) for f in ("total_credits","required_credits","elective_credits",
                "thesis_credits","seminar_credits_stated_separately")) != (32,14,12,6,2)):
        raise ValueError("Prior MSc rule drift")
    core = rng.sample(legal,4)
    specialist_electives = [r for r in options if r["course_type"]=="specialized_elective"]
    elective = rng.sample(specialist_electives,4)
    prior_core = {r["course_id"] for r in core}
    used = prior_core | {r["course_id"] for r in elective}
    prior_base = _base(dict(profile_msc,degree_episode_id=episode,episode_status="graduated",
        status_record_id=status_msc["record_id"],track=core[0]["specialization"],
        track_provenance="existing_matching_msc_program",rule_version=f"national-1403:{MSC_HASH}",
        rule_applicability=path["rule_applicability"],course_source_sha256=MSC_HASH,
        course_source_url=path["course_source_url"]))
    history: list[dict[str, Any]] = [dict(prior_base,record_type=EPISODE,record_id=f"{episode}:academic-path",
                      observed_on=prior_end.isoformat(),path_completeness="complete",completed_catalog_course_count=8)]
    for term,group in enumerate((core,elective),1):
        day = _dated(prior_start,prior_end,(0.34,0.67)[term-1])
        history.extend(_attempt(prior_base,r,term,day,"required_choice" if term==1 else "elective",
                               "msc_required_specialty" if term==1 else "msc_specialty_elective") for r in group)
    history.extend([dict(_component(prior_base,"seminar",2,_dated(prior_start,prior_end,0.82),"completed",[8])),
                    dict(_component(prior_base,"thesis",6,prior_end.isoformat(),"completed",[8],
                               topic=f"Synthetic prior research in {rng.choice(core)['course_name_en']}"))])
    if len(used)!=8 or sum(r.get("credits",0) for r in history)!=32:
        raise ValueError("Prior MSc did not satisfy its own requirements")
    available = [r for r in specialist_electives if r["course_id"] not in used]
    more_core = [r for r in legal if r["course_id"] not in used]
    prior_qualifying = {r["course_id"] for r in legal} & used
    additional = max(0, qualifying_count-len(prior_qualifying))
    chosen = rng.sample(more_core,additional)
    chosen += rng.sample([r for r in available if r not in chosen],4-len(chosen))
    qualifying = sorted(prior_qualifying | ({r["course_id"] for r in chosen} & {r["course_id"] for r in legal}))
    if len(qualifying)!=qualifying_count or end < add_months(bachelor,36):
        raise ValueError("Doctoral qualifying credits or chronology failed")
    base = _base(path)
    base.update(linked_prior_episode_id=episode, advisor_plan_provenance="synthetic_advisor_approval_scenario",
                qualifying_course_ids=qualifying)
    rows = [_attempt(base,r,1+i//2,_dated(bachelor,end,(0.14,0.27)[i//2]),"required_choice","phd_advisor_coursework")
            for i,r in enumerate(chosen)]
    topic = f"{rng.choice(['Formal assurance','Scalable verification','Robust scheduling','Reproducible evaluation'])}: {profile['research_area']} / {rng.choice(chosen)['course_name_en']}"
    proposal = min(add_months(bachelor,23), date.fromisoformat(_dated(bachelor,end,0.44)))
    exam = min(proposal-timedelta(days=1),date.fromisoformat(_dated(bachelor,end,0.34)))
    if not date.fromisoformat(rows[-1]["completed_on"]) < exam < proposal < end:
        raise ValueError("Doctoral proposal or comprehensive examination chronology")
    for name,status,credits,day in (("individual_study_plan","approved",None,_dated(bachelor,end,0.04)),
            ("comprehensive_exam","passed",None,exam.isoformat()),("proposal","approved",None,proposal.isoformat()),
            ("dissertation","completed",24,end.isoformat())):
        rows.append(_component(base,name,credits,day,status,[12,13],
                               topic=topic if name=="dissertation" else None))
    if sum(r.get("credits",0) for r in rows)!=36 or used & {r["course_id"] for r in chosen}:
        raise ValueError("PhD credits or double counting failed")
    return base, rows, [dict(r,history_provenance="synthetic_prior_msc") for r in history] + [
        dict(profile_msc,record_type="academic_prior_profile",history_provenance="synthetic_prior_msc"),
        dict(status_msc,record_type="academic_prior_status",history_provenance="synthetic_prior_msc"),
    ]


def extend(existing, catalog, rules):
    catalog, rules = list(catalog), list(rules)
    profiles, outcomes = {}, {}
    paths, preserved = [], []
    for row in existing:
        kind = row["record_type"]
        if kind == "student_profile":
            profiles[key(row)] = row
        if kind == "graduate_outcome" and row.get("horizon_months")==0:
            outcomes[key(row)] = row
        if kind == EPISODE and row["episode_status"]=="graduated" and row["path_completeness"]=="partial":
            paths.append(row)
        preserved.append(row)
    if len(profiles)!=12000 or Counter(r["degree"] for r in paths)!=dict(bachelor=6374,doctoral=427):
        raise ValueError("Unexpected academic baseline")
    candidates = defaultdict(list)
    bsc = {}
    for row in catalog:
        pid = row["program_id"]
        if pid == BSC:
            bsc[row["course_id"]] = row
        if (pid.startswith(MSC+"_") and row["source_document_sha256"]==MSC_HASH and row["credits"]==3
                and row["course_type"] in {"core_required","specialized_elective"} and _no_prerequisites(row)):
            candidates[pid].append(row)
    candidates = {p:sorted(rs,key=lambda r:r["course_id"]) for p,rs in candidates.items()}
    replacements, additions = set(), []
    for path in sorted(paths,key=key):
        identity = key(path)
        rng = Random(f"{BATCH}:{path['degree_episode_id']}")
        base = _base(path)
        if path["degree"]=="bachelor":
            segment = _bsc(path,bsc,rng)
        else:
            base,segment,history = _doctorate(path,profiles[identity],catalog,rules,candidates,
                outcomes[identity]["completed_matching_msc_required_courses_msc_phd"],rng)
            additions.extend(history)
        additions.extend(segment)
        replacements.update(r["record_id"] for r in segment if r["record_type"]==COMPONENT)
        replacements.add(path["record_id"])
        additions.append(dict(base,record_id=path["record_id"],record_type=EPISODE,
                              path_completeness="complete",observed_on=path["observed_on"],
                              completed_catalog_course_count=sum(r["record_type"]==ATTEMPT for r in segment)))
    config = _master_config(catalog)
    generated = list(generate(config))
    from tools.datasets.student_outcomes import outcomes_mapping
    # Existing validator's catalog/version contract and timeline checks.
    new_profiles = {key(r):r for r in generated if r["record_type"]=="student_profile"}
    statuses = [r for r in generated if r["record_type"]=="student_status"]
    latest = {key(r):r for r in sorted(statuses,key=lambda r:r["observed_on"])}
    legacy = []
    for k, last in sorted(latest.items()):
        if last["status"]=="graduated":
            continue
        start = date.fromisoformat(last["enrolled_on"])
        cutoff = date.fromisoformat(last["observed_on"])
        elapsed = [term for term in (1,2) if add_months(start,6*term)<=cutoff]
        choices = [r for r in candidates[last["program_id"]] if r["course_type"]=="core_required"]
        ep = hashlib.sha256(dump(k).encode()).hexdigest()[:24]
        rng = Random(f"{BATCH}:{ep}:partial")
        for term, course in zip(elapsed,rng.sample(choices,len(elapsed))):
            legacy.append(dict(record_type="completed_course",record_id=f"{ep}:completed_course:{course['course_id']}",
                person_id=k[0],program_id=k[1],enrolled_on=k[2],degree="master",degree_episode_id=ep,
                course_id=course["course_id"],credits=3,completed_on=add_months(start,term*6).isoformat(),
                observed_on=last["observed_on"],status_record_id=last["record_id"],completion_status="completed",
                track=course["specialization"],requirement_category="required_choice",choice_group="msc_required_specialty",
                course_source_sha256=MSC_HASH,course_source_url=course["source_url"],rule_version=f"national-1403:{MSC_HASH}",
                data_classification="synthetic",collection_batch=BATCH,generator="scripts.generate_academic_paths_v2",
                generator_version="2.0.0"))
    new_paths, _ = generate_paths(new_profiles.values(),statuses,legacy,catalog,rules)
    if any(r["record_type"]==EPISODE and r["episode_status"]=="graduated" and r["path_completeness"]!="complete"
           for r in new_paths):
        raise ValueError("A new MSc graduate lacks a verified complete path")
    programs = {r["program_id"]:r for r in config["programs"]}
    feedback_ids = set()
    for attempt in new_paths:
        if attempt["record_type"]!=ATTEMPT or attempt["attempt_status"]!="completed":
            continue
        k = key(attempt)
        observed = max(attempt["completed_on"], config["window_start"])
        if k in feedback_ids or observed>=latest[k]["observed_on"]:
            continue
        feedback_ids.add(k)
        cid = attempt["course_id"]
        programs[k[1]]["courses"][cid] = []
        prior = new_profiles[k]
        generated.append({**{f:prior[f] for f in LEGACY_FIELDS}, "record_type":"course_feedback",
            "record_id":f"{k[0]}:course_feedback:{cid}","course_id":cid,"observed_on":observed,
            "feedback_term_id":f"{observed[:4]}-{'H1' if int(observed[5:7])<=6 else 'H2'}",
            "satisfaction_score":Random(f"{BATCH}:{k[0]}:feedback").randint(1,5)})
    validate(generated,config,outcomes_mapping())
    additions.extend(generated)
    additions.extend(legacy)
    additions.extend(new_paths)
    rep = {r["record_id"] for r in preserved} & replacements
    result = []
    for r in preserved:
        if r["record_id"] in rep:
            continue
        if (r["record_type"]==COMPONENT and r["degree"]=="doctoral"
                and r["episode_status"] in {"active","withdrawn"}):
            root = profiles[key(r)]
            component = r["component_type"]
            status = r["component_status"]
            if component=="individual_study_plan" and root.get("advisor_reviewed_plan") is True:
                status = "research_area_reviewed_course_selection_pending"
            elif r["episode_status"]=="withdrawn":
                status = "not_reached_before_withdrawal"
            elif date.fromisoformat(r["observed_on"])>=add_months(date.fromisoformat(r["enrolled_on"]),24):
                status = "pending_verified_coursework_or_milestone"
            if status!=r["component_status"]:
                r = dict(r,component_status=status,collection_batch=BATCH,
                         generator="scripts.generate_academic_paths_v2",generator_version="2.0.0")
                rep.add(r["record_id"])
        result.append(r)
    result.extend(additions)
    if len({r["record_id"] for r in result}) != len(result):
        raise ValueError("Stable record ID collision")
    if len({r["person_id"] for r in generated}) != 2000:
        raise ValueError("New person quota mismatch")
    return sorted(result,key=lambda r:r["record_id"]), len(rep)
