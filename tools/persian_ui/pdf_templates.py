"""Field extraction for the labeled PDF templates accepted by UI intake.

PDF adapter output stays page based. These rules only emit records when a
page includes an identifying field group for a registered destination.
"""
from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from tools.persian_ui.data_gateway import RecordSpool


LABELS = {
    "program_id": ("program id", "program_id", "شناسه برنامه", "شناسهٔ برنامه"),
    "program_name_fa": ("program name", "نام برنامه"),
    "major": ("major", "رشته"),
    "study_level": ("study level", "مقطع"),
    "level": ("level", "سطح"),
    "course_id": ("course id", "course code", "course_id", "کد درس", "شماره درس"),
    "course_name": ("course name", "عنوان درس", "نام درس"),
    "course_name_fa": ("course name fa", "نام فارسی درس"),
    "course_category": ("course category", "category", "دسته درس", "نوع درس"),
    "course_type": ("course type", "نوع واحد"),
    "credits": ("credits", "units", "واحد", "تعداد واحد"),
    "teaching_hours": ("teaching hours", "ساعت تدریس"),
    "syllabus_text_fa": ("syllabus", "syllabus text", "شرح درس", "سرفصل"),
    "record_type": ("record type", "نوع رکورد"),
    "degree_level": ("degree level", "degree", "مقطع تحصیلی"),
    "fixed_course_catalog": ("fixed course catalog", "catalog fixed", "کاتالوگ ثابت"),
    "required_credits": ("required credits", "واحد الزامی"),
    "elective_credits": ("elective credits", "واحد اختیاری"),
    "thesis_credits": ("thesis credits", "واحد پایان نامه"),
    "skill_id": ("skill id", "skill_id", "شناسه مهارت"),
    "term_status": ("term status", "term_status", "وضعیت نیمسال"),
    "source_phrase": ("source phrase", "source_phrase", "evidence phrase", "عبارت شاهد", "عبارت منبع"),
}
_NORMALIZED = {alias.casefold().replace("‌", " ").strip(): field
               for field, aliases in LABELS.items() for alias in aliases}
_FIELD_LINE = re.compile(r"^\s*([^:：]{1,80})\s*[:：]\s*(.*)\s*$")
_LABEL_BOUNDARY = re.compile(
    r"(?i)(?=(?:" + "|".join(
        re.escape(alias).replace("\\ ", r"\s*")
        for alias in sorted(_NORMALIZED, key=len, reverse=True)
    ) + r")\s*[:：])"
)


def extract_pdf_templates(
    pages: Iterable[Mapping[str, Any]], *, source_name: str, source_sha256: str,
) -> tuple[RecordSpool, list[dict[str, Any]]]:
    records = RecordSpool()
    errors = []
    for page in pages:
        page_number = page.get("pdf_page")
        text = str(page.get("text") or "")
        fields: dict[str, Any] = {}
        active_multiline = None
        # Text extraction commonly concatenates PDF text operators without
        # preserving visual line breaks. Split only at known field labels.
        text = _LABEL_BOUNDARY.sub("\n", text.replace("‌", " "))
        for line in text.splitlines():
            match = _FIELD_LINE.match(line)
            if match:
                normalized_label = match.group(1).casefold().replace("‌", " ").strip()
                field = _NORMALIZED.get(normalized_label)
                active_multiline = field if field == "syllabus_text_fa" else None
                if field:
                    fields[field] = match.group(2).strip()
                elif active_multiline:
                    fields[active_multiline] += "\n" + line
            elif active_multiline:
                fields[active_multiline] = (str(fields.get(active_multiline, "")) + "\n" + line).strip()
        if not fields:
            errors.append({"pdf_page": page_number, "code": "UNSUPPORTED_PDF_TEMPLATE",
                           "missing_fields": ["registered labeled template fields"],
                           "message": "No supported labeled data template was found on this page."})
            continue
        fields["source_document"] = source_name
        fields["source_document_sha256"] = source_sha256
        fields["pdf_page_start"] = page_number
        fields["pdf_page_end"] = page_number
        fields["syllabus_source_pages"] = [page_number]
        records.append(fields)
    return records, errors
