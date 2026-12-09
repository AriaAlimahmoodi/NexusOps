"""Course-level, direct skill alignment against independent posting snapshots."""
import json
import re
import unicodedata
from pathlib import Path

from tools.computational_engine.skill_ids import canonical
from collections import Counter, defaultdict

from tools.computational_engine.source_context import summarize
from tools.dataset_registry import get_dataset_index, list_registered_datasets


TITLE_PATTERNS = {
    "fpga": re.compile(r"(?<![a-z0-9])FPGAs?(?![a-z0-9])", re.I),
    "systemverilog": re.compile(r"(?<![a-z0-9])System[\s-]*Verilog(?![a-z0-9])", re.I),
}


# Catalogs can store the specialization rather than the parent program label.
_COMPUTING_FIELDS = frozenset({
    "computer", "computer engineering", "computing",
    "کامپیوتر", "مهندسی کامپیوتر", "رایانه", "مهندسی رایانه",
})
_COMPUTING_TRACKS = frozenset({
    "software", "software engineering", "computer software",
    "hardware", "computer hardware", "hardware engineering",
    "networks", "network", "computer networks", "computer networking",
    "network engineering", "network and security", "network security",
    "artificial intelligence", "ai", "artificial intelligence and robotics",
    "computer architecture", "computer systems architecture",
    "computer systems", "embedded systems", "computer security", "cybersecurity",
    "data engineering", "machine learning", "data science",
    "نرم افزار", "مهندسی نرم افزار", "سخت افزار", "مهندسی سخت افزار",
    "شبکه", "شبکه های کامپیوتری", "شبکه های رایانه ای", "مهندسی شبکه",
    "شبکه و امنیت", "امنیت شبکه", "امنیت رایانه", "امنیت سایبری",
    "هوش مصنوعی", "هوش مصنوعی و رباتیک", "هوش مصنوعی و رباتیکز",
    "معماری کامپیوتر", "معماری سیستم های کامپیوتری", "معماری سیستم های رایانه ای",
    "سیستم های کامپیوتری", "سیستم های نهفته", "مهندسی داده", "علم داده", "یادگیری ماشین",
})


def is_computing_major(value, program_id=None):
    """Match computing labels and courses in the official national CE catalog."""
    if isinstance(program_id, str) and program_id.startswith("iran_national_computer_engineering_"):
        return True
    if not isinstance(value, str):
        return False
    value = unicodedata.normalize("NFKC", value).casefold().translate(str.maketrans(
        {"ي": "ی", "ى": "ی", "ك": "ک", "‌": " ", "‍": " ", "ـ": ""}
    ))
    label = " ".join(re.sub(r"[^\w]+", " ", value).split())
    if label in _COMPUTING_FIELDS or label in _COMPUTING_TRACKS:
        return True

    for marker in ("گرایش ", "track ", "specialization "):
        if label.startswith(marker):
            return label[len(marker):] in _COMPUTING_TRACKS

    for field in _COMPUTING_FIELDS:
        if label.startswith(field + " "):
            track = label[len(field) + 1:]
            for marker in ("گرایش ", "track ", "specialization "):
                if track.startswith(marker):
                    track = track[len(marker):]
                    break
            if track.removesuffix(" track") in _COMPUTING_TRACKS:
                return True
    return False


def skill_ids(record):
    values = record.get("skills") or []
    if not isinstance(values, list) or any(not isinstance(v, str) for v in values):
        raise ValueError("Expected a list of canonical skill IDs")
    return {canonical(v) for v in values if v.strip()}


