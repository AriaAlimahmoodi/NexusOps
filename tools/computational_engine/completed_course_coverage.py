"""Join a synthetic academic episode to exact national skill witnesses."""
import re

from tools.computational_engine.curriculum import METRIC_REGISTRY
from tools.computational_engine.skill_ids import canonical
from tools.datasets.student_outcomes import DATASET_ID
from scripts.generate_completed_courses import read

EVIDENCE = "course_skill_evidence_real"
MANDATORY_CHOICE_GROUPS = {"mandatory_choice", "msc_required_specialty", "phd_advisor_coursework"}
KNOWN_ELECTIVE_GROUPS = {"specialist_elective", "msc_specialty_elective"}
MANDATORY_COMPONENT_TYPES = {
    "project", "seminar", "thesis", "dissertation", "synthetic_general_education_selection",
}


def _course_key(row):
    return row.get("catalog_program_id") or row.get("program_id"), row.get("course_id")


def _attempt_is_in_scope(row, scope):
    if row.get("record_type") != "academic_course_attempt" or row.get("attempt_status") != "completed":
        return False
    if scope == "whole_degree":
        return True
    category = row.get("requirement_category")
    if category == "fixed_required":
        return True
    if category == "required_choice":
        return row.get("choice_group") in MANDATORY_CHOICE_GROUPS
    return False


def _component_is_in_scope(row, scope):
    if row.get("record_type") != "academic_component" or row.get("component_status") != "completed":
        return False
    if "credits" not in row:
        return False
    return scope == "whole_degree" or row.get("requirement_category") == "fixed_required" or row.get(
        "component_type"
    ) in MANDATORY_COMPONENT_TYPES


def _metric(metric_name, numerator, denominator, limitation=None):
    return METRIC_REGISTRY[metric_name].evaluate(numerator, denominator, limitation)


