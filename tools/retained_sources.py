"""Publication policy for verified excluded program keys."""

SHARIF_SOFTWARE = "sharif-ms-computer-engineering-software-entry-1393-revision-1398-04-05"
EXCLUDED_PROGRAMS = {
    SHARIF_SOFTWARE,
    "Shahid-Chamran-Ahvaz-CmPE-BS-student-association-excerpt",
    "SYN-IR-SUT-BSC-CE", "SYN-IR-SUT-MSC-SW", "SYN-IR-SUT-PHD-SW",
    "SYN-IR-FUM-BSC-CE", "SYN-IR-FUM-MSC-SW",
} | {
    "sharif-program-" + key for key in
    "5c4ed2ebad07 88f7cfe3f321 a5ff1063a0fb f27a7b092694 f80b75c1ca90 8e8c2021d7c1 a6ec091b72cc 96a8ea998282 f1601688d1d2".split()
}


RETAINED_SOURCE_DATASETS = frozenset({
    "curriculum_catalog", "course_skill_evidence", "university_courses",
    "university_graduates", "course_graduate_records",
})


def validate_record(record):
    program_id = record.get("program_id")
    if program_id is not None and not isinstance(program_id, str):
        raise ValueError("Publication program_id must be a scalar string.")
    if isinstance(program_id, str) and program_id.strip() in EXCLUDED_PROGRAMS:
        raise ValueError("Publication includes an excluded university program.")


def validate_synthetic_batch(batch):
    graduates = {row["graduate_id"]: row for row in batch.get("university_graduates", ())}
    for link in batch.get("course_graduate_records", ()):
        graduate = graduates.get(link.get("graduate_id"))
        if graduate is None:
            raise ValueError("Course-graduate link has no graduate in the publication batch.")
        validate_record(graduate)
    for dataset in ("university_courses", "university_graduates", "course_graduate_records"):
        for record in batch.get(dataset, ()):
            validate_record(record)


def retained_query(query=None, *, scoring=False):
    """Apply verified exclusions while optionally preserving native text scores."""
    if type(scoring) is not bool:
        raise ValueError("scoring must be boolean.")
    if scoring:
        return {
            "bool": {
                "must": [query or {"match_all": {}}],
                "must_not": [{"terms": {"program_id": sorted(EXCLUDED_PROGRAMS)}}],
            }
        }
    return {
        "bool": {
            "filter": [query or {"match_all": {}}],
            "must_not": [{"terms": {"program_id": sorted(EXCLUDED_PROGRAMS)}}],
        }
    }
