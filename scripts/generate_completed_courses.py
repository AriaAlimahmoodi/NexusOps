"""Reproduce synthetic partial paths from published status and curriculum snapshots."""
import hashlib
import json
import re
from collections import Counter, defaultdict
from datetime import date
from random import Random

from scripts.generate_student_outcomes_iran_ce import add_months

VERSION = "1.0.0"
SEED = 20261211
TYPE = "completed_course"
BATCH = "synthetic-iran-ce-completed-courses-v1"
BSC = "iran_national_computer_engineering_bsc"
MSC = "iran_national_computer_engineering_msc"
BSC_HASH = "4408feb09daf981e6006e1f10f7c690678fc91831c8a80a58361f894892e5a67"
MSC_HASH = "e890eedc2e85eef33c4a9352a0e01d2cc8340e14df4d87b923cf835c2d0c75bd"
# bs-cse.pdf tables 2–3, pp. 14–15. Restrict generation to these
# prerequisite chains. Concurrent requirements are treated as prior completion.
BSC_PREREQUISITES = {
    "SCI-101": (), "SCI-102": ("SCI-101",), "SCI-103": ("SCI-102",),
    "SCI-104": ("SCI-101",), "SCI-105": (), "SCI-106": ("SCI-105",),
    "SCI-107": ("SCI-106",), "SCI-108": (), "CSE-101": (), "CSE-102": (),
    "CSE-103": (), "CSE-104": (), "CSE-105": ("CSE-104",),
    "CSE-106": ("CSE-101",), "CSE-108": ("SCI-106", "SCI-103"),
    "CSE-109": ("CSE-108",), "CSE-110": ("CSE-103", "CSE-106"),
    "CSE-111": ("CSE-104",), "CSE-112": ("CSE-111", "CSE-105"),
    "CSE-113": ("CSE-111",), "CSE-114": ("CSE-110",),
    "CSE-115": ("SCI-102",), "CSE-116": ("CSE-110", "SCI-104"),
    "CSE-117": ("CSE-111",), "CSE-118": ("CSE-110", "CSE-111"),
    "CSE-119": ("CSE-118",), "CSE-121": ("CSE-110",),
    "CSE-122": ("CSE-110", "CSE-118"), "CSE-123": ("CSE-122",),
    "CSE-124": ("CSE-122",),
}


def key(row):
    return tuple(row[k] for k in ("person_id", "program_id", "enrolled_on"))


def dump(row):
    return json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def read(client, index, query, fields=None):
    from elasticsearch.helpers import scan
    body = {"query": query}
    if fields:
        body["_source"] = fields
    return (h["_source"] for h in scan(client, index=index, query=body,
                                      allow_partial_search_results=False))


