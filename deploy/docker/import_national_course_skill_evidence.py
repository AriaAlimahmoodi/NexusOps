"""Build explicitly sourced national curriculum course-topic evidence.

This source-specific import uses exact literal terms in course objective/syllabus
text. It does not infer proficiency, assessment, or labor-market alignment.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import unicodedata
from collections import Counter
from datetime import datetime, timezone
from uuid import uuid4

from elasticsearch.helpers import bulk, scan

from tools.dataset_registry import canonical_mapping
from tools.datasets.alias_migration import build_alias_swap_actions
from tools.runtime.config import get_elasticsearch_client

SOURCE_ALIAS = "curriculum_catalog_national_real"
DESTINATION_ALIAS = "course_skill_evidence_real"
EXPECTED_SOURCE_RECORDS = 336
EXPECTED_SOURCE_DOCUMENTS = {
    "bs-cse.pdf": "4408feb09daf981e6006e1f10f7c690678fc91831c8a80a58361f894892e5a67",
    "grad-cse.pdf": "e890eedc2e85eef33c4a9352a0e01d2cc8340e14df4d87b923cf835c2d0c75bd",
}
TAXONOMY_VERSION = "iran-ce-curriculum-expanded-literal-terms-v2"

# Exclusions accepted in the course-skill candidate review workbook.
# Identity order: (program_id, course_id, skill_id).
REVIEWED_EXCLUDED_CANDIDATES = {
    (
        "iran_national_computer_engineering_bsc",
        "CSE-101",
        "sensors_actuators",
    ): "Matched 'عملگر' refers to logical operators in programming, not physical actuators.",
    (
        "iran_national_computer_engineering_bsc",
        "CSE-310",
        "system_design",
    ): "The matched text concerns data-center cooling/infrastructure design.",
    (
        "iran_national_computer_engineering_msc_software",
        "NCE-MSC-SOFTWARE-P125",
        "system_design",
    ): "The matched text concerns business-process feedback-system design; the intended skill link is insufficiently clear.",
}

# The match vocabulary is deliberately explicit. No embedding, semantic model,
# course-title-only inference, or bibliography-only match is used.
SKILLS = {
    "python": ("Python", "پایتون", ("python", "پایتون")),
    "cpp": ("C++", "سی‌پلاس‌پلاس", ("c++", "سی پلاس پلاس")),
    "java": ("Java", "جاوا", ("java", "جاوا")),
    "matlab": ("MATLAB", "متلب", ("matlab",)),
    "vhdl": ("VHDL", "VHDL", ("vhdl",)),
    "verilog": ("Verilog", "Verilog", ("verilog",)),
    "fpga": ("FPGA", "FPGA", ("fpga",)),
    "sql": ("SQL", "SQL", ("sql",)),
    "embedded_systems": (
        "Embedded systems", "سیستم‌های نهفته",
        ("embedded system", "embedded systems", "سیستم های نهفته",
         "سامانه های نهفته", "تعبیه شده"),
    ),
    "database_systems": (
        "Database systems", "پایگاه داده",
        ("database", "پایگاه داده"),
    ),
    "machine_learning": (
        "Machine learning", "یادگیری ماشین",
        ("machine learning", "یادگیری ماشین"),
    ),
    "deep_learning": (
        "Deep learning", "یادگیری عمیق",
        ("deep learning", "یادگیری عمیق"),
    ),
    "artificial_intelligence": (
        "Artificial intelligence", "هوش مصنوعی",
        ("artificial intelligence", "هوش مصنوعی"),
    ),
    "data_mining": (
        "Data mining", "داده‌کاوی",
        ("data mining", "داده کاوی"),
    ),
    "statistics": (
        "Statistics", "آمار",
        ("statistics", "آمار"),
    ),
    "algorithms": (
        "Algorithms", "الگوریتم‌ها",
        ("algorithm", "algorithms", "الگوریتم", "الگوریتمها", "الگوریتم های"),
    ),
    "operating_systems": (
        "Operating systems", "سیستم عامل",
        ("operating system", "operating systems", "سیستم عامل"),
    ),
    "computer_networks": (
        "Computer networks", "شبکه‌های کامپیوتری",
        ("computer network", "computer networks",
         "شبکه های کامپیوتری", "شبکه کامپیوتری"),
    ),
    "cybersecurity": (
        "Cybersecurity", "امنیت رایانه",
        ("cybersecurity", "امنیت رایانه", "امنیت کامپیوتر", "رایانش امن"),
    ),
    "cloud_computing": (
        "Cloud computing", "رایانش ابری",
        ("cloud computing", "رایانش ابری"),
    ),
    "internet_of_things": (
        "Internet of things", "اینترنت اشیا",
        ("internet of things", "اینترنت اشیا"),
    ),
    "software_engineering": (
        "Software engineering", "مهندسی نرم‌افزار",
        ("software engineering", "مهندسی نرم افزار"),
    ),
    "compiler_construction": (
        "Compiler construction", "کامپایلر",
        ("compiler", "کامپایلر"),
    ),
    "computer_vision": (
        "Computer vision", "بینایی ماشین",
        ("computer vision", "بینایی ماشین", "پردازش تصویر"),
    ),
    "natural_language_processing": (
        "Natural language processing", "پردازش زبان طبیعی",
        ("natural language processing", "پردازش زبان طبیعی"),
    ),
    "robotics": (
        "Robotics", "رباتیک",
        ("robotics", "رباتیک"),
    ),
    "blockchain": (
        "Blockchain", "زنجیره بلوکی",
        ("blockchain", "زنجیره بلوکی"),
    ),
    "data_structures": (
        "Data structures", "ساختمان داده",
        ("data structure", "data structures", "ساختمان داده", "ساختار داده"),
    ),
    "computational_complexity": (
        "Computational complexity", "پیچیدگی محاسباتی",
        ("computational complexity", "algorithmic complexity", "پیچیدگی محاسباتی",
         "پیچیدگی الگوریتم", "تحلیل پیچیدگی"),
    ),
    "parallel_computing": (
        "Parallel computing", "رایانش موازی",
        ("parallel computing", "parallel processing", "parallel algorithm",
         "پردازش موازی", "رایانش موازی", "محاسبات موازی"),
    ),
    "software_testing": (
        "Software testing", "آزمون نرم‌افزار",
        ("software testing", "software test", "آزمون نرم افزار",
         "تست نرم افزار", "تضمین کیفیت نرم افزار"),
    ),
    "web_development": (
        "Web development", "توسعه وب",
        ("web development", "برنامه نویسی وب", "برنامه سازی وب",
         "توسعه وب", "برنامه نویسی تحت وب"),
    ),
    "cryptography": (
        "Cryptography", "رمزنگاری",
        ("cryptography", "cryptographic", "رمزنگاری", "رمزنگاری متقارن",
         "رمزنگاری نامتقارن"),
    ),
    "privacy": (
        "Privacy", "حریم خصوصی",
        ("privacy", "حریم خصوصی", "حفاظت از حریم خصوصی"),
    ),
    "authentication": (
        "Authentication", "احراز هویت",
        ("authentication", "احراز هویت", "احراز اصالت"),
    ),
    "digital_design": (
        "Digital design", "طراحی دیجیتال",
        ("digital design", "logic design", "طراحی دیجیتال",
         "طراحی سیستم های دیجیتال", "مدار منطقی"),
    ),
    "computer_architecture": (
        "Computer architecture", "معماری کامپیوتر",
        ("computer architecture", "computer organization", "معماری کامپیوتر",
         "معماری سیستم های کامپیوتری", "معماری پردازنده"),
    ),
    "real_time_systems": (
        "Real-time systems", "سیستم‌های بلادرنگ",
        ("real time system", "real-time system", "سیستم های بلادرنگ",
         "سیستم بلادرنگ", "سیستم های بی درنگ", "سیستم بیدرنگ"),
    ),
    "microprocessors": (
        "Microprocessors", "ریزپردازنده",
        ("microprocessor", "microprocessors", "ریزپردازنده",
         "میکروپردازنده"),
    ),
    "wireless_networks": (
        "Wireless networks", "شبکه‌های بی‌سیم",
        ("wireless network", "wireless networks", "شبکه بی سیم",
         "شبکه های بی سیم", "شبکه حسگر بی سیم"),
    ),
    "distributed_systems": (
        "Distributed systems", "سیستم‌های توزیع‌شده",
        ("distributed system", "distributed systems",
         "سیستم توزیع شده", "سیستم های توزیع شده", "رایانش توزیع شده"),
    ),
    "requirements_engineering": (
        "Requirements engineering", "مهندسی نیازمندی‌ها",
        ("requirements engineering", "software requirements",
         "مهندسی نیازمندی", "نیازمندی های نرم افزار", "تحلیل نیازمندی"),
    ),
    "system_design": (
        "System design", "طراحی سیستم",
        ("system design", "systems design", "طراحی سیستم",
         "طراحی و تحلیل سیستم"),
    ),
    "project_management": (
        "Project management", "مدیریت پروژه",
        ("project management", "مدیریت پروژه", "برنامه ریزی پروژه"),
    ),
    "reliability_engineering": (
        "Reliability engineering", "مهندسی قابلیت اطمینان",
        ("reliability engineering", "reliability analysis",
         "قابلیت اطمینان", "تحلیل قابلیت اطمینان"),
    ),
    "verification_validation": (
        "Verification and validation", "تأیید و اعتبارسنجی",
        ("verification and validation", "verification", "validation",
         "تأیید و اعتبارسنجی", "تست و اعتبارسنجی", "صحت سنجی"),
    ),
    "computer_graphics": (
        "Computer graphics", "گرافیک کامپیوتری",
        ("computer graphics", "گرافیک کامپیوتری", "گرافیک رایانه ای"),
    ),
    "signal_processing": (
        "Signal processing", "پردازش سیگنال",
        ("signal processing", "پردازش سیگنال", "پردازش سیگنالهای دیجیتال"),
    ),
    "data_visualization": (
        "Data visualization", "بصری‌سازی داده",
        ("data visualization", "visualization of data", "بصری سازی داده",
         "مصورسازی داده", "نمایش بصری داده"),
    ),
    "big_data": (
        "Big data", "کلان‌داده",
        ("big data", "کلان داده", "داده های حجیم", "پردازش کلان داده"),
    ),
    "data_warehousing": (
        "Data warehousing", "انبار داده",
        ("data warehousing", "data warehouse", "انبار داده",
         "انبارهای داده"),
    ),
    "optimization": (
        "Optimization", "بهینه‌سازی",
        ("optimization", "بهینه سازی", "الگوریتم سیمپلکس",
         "برنامه ریزی خطی"),
    ),
    "computer_arithmetic": (
        "Computer arithmetic", "حساب کامپیوتری",
        ("computer arithmetic", "arithmetic circuits", "حساب کامپیوتری",
         "محاسبات کامپیوتری", "اعداد دودویی"),
    ),
    "sensors_actuators": (
        "Sensors and actuators", "حسگرها و عملگرها",
        ("sensors and actuators", "sensor", "actuator", "حسگر",
         "سنسور", "عملگر"),
    ),
    "software_architecture": (
        "Software architecture", "معماری نرم‌افزار",
        ("software architecture", "معماری نرم افزار",
         "معماری لایه ای نرم افزار"),
    ),
    "version_control": (
        "Version control", "کنترل نسخه",
        ("version control", "git", "کنترل نسخه", "مدیریت نسخه"),
    ),
    "professional_ethics": (
        "Professional ethics", "اخلاق حرفه‌ای",
        ("professional ethics", "engineering ethics",
         "اخلاق حرفه ای", "اخلاق مهندسی"),
    ),
    "technical_communication": (
        "Technical communication", "ارتباطات فنی",
        ("technical communication", "technical writing",
         "گزارش نویسی فنی", "ارتباطات فنی"),
    ),
}
_TRANSLATION = str.maketrans({"ي": "ی", "ك": "ک", "ۀ": "ه", "ة": "ه"})


def _normalize(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).translate(_TRANSLATION)
    value = value.replace("\u200c", " ")
    return re.sub(r"\s+", " ", value).casefold().strip()


def _syllabus_body(value: str) -> str:
    text = _normalize(value)
    objective = re.search(r"هدف\s*کلی", text)
    if objective:
        text = text[objective.end():]
    stop = re.search(r"روش\s*ارزشیابی|منابع\s*علمی", text)
    if stop:
        text = text[:stop.start()]
    return text


def _source_records(client) -> list[dict]:
    if not client.indices.exists_alias(name=SOURCE_ALIAS):
        raise RuntimeError(f"Required source alias is missing: {SOURCE_ALIAS}")
    records = [
        hit["_source"]
        for hit in scan(
            client,
            index=SOURCE_ALIAS,
            query={"query": {"term": {"record_type": "course_membership"}}},
            _source=[
                "record_type", "program_id", "course_id", "course_name_fa",
                "course_name_en", "study_level", "specialization",
                "specialization_fa", "syllabus_text_fa", "pdf_page_start",
                "pdf_page_end", "syllabus_source_pages", "source_document",
                "source_document_sha256", "source_url", "collection_batch",
            ],
        )
    ]
    if len(records) != EXPECTED_SOURCE_RECORDS:
        raise RuntimeError(
            f"Expected {EXPECTED_SOURCE_RECORDS} national BSc/MSc course records; "
            f"found {len(records)}."
        )
    course_ids = [record.get("course_id") for record in records]
    if len(set(course_ids)) != EXPECTED_SOURCE_RECORDS:
        raise RuntimeError("National curriculum source has duplicate or missing course IDs.")
    for record in records:
        source_name = record.get("source_document")
        expected_hash = EXPECTED_SOURCE_DOCUMENTS.get(source_name)
        if expected_hash is None or record.get("source_document_sha256") != expected_hash:
            raise RuntimeError(
                f"Unexpected source document or SHA-256 for course {record.get('course_id')}."
            )
    return records


def _evidence_identity(document: dict) -> tuple[str, str, str]:
    return (
        document["program_id"],
        document["course_id"],
        document["skill_id"],
    )


def build_evidence(records: list[dict]) -> tuple[list[dict], dict]:
    observed_at = datetime.now(timezone.utc).isoformat()
    source_digest = hashlib.sha256(
        "|".join(sorted(EXPECTED_SOURCE_DOCUMENTS.values())).encode("ascii")
    ).hexdigest()
    collection_batch = f"nce-skill-evidence-v2-{source_digest[:16]}"
    evidence = []
    by_skill = Counter()
    by_level = Counter()
    by_track = Counter()

    for course in records:
        body = _syllabus_body(course.get("syllabus_text_fa") or "")
        if not body:
            continue
        for skill_id, (name_en, name_fa, aliases) in SKILLS.items():
            found = None
            for alias in aliases:
                normalized_alias = _normalize(alias)
                pattern = re.compile(
                    r"(?<![\w])" + re.escape(normalized_alias) + r"(?![\w])",
                    re.IGNORECASE,
                )
                match = pattern.search(body)
                if match:
                    found = (normalized_alias, match)
                    break
            if found is None:
                continue

            matched_literal, match = found
            phrase = " ".join(
                body[max(0, match.start() - 120):min(len(body), match.end() + 180)].split()
            )
            source_document = course["source_document"]
            document = {
                "program_id": course["program_id"],
                "course_id": course["course_id"],
                "course_name_fa": course.get("course_name_fa") or "",
                "study_level": course["study_level"],
                "specialization": course.get("specialization_fa") or course.get("specialization") or "",
                "term": name_en,
                "term_status": "explicit_textual_mention",
                "skill_id": skill_id,
                "skill_name_fa": name_fa,
                "source_phrase": phrase,
                "matched_literal": matched_literal,
                "source_url": course["source_url"],
                "source_document": source_document,
                "source_document_sha256": course["source_document_sha256"],
                "pdf_page_start": course["pdf_page_start"],
                "pdf_page_end": course["pdf_page_end"],
                "syllabus_source_pages": course.get("syllabus_source_pages") or [],
                "evidence_type": "objective_or_syllabus_literal_mention",
                "review_status": "needs_human_review",
                "alignment_status": "not_yet_market_aligned",
                "taxonomy_version": TAXONOMY_VERSION,
                "source": course["source_url"],
                "observed_at": observed_at,
                "collection_batch": collection_batch,
                "time_granularity": "undated",
                "data_classification": "real",
            }
            evidence.append(document)
            by_skill[skill_id] += 1
            by_level[course["study_level"]] += 1
            by_track[course.get("specialization") or "bachelor"] += 1

    ids = [
        (item["program_id"], item["course_id"], item["skill_id"])
        for item in evidence
    ]
    if len(ids) != len(set(ids)):
        raise RuntimeError("Evidence extraction produced duplicate course/skill edges.")

    report = {
        "source_alias": SOURCE_ALIAS,
        "source_course_count": len(records),
        "source_pdf_hashes": EXPECTED_SOURCE_DOCUMENTS,
        "destination_alias": DESTINATION_ALIAS,
        "taxonomy_version": TAXONOMY_VERSION,
        "matching_method": "NFKC-normalized exact literal terms inside objective/syllabus section",
        "candidate_evidence_count": len(evidence),
        "candidate_course_count": len({item["course_id"] for item in evidence}),
        "candidate_skill_count": len(by_skill),
        "candidate_counts_by_skill": dict(sorted(by_skill.items())),
        "candidate_counts_by_level": dict(sorted(by_level.items())),
        "candidate_counts_by_track": dict(sorted(by_track.items())),
        "all_records_require_human_review": True,
        "market_alignment_asserted": False,
        "phd_course_records_created": 0,
        "phd_note": "The national source defines no fixed doctoral course catalog.",
        "collection_batch": collection_batch,
    }
    return evidence, report


def _existing_targets(client) -> list[str]:
    if client.indices.exists_alias(name=DESTINATION_ALIAS):
        return sorted(client.indices.get_alias(name=DESTINATION_ALIAS))
    if client.indices.exists(index=DESTINATION_ALIAS):
        raise RuntimeError(
            f"{DESTINATION_ALIAS} exists as a concrete index; refusing to replace it."
        )
    return []


def _existing_documents(client) -> list[tuple[str, dict]]:
    if not client.indices.exists_alias(name=DESTINATION_ALIAS):
        return []
    allowed_fields = set(
        canonical_mapping("course_skill_evidence")["properties"]
    )
    documents = []
    for hit in scan(
        client,
        index=DESTINATION_ALIAS,
        query={"query": {"match_all": {}}},
    ):
        source = hit["_source"]
        unexpected = set(source) - allowed_fields
        if unexpected:
            raise RuntimeError(
                "Existing evidence contains fields absent from the expanded "
                f"strict mapping: {sorted(unexpected)}. Preserve and review these "
                "records before migration."
            )
        documents.append((hit["_id"], source))
    return documents


def _publish(
    client,
    documents: list[dict],
    existing_documents: list[tuple[str, dict]],
    report: dict,
    replace_existing: bool,
) -> dict:
    old_targets = _existing_targets(client)
    if old_targets and not replace_existing:
        raise RuntimeError(
            f"{DESTINATION_ALIAS} exists; use --replace-existing after reviewing "
            "the dry-run. Previous physical indices and visible records are preserved."
        )

    suffix = uuid4().hex[:8]
    index = (
        f"nexusops_migration_nce_skill_{report['collection_batch'][-12:]}_"
        f"{suffix}__idx__{DESTINATION_ALIAS}"
    )
    client.indices.create(
        index=index,
        mappings=canonical_mapping("course_skill_evidence"),
    )
    actions = []
    used_ids = set()
    for old_id, old_source in existing_documents:
        if old_id in used_ids:
            raise RuntimeError(f"Duplicate existing Elasticsearch document ID: {old_id}")
        used_ids.add(old_id)
        actions.append({"_index": index, "_id": old_id, "_source": old_source})

    for document in documents:
        identity = "|".join((
            document["program_id"], document["course_id"], document["skill_id"]
        ))
        doc_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()
        if doc_id in used_ids:
            raise RuntimeError(
                "A new national evidence edge collides with an existing evidence ID; "
                "nothing was swapped."
            )
        used_ids.add(doc_id)
        actions.append({"_index": index, "_id": doc_id, "_source": document})

    bulk(client, actions, raise_on_error=True, raise_on_exception=True)
    client.indices.refresh(index=index)

    expected_count = len(existing_documents) + len(documents)
    count = client.count(index=index)["count"]
    real_count = client.count(
        index=index, query={"term": {"data_classification": "real"}}
    )["count"]
    source_phrase_count = client.count(
        index=index, query={"exists": {"field": "source_phrase"}}
    )["count"]
    if count != expected_count or real_count != count or source_phrase_count != count:
        raise RuntimeError(
            f"Staged index validation failed: count={count}, expected={expected_count}, "
            f"real={real_count}, with_source_phrase={source_phrase_count}."
        )

    client.indices.update_aliases(actions=build_alias_swap_actions(
        {DESTINATION_ALIAS: old_targets},
        {DESTINATION_ALIAS: index},
    ))
    return {
        "status": "PUBLISHED",
        "alias": DESTINATION_ALIAS,
        "index": index,
        "document_count": count,
        "new_candidate_count": len(documents),
        "retained_existing_document_count": len(existing_documents),
        "preserved_old_indices": old_targets,
        "collection_batch": report["collection_batch"],
        "taxonomy_version": TAXONOMY_VERSION,
        "review_status": "needs_human_review",
        "alignment_status": "not_yet_market_aligned",
    }

def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--publish", action="store_true",
        help="Publish; default behavior is read-only dry-run.",
    )
    parser.add_argument(
        "--replace-existing", action="store_true",
        help="Atomically move the alias and preserve previous physical indices.",
    )
    args = parser.parse_args()

    client = get_elasticsearch_client()
    try:
        records = _source_records(client)
        generated_documents, report = build_evidence(records)
        old_targets = _existing_targets(client)
        existing_documents = _existing_documents(client)
        existing_identities = {
            _evidence_identity(source)
            for _, source in existing_documents
            if all(source.get(key) for key in ("program_id", "course_id", "skill_id"))
        }
        new_candidates = [
            document for document in generated_documents
            if _evidence_identity(document) not in existing_identities
        ]
        excluded_candidates = [
            document for document in new_candidates
            if _evidence_identity(document) in REVIEWED_EXCLUDED_CANDIDATES
        ]
        documents = [
            document for document in new_candidates
            if _evidence_identity(document) not in REVIEWED_EXCLUDED_CANDIDATES
        ]
        new_by_skill = Counter(document["skill_id"] for document in documents)
        new_by_level = Counter(document["study_level"] for document in documents)
        new_by_track = Counter(
            document["specialization"] or "bachelor" for document in documents
        )
        report["source_matching_candidate_count"] = len(generated_documents)
        report["already_present_candidate_count"] = (
            len(generated_documents) - len(new_candidates) - len(excluded_candidates)
        )
        report["pre_review_new_candidate_count"] = len(new_candidates)
        report["reviewed_excluded_candidate_count"] = len(excluded_candidates)
        report["reviewed_excluded_candidates"] = [
            {
                "program_id": document["program_id"],
                "course_id": document["course_id"],
                "skill_id": document["skill_id"],
                "reason": REVIEWED_EXCLUDED_CANDIDATES[
                    _evidence_identity(document)
                ],
            }
            for document in excluded_candidates
        ]
        report["candidate_evidence_count"] = len(documents)
        report["candidate_course_count"] = len({
            document["course_id"] for document in documents
        })
        report["candidate_skill_count"] = len(new_by_skill)
        report["candidate_counts_by_skill"] = dict(sorted(new_by_skill.items()))
        report["candidate_counts_by_level"] = dict(sorted(new_by_level.items()))
        report["candidate_counts_by_track"] = dict(sorted(new_by_track.items()))
        report["existing_alias_targets"] = old_targets
        report["existing_document_count"] = len(existing_documents)
        report["existing_documents_will_be_retained"] = True
        report["expected_total_after_publish"] = len(existing_documents) + len(documents)
        report["old_indices_will_be_preserved"] = True
        report["duplicate_course_skill_edges_are_skipped"] = True

        if not args.publish:
            print(json.dumps({"status": "DRY_RUN_VALIDATED", **report}, ensure_ascii=False, indent=2))
            if old_targets and not args.replace_existing:
                raise SystemExit(
                    f"{DESTINATION_ALIAS} already exists; review alias replacement "
                    "with --replace-existing before publishing."
                )
            return

        print(json.dumps(
            _publish(
                client, documents, existing_documents, report, args.replace_existing
            ),
            ensure_ascii=False,
            indent=2,
        ))
    finally:
        client.close()


if __name__ == "__main__":
    main()