def evaluate(courses, postings, market_reviews=(), statements=()):
    reviews = {}
    for item in market_reviews:
        if not str(item.get("reference", "")).strip():
            raise ValueError("Market review requires a reference")
        reviews[(item["program_id"], item["course_id"], item["market_batch"])] = item
    evidence = defaultdict(list)
    for statement in statements:
        term = statement.get("term")
        if isinstance(term, str) and not term.strip():
            term = None
        evidence[statement["program_id"], statement["course_id"]].append(
            {**statement, "term": term}
        )
    markets = defaultdict(Counter)
    structured_matches = defaultdict(Counter)
    title_matches = defaultdict(Counter)
    matches_in_both = defaultdict(Counter)
    titles_checked = Counter()
    totals = Counter()
    assessable = Counter()
    sources = defaultdict(set)
    fields = defaultdict(set)
    months = defaultdict(set)
    for posting in postings:
        batch = posting["collection_batch"]
        totals[batch] += 1
        if posting.get("source"):
            sources[batch].add(posting["source"])
        ids = skill_ids(posting)
        title = posting.get("posting_title") or ""
        titles_checked[batch] += bool(title.strip())
        from_title = {skill for skill, pattern in TITLE_PATTERNS.items() if pattern.search(title)}
        structured_matches[batch].update(ids)
        title_matches[batch].update(from_title)
        matches_in_both[batch].update(ids & from_title)
        markets[batch].update(ids | from_title)
        assessable[batch] += bool(ids)
        if posting.get("job_field"):
            fields[batch].add(posting["job_field"])
        if posting.get("activation_month"):
            months[batch].add(posting["activation_month"])
    # One document represents one posting within its published snapshot.
    results = []
    for course in courses:
        if not is_computing_major(course.get("major"), course.get("program_id")):
            continue
        skills = skill_ids(course)
        supplement = evidence[(course["program_id"], course["course_id"])]
        skills.update(canonical(item["skill_id"]) for item in supplement if item["term_status"] == "verified")
        undated_skills = {
            canonical(item["skill_id"]) for item in supplement
            if item["term_status"] == "undated" and str(item.get("source_phrase") or "").strip()
        }
        # Approved literal mentions support content comparison, not the formal skill score.
        approved_textual_mentions = {
            canonical(item["skill_id"]) for item in supplement
            if item.get("review_status") == "approved"
            and item.get("term_status") == "explicit_textual_mention"
            and str(item.get("source_phrase") or "").strip()
        }
        content_skills = (skills | undated_skills | approved_textual_mentions) - {""}
        for batch in sorted(markets) or [None]:
            counts = {s: markets[batch][s] for s in sorted(skills)} if batch else {}
            matches = sum(n > 0 for n in counts.values())
            row = {k: course[k] for k in ("program_id", "course_id", "course_name", "collection_batch")}
            row.update(major=course.get("major"), course_evidence=supplement, market_batch=batch, total_postings=totals[batch],
                       assessable_postings=assessable[batch],
                       job_fields=sorted(fields[batch]), first_month=min(months[batch], default=None),
                       last_month=max(months[batch], default=None), postings_by_course_skill=counts, documented_skills=sorted(skills),
                       matched_skill_count=matches, documented_skill_count=len(skills))
            row["observed_alignment_percent"] = (
                100 * matches / len(skills) if skills and markets.get(batch) else None
            )
            content_counts = {skill: markets[batch][skill] for skill in sorted(content_skills)} if batch else {}
            content_matches = sum(count > 0 for count in content_counts.values())
            content_status = (
                "missing_course_skills" if not content_skills
                else "missing_market_skills" if not markets.get(batch)
                else "computed"
            )
            row["content_alignment"] = {
                "computation_id": "documented_content_alignment",
                "metric_version": "1.0.0",
                "unit": "percent",
                "formula": "100 * matched documented skills / documented skills",
                "numerator": content_matches if content_status == "computed" else None,
                "denominator": len(content_skills),
                "result": 100 * content_matches / len(content_skills) if content_status == "computed" else None,
                "status": content_status,
                "postings_by_skill": content_counts,
                "included_undated_skills": sorted(undated_skills - {""}),
                "included_approved_textual_mentions": sorted(approved_textual_mentions - {""}),
                "scope": "documented curriculum content; no assertion of term or teaching outcome",
            }
            row["market_sources"] = sorted(sources[batch])
            row["titles_checked"] = titles_checked[batch]
            row["posting_evidence_by_skill"] = {
                skill: {
                    "structured_skills": structured_matches[batch][skill],
                    "posting_title": title_matches[batch][skill] if skill in TITLE_PATTERNS and titles_checked[batch] else None,
                    "both": matches_in_both[batch][skill] if skill in TITLE_PATTERNS and titles_checked[batch] else None,
                    "unique_postings": count,
                }
                for skill, count in counts.items()
            }
            review = reviews.get((course["program_id"], course["course_id"], batch), {})
            reviewed = (review.get("role_scope_checked") is True and review.get("skill_capture_checked") is True
                        and skills.issubset(review.get("assessed_skills", [])))
            row["market_review_reference"] = review.get("reference")
            if not skills or not markets.get(batch):
                row.update(status="insufficient_evidence", result=None,
                           limitation=(
                               "course_skill_evidence_requires_term_verification" if not skills and supplement
                               else "missing_course_skills" if not skills
                               else "missing_market_skills"
                           ))
            elif matches < len(skills) and not reviewed:
                row.update(status="insufficient_evidence", result=None,
                           limitation="market_scope_and_skill_capture_require_review",
                           observed_unmatched_skills=sorted(s for s, n in counts.items() if not n))
            else:
                row.update(status="computed", result=100 * (len(skills) - matches) / len(skills),
                           limitation="direct_matches_among_documented_skills_only")
            results.append(row)
    return sorted(results, key=lambda r: (r["program_id"], r["collection_batch"], r["course_id"], r["market_batch"] or ""))