def generate(profiles, statuses, catalog, rules):
    latest, identities = {}, set()
    for row in statuses:
        k = key(row)
        if k not in latest or row["observed_on"] > latest[k]["observed_on"]:
            latest[k] = row
        elif row["observed_on"] == latest[k]["observed_on"] and row != latest[k]:
            raise ValueError(f"Ambiguous status for {k!r}")
    programs = defaultdict(dict)
    for row in catalog:
        bucket = programs[row["program_id"]]
        if row["course_id"] in bucket:
            raise ValueError("Duplicate national course identity")
        bucket[row["course_id"]] = row
    rules = {r["program_id"]: r for r in rules}
    msc_rule = rules.get(MSC, {})
    msc_supported = (msc_rule.get("source_document_sha256") == MSC_HASH
                     and msc_rule.get("fixed_course_catalog") is True
                     and msc_rule.get("required_credits") == 14)
    rows, skipped, examples = [], Counter(), {}
    combos, frequencies, people = defaultdict(set), defaultdict(Counter), Counter()
    for profile in sorted(profiles, key=key):
        k = key(profile)
        person, pid, enrolled = k
        if k in identities:
            raise ValueError(f"Duplicate episode {k!r}")
        identities.add(k)
        degree = profile["degree"]
        end = latest.get(k)
        status = end["status"] if end else "unknown"
        reason = None
        if not end or end.get("degree") != degree:
            reason = "unresolved_status"
        elif degree == "doctoral":
            reason = "no_fixed_doctoral_catalog_or_advisor_course_plan"
        elif status == "graduated":
            reason = ("bsc_general_requirements_and_project_not_fully_keyed" if pid == BSC
                      else "msc_seminar_and_thesis_not_keyed")
        elif status not in {"active", "withdrawn"}:
            reason = "unresolved_status"
        if reason or end is None:
            skipped[(pid, status, reason or "unresolved_status")] += 1
            continue
        start, stop = map(date.fromisoformat, (enrolled, end["observed_on"]))
        if start > stop:
            raise ValueError("Observation precedes enrollment")
        eligible = {}
        for cid, course in programs[pid].items():
            if course.get("study_level") != degree or type(course.get("credits")) is not int:
                continue
            if pid == BSC and course.get("source_document_sha256") == BSC_HASH and cid in BSC_PREREQUISITES:
                expected_category = "foundation" if cid.startswith("SCI-") else "core_required"
                if course.get("course_type") == expected_category:
                    eligible[cid] = BSC_PREREQUISITES[cid]
            elif (degree == "master" and msc_supported and pid.startswith(MSC + "_")
                  and course.get("course_type") == "core_required" and course["credits"] == 3
                  and course.get("source_document_sha256") == MSC_HASH):
                header = course.get("syllabus_text_fa", "").splitlines()[:30]
                markers = ("پیش‌نیاز", "هم‌نیاز")
                normalized = [re.sub(r"\s+", "", line).replace("\u200c", "") for line in header]
                if all(any(re.search(r"[−–-].*" + marker.replace("\u200c", "") + ":", line)
                           for line in normalized) for marker in markers):
                    eligible[cid] = ()
        if not eligible:
            skipped[(pid, status, "no_verified_course_options")] += 1
            continue
        episode = hashlib.sha256(dump(k).encode()).hexdigest()[:24]
        rng = Random(f"{SEED}:{episode}")
        completed = {}
        term = 1
        while (day := add_months(start, term * 6)) <= stop:
            term += 1
            available = [cid for cid, prereqs in sorted(eligible.items())
                         if cid not in completed and set(prereqs) <= completed.keys()]
            if degree == "master":
                # This partial model samples only from the required-specialty pool.
                width = min(rng.randint(1, 2), 3 - len(completed))
            else:
                width = rng.randint(2, 4)
            for cid in rng.sample(available, min(len(available), width)):
                completed[cid] = day.isoformat()
            if not available or width <= 0:
                break
        if not completed:
            skipped[(pid, status, "no_elapsed_synthetic_term")] += 1
            continue
        combos[pid].add(tuple(sorted(completed)))
        frequencies[pid].update(completed.keys())
        people[(pid, status)] += 1
        examples.setdefault((pid, status), dict(person_id=person, courses=completed))
        for cid, day in completed.items():
            course = programs[pid][cid]
            if any(completed[dep] >= day for dep in eligible[cid]):
                raise ValueError("Prerequisite is not earlier than completion")
            rows.append(dict(
                record_id=f"{episode}:{TYPE}:{cid}", person_id=person, program_id=pid,
                enrolled_on=enrolled, degree=degree, record_type=TYPE, observed_on=end["observed_on"],
                completed_on=day, completion_status="completed", degree_episode_id=episode,
                status_record_id=end["record_id"], course_id=cid, credits=course["credits"],
                track=course.get("specialization") or "general",
                requirement_category="required_choice" if degree == "master" else "fixed_required",
                choice_group="msc_required_specialty" if degree == "master" else "fixed",
                course_source_sha256=course["source_document_sha256"], course_source_url=course["source_url"],
                rule_version=f"national-1403:{course['source_document_sha256']}",
                data_classification="synthetic", collection_batch=BATCH,
                generator="scripts.generate_completed_courses", generator_version=VERSION,
            ))
    if latest.keys() - identities:
        raise ValueError("Status without a corresponding profile episode")
    if len({r["record_id"] for r in rows}) != len(rows):
        raise ValueError("Duplicate generated record ID")
    summary = dict(
        combinations={k: len(v) for k, v in combos.items()}, course_frequencies=dict(frequencies),
        supported=[dict(program=p, status=s, people=n, **examples[p, s]) for (p,s),n in people.items()],
        skipped=[dict(program=p, status=s, reason=r, people=n) for (p,s,r),n in skipped.items()],
        records=len(rows),
    )
    return sorted(rows, key=lambda x: x["record_id"]), summary


def from_live(client, outcome_index):
    def outcomes(kind):
        return read(client, outcome_index, {"term": {"record_type": kind}},
                    ["person_id", "program_id", "enrolled_on", "observed_on", "degree", "status", "record_id"])
    return generate(
        outcomes("student_profile"), outcomes("student_status"),
        read(client, "curriculum_catalog_national_real", {"term": {"record_type": "course_membership"}}),
        read(client, "curriculum_program_rules_national_real", {"term": {"data_classification": "real"}}),
    )
