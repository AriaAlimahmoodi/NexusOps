"""Deterministic presentation of trusted execution evidence."""


def _plain(value, *, limit=500):
    if not isinstance(value, str):
        return ""
    return " ".join(value.split())[:limit]


def _course_witness_lines(evidence, *, fa):
    """Render bounded, source-backed details for the approved course witness join."""
    lines = []
    for row in evidence.data.get("rows", ()):
        if not isinstance(row, dict):
            continue
        key = row.get("key")
        program, course = key if isinstance(key, (tuple, list)) and len(key) == 2 else (None, None)
        program, course = _plain(program, limit=120), _plain(course, limit=120)
        title = f"{program} / {course}" if program and course else (course or program or "course key")
        status = row.get("status")
        if status != "matched":
            label = "بدون شاهد واجد شرایط" if fa else "no qualifying witness"
            lines.append(f"  {title}: {label}.")
            continue
        matches = [item for item in row.get("matches", ()) if isinstance(item, dict)
                   and item.get("review_status") == "approved"
                   and item.get("term_status") == "explicit_textual_mention"
                   and isinstance(item.get("skill_id"), str)]
        skills = row.get("documented_skills", ())
        skills = sorted({_plain(item, limit=120) for item in skills if isinstance(item, str) and item})
        if fa:
            lines.append(f"  {title}: مهارت‌های مستند: {', '.join(skills) if skills else 'بدون مورد ثبت‌شده'}.")
            lines.append(f"    شاهدهای صریحِ تأییدشده: {len(matches)}.")
        else:
            lines.append(f"  {title}: documented skill IDs: {', '.join(skills) if skills else 'none recorded'}.")
            lines.append(f"    approved explicit witnesses: {len(matches)}.")
        for item in matches[:10]:
            skill = _plain(item.get("skill_id"), limit=120)
            phrase = _plain(item.get("source_phrase"), limit=300)
            source = _plain(item.get("source"), limit=500)
            if phrase or source:
                lines.append(f"    {skill}: {phrase or ('شاهد متنی' if fa else 'textual witness')} — {source or ('منبع ثبت نشده' if fa else 'source not recorded')}.")
        if len(matches) > 10:
            lines.append("    نمایش حداکثر ۱۰ شاهد است؛ مجموعهٔ کامل در خروجی شواهد است." if fa else
                         "    Display is capped at 10 witnesses; the full set remains in evidence output.")
    return lines

