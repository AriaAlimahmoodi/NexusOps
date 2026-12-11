"""Prepare mandatory curriculum coverage from national catalog and review inputs."""
import re
from collections import defaultdict

from elasticsearch.helpers import scan

from tools.computational_engine.curriculum import (
    METRIC_REGISTRY, SCOPE_FIELDS, compute_curriculum_coverage,
)
from tools.computational_engine.skill_ids import canonical

CATALOG = "curriculum_catalog_national_real"
RULES = "curriculum_program_rules_national_real"
EVIDENCE = "course_skill_evidence_real"
ACCEPTED_MENTION = "explicit_textual_mention"
TRACK_CATEGORIES = {"core_required", "foundation", "required"}
BSC_PROGRAM_ID = "iran_national_computer_engineering_bsc"
BSC_SOURCE_SHA256 = "4408feb09daf981e6006e1f10f7c690678fc91831c8a80a58361f894892e5a67"
# bs-cse.pdf pp. 14–16, tables 2–4, in table order.
BSC_TABLES = (
    (14, "SCI", 101, "foundation", (3, 3, 3, 3, 3, 3, 1, 1)),
    (15, "CSE", 101, "core_required", (3, 1, 3, 3, 1, 3, 2, 3, 1, 3, 3, 1,
                                       3, 3, 3, 3, 3, 3, 1, 3, 3, 3, 1, 3)),
    (16, "CSE", 201, "core_required", (3,) * 14),
)
DEGREES = {
    "bachelor": r"کارشناسی(?!\s*ارشد)|\bbachelor\b",
    "master": r"ارشد|\bmaster\b",
    "doctoral": r"دکتری|\bdoctoral\b",
}


def _key(row):
    return row["program_id"], row["course_id"]


def reconcile_bsc_catalog(courses, result):
    observed = {row["course_id"]: row for row in courses}
    fixed, pool, mismatches = [], [], []
    for page, prefix, start, category, credits in BSC_TABLES:
        for number, credit in enumerate(credits, start):
            cid = f"{prefix}-{number}"
            (pool if page == 16 else fixed).append(cid)
            row = observed.get(cid)
            if not row or (row.get("course_type"), row.get("credits"),
                           row.get("source_document_sha256")) != (category, credit, BSC_SOURCE_SHA256):
                mismatches.append(cid)
    mismatches.extend(set(result["catalog_candidate_ids"]) - set(fixed) - set(pool))
    reviewed_matches = set(result["candidate_ids_with_skill"])
    fixed_hits = sorted(reviewed_matches.intersection(fixed))
    return {
        "source_document": "bs-cse.pdf", "source_document_sha256": BSC_SOURCE_SHA256,
        "fixed_table_pages": [14, 15], "selection_table_page": 16,
        "catalog_matches_official_tables": not mismatches,
        "table_mismatch_course_ids": sorted(mismatches),
        "fixed_table_course_ids": fixed, "fixed_table_credits": 79,
        "selection_pool_course_ids": pool, "selection_required_courses": 7,
        "selection_required_credits": 21,
        "fixed_table_ids_without_reviewed_evidence": sorted(set(fixed) & set(result["candidate_ids_without_reviewed_evidence"])),
        "observed_fixed_matches": fixed_hits,
        "observed_fixed_match_credits": None if mismatches else sum(observed[cid]["credits"] for cid in fixed_hits),
    }


