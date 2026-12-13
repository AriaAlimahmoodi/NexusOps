"""Deterministic presentation of trusted execution evidence."""

def render_outcome(outcome, *, language, style=None):
    fa = language == "fa"
    lines = []
    for step in outcome.steps:
        evidence = step.read
        prefix = f"{step.goal_position + 1}. {evidence.dataset} [{evidence.scope}; {evidence.classification}]"
        if evidence.status != "success":
            lines.append(prefix + (": خواندن ناموفق." if fa else ": read failed."))
        elif evidence.operation == "count" and type(evidence.data.get("total_documents")) is int:
            lines.append(prefix + f": {evidence.data['total_documents']}" +
                         (" سند." if fa else " documents."))
        elif evidence.operation in {"group", "rank"} and isinstance(evidence.data.get("buckets"), list):
            buckets = evidence.data["buckets"]
            lines.append(prefix + (f": {len(buckets)} گروه در پاسخ." if fa else
                                   f": {len(buckets)} groups returned."))
            preview = 10 if style == "detailed" else 3 if style != "concise" else 0
            for bucket in buckets[:preview]:
                key = ", ".join(str(part) for part in bucket.get("key", ()))
                if type(bucket.get("documents")) is int:
                    lines.append(f"  {key} | {bucket['documents']}")
        elif evidence.operation == "select" and isinstance(evidence.data.get("records"), list):
            count = len(evidence.data["records"])
            lines.append(prefix + (f": {count} رکورد در پاسخ." if fa else f": {count} records returned."))
        elif evidence.relationship and isinstance(evidence.data.get("rows"), list):
            count = len(evidence.data["rows"])
            lines.append(prefix + (f": رابطهٔ {evidence.relationship}، {count} ردیف." if fa else
                                   f": {evidence.relationship}, {count} rows returned."))
        else:
            lines.append(prefix + (": شواهد ساختاریافته پیوست شده است." if fa else
                                   ": structured evidence attached."))
        if evidence.status == "success" and not evidence.complete:
            lines.append("نتیجه محدود و ناقص است." if fa else "Result is bounded and incomplete.")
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
    heading = headings.get(style, headings["conversational"])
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