def render_outcome(outcome, *, language, style=None):
    fa = language == "fa"
    lines = []
    for step in outcome.steps:
        evidence = step.read
        prefix = f"{step.goal_position + 1}. {evidence.dataset} [{evidence.scope}; {evidence.classification}]"
        if evidence.status != "success":
            lines.append(prefix + (": خواندن ناموفق." if fa else ": read failed."))
        elif evidence.operation == "metric":
            data = evidence.data
            name, value = data.get("computation_id"), data.get("result")
            lines.append(prefix + f": {name}")
            if data.get("status") == "not_computable":
                lines.append("محاسبه با شواهد موجود ممکن نیست." if fa else "Not computable from the available evidence.")
            elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
                lines.append(f"  {value} {data.get('unit') or ''}".rstrip())
            elif isinstance(value, dict):
                if name == "documented_content_alignment_ranking" and isinstance(value.get("courses"), list):
                    for row in value["courses"]:
                        lines.append(f"  {row['course_name']} ({row['program_id']} / {row['course_id']}) | "
                                     f"{row['percent']:.4f}% | {row['matched_skills']}/{row['documented_skills']}")
                elif name == "documented_market_curriculum_gap_ranking" and isinstance(value.get("skills"), list):
                    for row in value["skills"]:
                        lines.append(f"  {row['skill_id']} | {row['gap_percentage_points']:.4f} pp | "
                                     f"{row['market_share_percent']:.4f}% / {row['course_coverage_percent']:.4f}%")
                elif (isinstance(value.get("skills"), list) and type(value.get("posting_count")) is int):
                    lines.append("  " + " + ".join(str(skill) for skill in value["skills"][:2])
                                 + f" | {value['posting_count']}")
                else:
                    for key, count in list(value.items())[:100]:
                        if isinstance(key, str) and type(count) is int:
                            lines.append(f"  {key} | {count}")
            if type(data.get("numerator")) in (int, float) and type(data.get("denominator")) in (int, float):
                label = "صورت / مخرج" if fa else "Numerator / denominator"
                lines.append(f"  {label}: {data['numerator']} / {data['denominator']}.")
            if evidence.source:
                lines.append(("منبع: " if fa else "Source: ") + evidence.source)
            if data.get("scope_limitation"):
                lines.append(("محدودیت: " if fa else "Limitation: ") + str(data["scope_limitation"]))
        elif evidence.operation == "count" and type(evidence.data.get("total_documents")) is int:
            lines.append(prefix + f": {evidence.data['total_documents']}" +
                         (" سند." if fa else " documents."))
        elif evidence.operation in {"group", "rank"} and isinstance(evidence.data.get("buckets"), list):
            buckets = evidence.data["buckets"]
            lines.append(prefix + (f": {len(buckets)} گروه در پاسخ." if fa else
                                   f": {len(buckets)} groups returned."))
            # A requested ranking is itself the answer. Preserve its bounded
            # ordered rows even when the default prose style is brief.
            preview = len(buckets) if evidence.operation == "rank" else (10 if style == "detailed" else 3 if style != "concise" else 0)
            for bucket in buckets[:preview]:
                key = ", ".join(str(part) for part in bucket.get("key", ()))
                if type(bucket.get("documents")) is int:
                    lines.append(f"  {key} | {bucket['documents']}")
        elif evidence.operation == "select" and isinstance(evidence.data.get("records"), list):
            records = evidence.data["records"]
            count = len(records)
            lines.append(prefix + (f": {count} رکورد در پاسخ." if fa else f": {count} records returned."))
            # Course metadata is public and explicitly projected by the
            # authorized read. Keep its source alongside each displayed value.
            if evidence.dataset == "national_curriculum_catalog":
                labels = {"course_id": "شناسهٔ درس", "program_id": "برنامه",
                          "course_name_fa": "نام درس", "course_name_en": "نام انگلیسی",
                          "credits": "تعداد واحد", "source_document": "منبع",
                          "syllabus_source_pages": "صفحات منبع"}
                for record in records[:25]:
                    if not isinstance(record, dict):
                        continue
                    parts = []
                    for field, label in labels.items():
                        value = record.get(field)
                        if value is not None and isinstance(value, (str, int, float, list, tuple)):
                            parts.append(f"{label if fa else field}: {str(value)[:300]}")
                    if parts:
                        lines.append("  " + " | ".join(parts))
        elif evidence.relationship and isinstance(evidence.data.get("rows"), list):
            count = len(evidence.data["rows"])
            lines.append(prefix + (f": رابطهٔ {evidence.relationship}، {count} ردیف." if fa else
                                   f": {evidence.relationship}, {count} rows returned."))
            if evidence.relationship == "course_witness":
                lines.extend(_course_witness_lines(evidence, fa=fa))
        else:
            lines.append(prefix + (": شواهد ساختاریافته پیوست شده است." if fa else
                                   ": structured evidence attached."))
        if evidence.status == "success" and not evidence.complete:
            lines.append("نتیجه محدود و ناقص است." if fa else "Result is bounded and incomplete.")
        if evidence.relationship and evidence.limitations:
            lines.extend((f"محدودیت: {item}" if fa else f"Limitation: {item}")
                         for item in evidence.limitations if isinstance(item, str) and item)
    verified = outcome.status == "success" and outcome.complete
    if fa:
        headings = {
            "formal": ("نتیجهٔ تأییدشده بر اساس داده‌های خوانده‌شده:" if verified else "نتیجهٔ کامل تأیید نشد:"),
            "academic": ("یافتهٔ حاصل از خوانش داده‌ها (با حفظ دامنه و طبقه‌بندی):" if verified else "یافته کامل تأیید نشد:"),
            "educational": ("نتیجهٔ تأییدشده و واحد شمارش:" if verified else "نتیجهٔ کامل تأیید نشد:"),
            "concise": ("نتیجهٔ تأییدشده:" if verified else "تأیید کامل نشد:"),
            "detailed": ("گزارش نتیجهٔ تأییدشده:" if verified else "گزارش: نتیجهٔ کامل تأیید نشد:"),
            "conversational": ("نتیجهٔ تأییدشده:" if verified else "نتیجهٔ کامل تأیید نشد:"),
        }
    else:
        headings = {
            "formal": ("Verified result based on retrieved data:" if verified else "Complete result not verified:"),
            "academic": ("Finding from the retrieved data (scope and classification retained):" if verified else "Finding not fully verified:"),
            "educational": ("Verified result and its counting unit:" if verified else "Complete result not verified:"),
            "concise": ("Verified:" if verified else "Not fully verified:"),
            "detailed": ("Verified result report:" if verified else "Report: complete result not verified:"),
            "conversational": ("Verified result:" if verified else "No complete verified result:"),
        }
    heading = headings.get(style, headings["conversational"]) if isinstance(style, str) else headings["conversational"]
    if style == "academic":
        sources = tuple(dict.fromkeys(step.read.source for step in outcome.steps if step.read.source))
        if sources:
            lines.append(("منابع: " if fa else "Sources: ") + ", ".join(sources) + ".")
        if any(step.read.classification == "synthetic" for step in outcome.steps):
            lines.append("دامنهٔ یافته‌های مصنوعی، سناریوی ثبت‌شده است." if fa else
                         "Synthetic findings apply to the stored scenario.")
    if style == "detailed":
        lines.append((f"درخواست‌های خواندن: {outcome.requests}." if fa else
                      f"Backend reads: {outcome.requests}."))
    if style in {"educational", "detailed"}:
        for step in outcome.steps:
            evidence = step.read
            if evidence.status != "success":
                continue
            unit = evidence.count_unit
            if unit:
                if fa:
                    unit_label = {"documents": "اسناد", "group buckets": "گروه‌های متمایز"}.get(unit, unit)
                    lines.append(f"واحد شمارش: {unit_label}.")
                else:
                    lines.append(f"Counting unit: {unit}.")
            if style == "detailed":
                lines.append((f"ردیابی: {evidence.trace_id}." if fa else
                              f"Trace: {evidence.trace_id}."))
    return "\n".join([heading, *lines])