def prepare_coverage(courses, witnesses, *, scope, skill_id, required_ids):
    """Keep unknown evidence out of the computation and preserve reviewed empties."""
    catalog = {}
    for row in courses:
        key = _key(row)
        if key in catalog:
            raise ValueError(f"Duplicate catalog course identity: {key!r}")
        catalog[key] = row
    accepted = defaultdict(set)
    reviewed_empty = set()
    orphan_count = 0
    for witness in witnesses:
        if witness.get("review_status") != "approved":
            continue
        key = _key(witness)
        if key not in catalog:
            orphan_count += 1
            continue
        if witness.get("term_status") == ACCEPTED_MENTION and witness.get("skill_id"):
            accepted[key].add(witness["skill_id"])
        elif witness.get("term_status") == "reviewed_empty" and not witness.get("skill_id"):
            reviewed_empty.add(key)
    vocabulary = sorted({skill for skills in accepted.values() for skill in skills})
    required = set(required_ids or [])
    if required_ids is not None and (len(required) != len(required_ids) or not required):
        raise ValueError("Invalid required course inventory")
    scoped = {key[1]: row for key, row in catalog.items() if key[0] == scope["program_id"]}
    candidates = sorted(cid for cid, row in scoped.items() if row["course_type"] in TRACK_CATEGORIES)

    def unknown(cid):
        key = (scope["program_id"], cid)
        return key not in accepted and key not in reviewed_empty

    missing = sorted(required - scoped.keys())
    unresolved = sorted(cid for cid in required if cid not in scoped or unknown(cid))
    missing_credits = sorted(cid for cid in required & scoped.keys() if scoped[cid].get("credits") is None)
    observed = sorted(cid for cid in candidates if skill_id in accepted.get((scope["program_id"], cid), ()))
    if required_ids is None:
        reason = "unverified_required_course_inventory"
    elif unresolved:
        reason = "unknown_required_course_evidence"
    elif skill_id not in vocabulary:
        reason = "skill_not_in_reviewed_vocabulary"
    else:
        reason = None
    if reason:
        indicators = {
            name: metric.evaluate(None, len(required) if required_ids and not missing
                                  and name == "mandatory_course_coverage" else None, reason)
            for name, metric in METRIC_REGISTRY.items()
        }
    else:
        records = [
            {**row, "course_type": "required", "skills": sorted(accepted.get((scope["program_id"], cid), ()))}
            for cid, row in scoped.items() if cid in required
        ]
        indicators = compute_curriculum_coverage(
            records, scope=scope, skill_id=skill_id, skill_vocabulary=vocabulary,
            expected_required_course_ids=sorted(required),
        )
    return dict(
        indicators=indicators, required_course_ids=sorted(required) if required_ids is not None else None,
        unresolved_required_course_ids=unresolved if required_ids is not None else None,
        missing_required_catalog_ids=missing, missing_credit_course_ids=missing_credits,
        catalog_candidate_ids=candidates, candidate_ids_without_reviewed_evidence=[cid for cid in candidates if unknown(cid)],
        candidate_ids_with_skill=observed, ignored_orphan_evidence_rows=orphan_count,
        reviewed_vocabulary_contains_skill=skill_id in vocabulary,
        limitation=reason,
    )


def _read(client, index, filters, fields):
    return [hit["_source"] for hit in scan(
        client, index=index, allow_partial_search_results=False,
        query={"query": {"bool": {"filter": filters}}, "_source": fields},
    )]


def _normalized(text):
    return re.sub(r"[ِٔ]", "", canonical(text or ""))


def _resolve(question, programs):
    q = _normalized(question)
    exact = [pid for pid in programs if re.search(r"(?<!\w)" + re.escape(pid) + r"(?!\w)", q)]
    if exact:
        return exact
    levels = {degree for degree, pattern in DEGREES.items() if re.search(pattern, q)}
    if len(levels) > 1:
        return []
    eligible = {pid: row for pid, row in programs.items()
                if not levels or row["study_level"] in levels}
    named = [pid for pid, row in eligible.items()
             if any(_normalized(value) in q for value in (row.get("specialization_fa"), row.get("specialization"))
                    if value)]
    return named or list(eligible)