def completed_required_path(
    client, person_id, skill_id, degree_episode_id=None, *, scope="mandatory", include_components=False
):
    """Compute course and credit coverage for mandatory or explicitly whole-degree scope.

    Course coverage counts courses only. Credit coverage may also include the
    requested completed, credit-bearing components. Unreviewed components
    make credit coverage unknown because the course witness alias has no
    component evidence contract.
    """
    if scope not in {"mandatory", "whole_degree"}:
        raise ValueError("scope must be 'mandatory' or 'whole_degree'")
    skill = canonical(skill_id)
    filters = [
        {"term": {"person_id": person_id}},
        {"term": {"data_classification": "synthetic"}},
    ]
    if degree_episode_id:
        filters.append({"term": {"degree_episode_id": degree_episode_id}})
    academic = list(read(client, DATASET_ID, {"bool": {"filter": [
        {"terms": {"record_type": ["academic_path", "academic_course_attempt", "academic_component"]}},
        *filters,
    ]}}))
    metadata = [r for r in academic if r["record_type"] == "academic_path"]
    if len(metadata) > 1:
        return dict(status="episode_required", episodes=sorted(r["degree_episode_id"] for r in metadata))
    if degree_episode_id and not metadata:
        return dict(status="episode_not_found", degree_episode_id=degree_episode_id)
    meta = metadata[0] if metadata else None
    if not meta and not degree_episode_id:
        episodes = sorted({r.get("degree_episode_id") for r in academic if r.get("degree_episode_id")})
        if len(episodes) != 1:
            return dict(status="episode_required" if episodes else "no_completed_path", episodes=episodes)

    all_attempts = [r for r in academic if r.get("record_type") == "academic_course_attempt"]
    all_components = [r for r in academic if r.get("record_type") == "academic_component"]
    paths = [r for r in all_attempts if _attempt_is_in_scope(r, scope)]
    components = [r for r in all_components if include_components and _component_is_in_scope(r, scope)]
    required_groups = sorted({r.get("choice_group") for r in all_attempts
                              if r.get("attempt_status") == "completed"
                              and r.get("requirement_category") == "required_choice"})
    unresolved_groups = sorted(set(required_groups) - MANDATORY_CHOICE_GROUPS - KNOWN_ELECTIVE_GROUPS)

    pairs = [_course_key(row) for row in paths]
    if any(not program or not course for program, course in pairs):
        return dict(status="unresolved_course_identity", person_id=person_id,
                    degree_episode_id=degree_episode_id, unresolved_course_records=[
                        r.get("record_id") for r in paths if not all(_course_key(r))
                    ])
    if len(set(pairs)) != len(pairs):
        raise ValueError("Duplicate exact program-course identity in completed episode")

    programs = sorted({program for program, _ in pairs})
    course_ids = sorted({course for _, course in pairs})
    evidence_rows = list(read(client, EVIDENCE, {"bool": {"filter": [
        {"terms": {"course_id": course_ids}}, {"term": {"skill_id": skill}},
    ]}})) if pairs else []
    evidence_by_pair = {}
    evidence_by_course = {}
    for row in evidence_rows:
        key = (row.get("program_id"), row.get("course_id"))
        evidence_by_pair.setdefault(key, []).append(row)
        evidence_by_course.setdefault(row.get("course_id"), []).append(row)

    states = {}
    accepted_pairs, absent_pairs, unresolved = set(), set(), []
    for pair in pairs:
        matching = evidence_by_pair.get(pair, [])
        accepted = [r for r in matching if r.get("review_status") == "approved"
                    and r.get("term_status") == "explicit_textual_mention"]
        absent = [r for r in matching if r.get("review_status") == "approved"
                  and r.get("term_status") == "reviewed_absent"]
        if accepted and not absent:
            states[pair] = "accepted"
            accepted_pairs.add(pair)
        elif absent and not accepted:
            states[pair] = "reviewed_absent"
            absent_pairs.add(pair)
        elif accepted or absent:
            states[pair] = "conflicting_review"
            unresolved.append({"program_id": pair[0], "course_id": pair[1], "cause": "conflicting_review"})
        elif matching:
            states[pair] = "rejected_evidence"
            unresolved.append({"program_id": pair[0], "course_id": pair[1], "cause": "rejected_evidence"})
        elif any(r.get("program_id") != pair[0] for r in evidence_by_course.get(pair[1], [])):
            states[pair] = "identity_mismatch"
            unresolved.append({"program_id": pair[0], "course_id": pair[1], "cause": "identity_mismatch"})
        else:
            states[pair] = "missing_evidence"
            unresolved.append({"program_id": pair[0], "course_id": pair[1], "cause": "missing_evidence"})

    course_unknown = [row for row in paths if states[_course_key(row)] not in {"accepted", "reviewed_absent"}]
    component_unknown = ([{"record_id": r.get("record_id"), "component_id": r.get("component_id"),
                           "component_type": r.get("component_type"), "credits": r.get("credits"),
                           "cause": "missing_component_evidence"} for r in components]
                        if components else [])
    missing_credits = [r.get("record_id") for r in paths if r.get("credits") is None]
    missing_credits.extend(r.get("record_id") for r in components if r.get("credits") is None)

    course_limitation = ("unresolved_requirement_group" if unresolved_groups else
                         "unknown_skill_evidence" if course_unknown else None)
    credit_limitation = ("unresolved_requirement_group" if unresolved_groups else
                         "unknown_skill_evidence" if course_unknown or component_unknown else
                         "missing_required_course_credits" if missing_credits else None)
    accepted_credits = sum(r.get("credits", 0) for r in paths if states[_course_key(r)] == "accepted")
    course_denominator = len(paths)
    course_credit_denominator = sum(r.get("credits", 0) for r in paths)
    component_credit_denominator = sum(r.get("credits", 0) for r in components)
    credit_denominator = course_credit_denominator + component_credit_denominator
    course_numerator = None if course_limitation else len(accepted_pairs)
    credit_numerator = None if credit_limitation else accepted_credits
    course_coverage = _metric("mandatory_course_coverage", course_numerator, course_denominator, course_limitation)
    credit_coverage = _metric("mandatory_credit_coverage", credit_numerator, credit_denominator, credit_limitation)

    denominator_rows = []
    for row in paths:
        pair = _course_key(row)
        matching = evidence_by_pair.get(pair, [])
        denominator_rows.append({
            "record_id": row.get("record_id"), "program_id": pair[0], "course_id": pair[1],
            "episode_program_id": row.get("program_id"),
            "course_name": row.get("course_name") or row.get("course_name_fa"),
            "credits": row.get("credits"), "requirement_category": row.get("requirement_category"),
            "choice_group": row.get("choice_group"), "status": row.get("attempt_status"),
            "evidence_state": states[pair],
            "cause": states[pair] if states[pair] not in {"accepted", "reviewed_absent"} else None,
            "witness_record_ids": [e.get("record_id") for e in matching],
            "source_pages": sorted({p for e in matching for p in
                                     ([e.get("pdf_page_start"), e.get("pdf_page_end")] +
                                      (e.get("syllabus_source_pages") or [])) if isinstance(p, int)}),
        })
    component_rows = [{
        "record_id": row.get("record_id"), "component_id": row.get("component_id"),
        "component_type": row.get("component_type"), "credits": row.get("credits"),
        "requirement_category": row.get("requirement_category"), "status": row.get("component_status"),
        "evidence_state": "missing_component_evidence", "cause": "missing_component_evidence",
    } for row in components]
    excluded_rows = [{
        "record_id": row.get("record_id"), "course_id": row.get("course_id"),
        "credits": row.get("credits"), "requirement_category": row.get("requirement_category"),
        "choice_group": row.get("choice_group"), "status": row.get("attempt_status"),
        "exclusion_reason": "outside_mandatory_scope",
    } for row in all_attempts if row.get("attempt_status") == "completed"
       and scope == "mandatory" and not _attempt_is_in_scope(row, scope)]
    unknown_items = [r for r in denominator_rows if r["evidence_state"] not in {"accepted", "reviewed_absent"}]
    unknown_items.extend(component_rows)

    program = meta.get("program_id") if meta else next((r.get("program_id") for r in paths), None)
    if not program:
        return dict(status="no_completed_path", episodes=[])
    status = ("not_computable" if course_coverage["result"] is None and credit_coverage["result"] is None
              else "partial" if credit_coverage["result"] is None else "computed")
    return dict(
        status=status,
        scope=scope, path_completeness=meta.get("path_completeness") if meta else "partial",
        path_blocker=meta.get("path_blocker") if meta else None,
        linked_prior_episode_id=meta.get("linked_prior_episode_id") if meta else None,
        person_id=person_id, program_id=program, degree_episode_id=meta.get("degree_episode_id") if meta else degree_episode_id,
        skill_id=skill, source_aliases=[DATASET_ID, EVIDENCE], sources=[DATASET_ID, EVIDENCE],
        mandatory_choice_groups=sorted(set(required_groups) & MANDATORY_CHOICE_GROUPS),
        excluded_elective_groups=sorted(set(required_groups) & KNOWN_ELECTIVE_GROUPS) if scope == "mandatory" else [],
        unresolved_requirement_groups=unresolved_groups,
        course_denominator_count=course_denominator, course_denominator_credits=course_credit_denominator,
        component_credit_denominator=component_credit_denominator,
        credit_denominator=credit_denominator, accepted_course_keys=[{"program_id": p, "course_id": c}
                                                                    for p, c in sorted(accepted_pairs)],
        reviewed_absent_course_keys=[{"program_id": p, "course_id": c} for p, c in sorted(absent_pairs)],
        accepted_credits=accepted_credits, denominator_rows=denominator_rows,
        excluded_rows=excluded_rows,
        component_rows=component_rows, unknown_items=unknown_items,
        course_ids=sorted({course for _, course in pairs}),
        accepted_course_ids=sorted(course for program, course in accepted_pairs),
        term_courses=denominator_rows, components=component_rows,
        unknown_course_ids=sorted({row["course_id"] for row in unknown_items if row.get("course_id")}),
        unknown_component_ids=sorted({row["component_id"] for row in component_rows if row.get("component_id")}),
        course_coverage=course_coverage, credit_coverage=credit_coverage,
    )