def live_report(client):
    from elasticsearch import AuthorizationException
    from elasticsearch.helpers import scan

    courses = get_dataset_index("curriculum_catalog", "real")
    try:
        national_courses_index = get_dataset_index("national_curriculum_catalog", "real")
    except ValueError:
        national_courses_index = "curriculum_catalog_national_real"
    postings = get_dataset_index("job_postings", "real")
    evidence_index = get_dataset_index("course_skill_evidence", "real")
    required_indices = (courses, postings)
    inventory = {}
    inventory_limitations = {}

    def inspect(index, *, required, supplemental=False):
        try:
            if not client.indices.exists(index=index):
                if required:
                    raise RuntimeError(f"Required course alignment index is missing: {index}")
                if supplemental:
                    inventory_limitations[index] = "missing_supplemental_evidence"
                return
            response = client.count(index=index)
        except AuthorizationException as exc:
            if required or supplemental:
                raise RuntimeError(
                    f"Read access denied for required course alignment index: {index}"
                ) from exc
            inventory_limitations[index] = "read_access_denied"
            return
        if response["_shards"]["failed"]:
            raise RuntimeError(f"Incomplete count for {index}")
        inventory[index] = dict(documents=response["count"], used_in_score=required or supplemental)

    for index in required_indices:
        inspect(index, required=True)
    inspect(evidence_index, required=False, supplemental=True)

    for profile in list_registered_datasets():
        for index in (profile["index"], profile.get("real_index")):
            if index and index not in inventory and index not in inventory_limitations:
                inspect(index, required=False)

    if national_courses_index not in inventory and national_courses_index not in inventory_limitations:
        inspect(national_courses_index, required=False)

    if national_courses_index in inventory:
        inventory[national_courses_index]["used_in_score"] = True
    else:
        inventory_limitations.setdefault(national_courses_index, "missing_national_curriculum")

    def read(index, fields, query):
        for hit in scan(client, index=index, query={"query": query, "_source": fields},
                        allow_partial_search_results=False):
            yield hit["_source"]

    def iter_course_rows():
        course_fields = ["program_id", "course_id", "course_name", "major", "skills", "collection_batch"]
        yield from read(courses, course_fields, {"match_all": {}})
        if national_courses_index in inventory:
            yield from read(
                national_courses_index,
                ["program_id", "course_id", "course_name", "major", "collection_batch"],
                {"term": {"record_type": "course_membership"}},
            )

    course_rows = iter_course_rows()
    market_rows = read(postings, ["skills", "collection_batch", "job_field", "activation_month", "posting_title", "source"], {"match_all": {}})
    review_file = Path(__file__).resolve().parents[2] / "configs/evidence/market_reviews.json"
    statements = ()
    if evidence_index in inventory:
        statements = read(evidence_index, ["program_id", "course_id", "term", "term_status", "review_status", "source_url",
                                           "skill_id", "source_phrase", "collection_batch"], {"match_all": {}})
    results = evaluate(course_rows, market_rows, json.loads(review_file.read_text()), statements)
    # Aggregated legacy observations do not have posting IDs or a comparable denominator.
    # Expose exact skill matches as independent evidence with their original classification.
    auxiliary = {}
    wanted = {skill for row in results for skill in row["documented_skills"]}
    for dataset, field in (("labor_market", "skill"), ("skill_mapping", "skill"),
                           ("course_graduate_records", "related_skills"), ("university_courses", "skills")):
        for classification in ("synthetic", "real"):
            index = get_dataset_index(dataset, classification)
            if index not in inventory:
                continue
            matches = Counter()
            for doc in read(index, [field], {"match_all": {}}):
                values = doc.get(field) or []
                if isinstance(values, str):
                    values = [values]
                matches.update(wanted.intersection(canonical(v) for v in values if isinstance(v, str)))
            auxiliary[index] = {"classification": classification, "field": field,
                                "matching_documents_by_canonical_skill": dict(sorted(matches.items()))}

    return {"computation_id": "gap_priority", "metric_version": "2.6.0",
            "unit": "review_priority_points", "formula": "100 * unmatched documented skills / documented skills",
            "scope": "Computing programs and recognized specializations, each curriculum batch against each posting batch",
            "course_index": courses, "national_course_index": national_courses_index,
            "market_index": postings, "inventory": inventory,
            "inventory_limitations": inventory_limitations,
            "auxiliary_evidence": auxiliary, "source_context": summarize(read, inventory), "courses": results}