def national_mandatory_coverage(client, question, skill):
    courses = _read(client, CATALOG, [{"term": {"record_type": "course_membership"}}],
                    [*SCOPE_FIELDS, "course_id", "course_type", "credits", "specialization", "specialization_fa",
                     "source_document_sha256"])
    rules = _read(client, RULES, [{"term": {"data_classification": "real"}}],
                  ["program_id", "degree_level", "fixed_course_catalog", "required_credits",
                   "minimum_specialized_courses", "requirements_source_pdf_pages", "source_document_sha256",
                   "required_course_ids"])
    programs = {}
    for row in courses:
        pid = row["program_id"]
        if pid in programs and any(row[field] != programs[pid][field] for field in SCOPE_FIELDS):
            raise ValueError(f"Inconsistent scope for catalog program {pid!r}")
        programs[pid] = row
    for rule in rules:
        if rule["degree_level"] == "doctoral":
            programs.setdefault(rule["program_id"], {
                "program_id": rule["program_id"], "study_level": "doctoral", "major": "مهندسی و علم کامپیوتر",
            })
    choices = _resolve(question, programs)
    base = dict(sources=[CATALOG, RULES, EVIDENCE], skill_id=skill, metric_version="1.0.0")
    if len(choices) != 1:
        reason = "unresolved_program_or_track"
        return dict(**base, scope=None, candidate_program_ids=sorted(choices), limitation=reason,
                    unresolved_required_course_ids=None,
                    indicators={name: metric.evaluate(None, None, reason) for name, metric in METRIC_REGISTRY.items()})
    program = programs[choices[0]]
    scope = {field: program[field] for field in SCOPE_FIELDS}
    pid = scope["program_id"]
    matching_rules = [row for row in rules if row["program_id"] == pid]
    parent_rules = [row for row in rules if scope["study_level"] == "master"
                    and row["degree_level"] == "master" and pid.startswith(row["program_id"] + "_")]
    rule = (matching_rules or parent_rules or [{}])[0]
    # Exact IDs must come from a fixed, program-specific rule tied to the same catalog source.
    # Degree-level credit quotas and candidate pools do not establish an exact inventory.
    required = None
    scoped = [row for row in courses if row["program_id"] == pid]
    if (len(matching_rules) == 1 and rule.get("fixed_course_catalog") is True
            and rule.get("required_course_ids") and scoped
            and {row.get("source_document_sha256") for row in scoped} == {rule["source_document_sha256"]}):
        required = rule["required_course_ids"]
    witnesses = _read(client, EVIDENCE, [{"term": {"review_status": "approved"}}],
                      ["program_id", "course_id", "review_status", "term_status", "skill_id", "skill_name_fa"])
    if not skill:
        keys = {_key(row) for row in courses}
        names = {row["skill_id"] for row in witnesses
                 if _key(row) in keys and row.get("review_status") == "approved"
                 and row.get("term_status") == ACCEPTED_MENTION
                 and row.get("skill_id") and row.get("skill_name_fa")
                 and re.search(r"(?<!\w)" + re.escape(_normalized(row["skill_name_fa"])) + r"(?!\w)",
                               _normalized(question))}
        if len(names) == 1:
            skill = names.pop()
            base["skill_id"] = skill
    result = prepare_coverage(courses, witnesses, scope=scope, skill_id=skill, required_ids=required)
    if required:
        inventory_issue = None
    elif pid == BSC_PROGRAM_ID:
        inventory_issue = "bsc_required_selection_not_specified"
    elif rule.get("fixed_course_catalog") is False:
        inventory_issue = "advisor_selected_courses_no_fixed_catalog"
    elif parent_rules:
        inventory_issue = "track_course_selection_not_specified"
    else:
        inventory_issue = "no_verified_complete_required_course_list"
    reconciliation = reconcile_bsc_catalog(scoped, result) if pid == BSC_PROGRAM_ID else None
    return dict(**base, **result, scope={**scope, "track": program.get("specialization_fa")},
                applicable_rule=rule, inventory_basis="program_rule_exact_ids" if required else "unverified",
                inventory_issue=inventory_issue,
                catalog_reconciliation=reconciliation,
                evidence_definition="Approved explicit textual mentions and explicit approved reviewed-empty records.")