def answer_path_question(client, question):
    person = re.search(r"\bir-ce-syn-person-main-v[12]-\d{6}\b", question)
    if not person or "پوشش" not in question:
        return None
    episode = re.search(r"\b[a-f0-9]{24}\b", question)
    skill = re.search(r"مهارت\s+([A-Za-z][A-Za-z0-9_-]*)", question)
    if not skill:
        return None
    whole_degree = bool(re.search(r"(?:کل|تمام|همه).{0,24}(?:مسیر|دوره|درس|واحد)|(?:مسیر|دوره).{0,12}کامل", question))
    scope = "whole_degree" if whole_degree else "mandatory"
    include_components = bool(re.search(r"مؤلفه|مولفه|اجزای الزامی|components?", question, re.I))
    result = completed_required_path(client, person[0], skill[1], episode[0] if episode else None,
                                     scope=scope, include_components=include_components)
    if "course_coverage" not in result:
        return dict(answer="یک دورهٔ تحصیلی یکتا با مسیر ثبت‌شده پیدا نشد.",
                    dataset_id=DATASET_ID, evidence=result)
    completeness = "کامل" if result["path_completeness"] == "complete" else "جزئی"
    scope_label = "همهٔ درس‌های مسیر" if scope == "whole_degree" else "درس‌های الزامی و گروه‌های انتخابیِ الزامی"
    lines = [f"مسیر {completeness} مصنوعی، مهارت {result['skill_id']}، دامنه: {scope_label}."]
    for label, key in (("پوشش درس", "course_coverage"), ("پوشش واحد", "credit_coverage")):
        metric = result[key]
        value = f"{metric['result']:.2f}٪" if metric["result"] is not None else "قابل محاسبه نیست"
        lines.append(f"{label}: {value}؛ صورت {metric.get('numerator')}، مخرج {metric.get('denominator')}.")
    if result["unknown_items"]:
        lines.append("موارد فاقد وضعیت قطعی: " + "، ".join(
            item.get("course_id") or item.get("component_id") or item.get("record_id")
            for item in result["unknown_items"]
        ))
    if result["path_blocker"]:
        lines.append("الزامات مسیر کامل احراز نشده‌اند.")
    return dict(answer="\n".join(lines), dataset_id=DATASET_ID, evidence=result)
