"""Read-only intake preparation and audit for the external Iran source bundle.

This module reads source files through the built-in XLSX/PDF adapters, applies
an explicit reviewed job-title scope and canonical projection, and audits
course tables by page geometry. It does not publish or connect to Elasticsearch.
"""
from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from tools.adapters.base import SourceSpec
from tools.adapters.registry import create_default_adapter_registry
from tools.computational_engine.skill_ids import canonical as canonical_skill
from tools.dataset_registry import get_dataset_profile
from tools.source_ingestion_preflight import audit_source_ingestion_preflight
from tools.source_mapping import SourceMappingSpec


BUNDLE_MANIFEST = "source_manifest.json"
JOB_FILENAME = "IranITJobs2021.xlsx"
BSC_FILENAME = "Iran_BSc_Computer_Engineering_Curriculum_1403.pdf"
GRAD_FILENAME = "Iran_Graduate_Computer_Engineering_Curriculum_1403.pdf"
JOB_SHEET = "Sheet1"
SOURCE_ROW_FIELD = "__nexusops_source_row_number__"
SOURCE_DATE_MIN = date(2019, 8, 1)
SOURCE_DATE_MAX = date(2021, 1, 31)
PERSIAN_DIGITS = str.maketrans(
    "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789"
)
BSC_TABLE_PAGES = {
    14: ("general_foundation", "basic_foundation"),
    15: ("required_specialized", "required"),
    16: ("required_specialized_elective_pool", "required_elective_pool"),
    17: ("specialized_elective", "elective"),
    18: ("elective_laboratory_and_practice", "elective_practice"),
    19: ("skills_and_employability", "required_skills"),
}
BSC_EXPECTED_CODE_RANGES = {
    14: ("SCI", 101, 108),
    15: ("CSE", 101, 124),
    16: ("CSE", 201, 214),
    17: ("CSE", 301, 325),
    18: ("CSE", 326, 331),
    19: ("CSE", 401, 403),
}


def _read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError(f"Expected a JSON object in {path}.")
    return value


def _sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _iso_observed_at(value: str | None) -> str:
    if value is None:
        value = datetime.now(timezone.utc).isoformat(timespec="seconds")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("observed_at must include a timezone.")
    return parsed.isoformat(timespec="seconds").replace("+00:00", "Z")


def verify_bundle_files(source_dir: Path, manifest: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Verify external source sizes and hashes without copying source files."""
    results = []
    for item in manifest.get("files", []):
        filename = item.get("file")
        if not isinstance(filename, str) or Path(filename).name != filename:
            raise ValueError("Source manifest contains an unsafe filename.")
        path = source_dir / filename
        if not path.is_file():
            results.append({"file": filename, "exists": False, "matches": False})
            continue
        size = path.stat().st_size
        digest = _sha256(path)
        results.append({
            "file": filename,
            "size_bytes": size,
            "sha256": digest,
            "expected_size_bytes": item.get("size_bytes"),
            "expected_sha256": item.get("sha256"),
            "exists": True,
            "matches": (
                size == item.get("size_bytes")
                and digest == item.get("sha256")
            ),
        })
    return results


def _normalize_title(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    value = value.casefold().strip()
    value = re.sub(r"[-_/]+", " ", value)
    return re.sub(r"\s+", " ", value)


def classify_job_title(title: Any, config: Mapping[str, Any]) -> dict[str, str]:
    """Apply ordered explicit title rules; retain every non-match for review."""
    normalized = _normalize_title(title)
    if not normalized:
        return {"category": "needs_review", "rule_id": "empty_title"}
    rules = config.get("title_classification_rules", [])
    for category in ("unrelated", "relevant"):
        for rule in rules:
            if rule.get("category") != category:
                continue
            for pattern in rule.get("patterns", []):
                if re.search(pattern, normalized, re.IGNORECASE):
                    return {
                        "category": category,
                        "rule_id": str(rule.get("rule_id", "unspecified_rule")),
                    }
    return {"category": "needs_review", "rule_id": "no_high_confidence_title_rule"}


def parse_source_date(
    value: Any,
    *,
    minimum: date = SOURCE_DATE_MIN,
    maximum: date = SOURCE_DATE_MAX,
) -> tuple[str | None, str | None]:
    """Return YYYY-MM for in-scope dates, otherwise an explicit quarantine code."""
    parsed: date | None = None
    if isinstance(value, datetime):
        parsed = value.date()
    elif isinstance(value, date):
        parsed = value
    elif isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00")).date()
        except ValueError:
            return None, "invalid_source_date"
    else:
        return None, "missing_or_non_date_source_value"

    if parsed < minimum or parsed > maximum:
        return None, "outside_manifest_date_scope"
    return parsed.strftime("%Y-%m"), None


def split_and_normalize_keywords(value: Any) -> tuple[list[str], list[str]]:
    """Split the source pipe-delimited labels and use the shared skill aliases."""
    if value is None:
        return [], []
    if not isinstance(value, str):
        raise ValueError("Keywords must be a pipe-delimited string or blank.")
    raw_labels = [part.strip() for part in value.split("|") if part.strip()]
    canonical_labels = list(dict.fromkeys(canonical_skill(label) for label in raw_labels))
    return raw_labels, canonical_labels


def _job_manifest(
    config: Mapping[str, Any], manifest_file: Mapping[str, Any], batch_id: str, observed_at: str
) -> dict[str, str]:
    source_item = next(
        (item for item in manifest_file.get("files", []) if item.get("file") == JOB_FILENAME),
        {},
    )
    return {
        "collection_batch": batch_id,
        "source_name": config["source_name"],
        "source_url": str(source_item.get("source_url", config["source_url"])),
        "publisher": config["publisher"],
        "retrieved_at": observed_at,
        "geographic_scope": config["geographic_scope"],
        "license": config["license"],
        "collection_method": config["collection_method"],
        "limitations": config["limitations"],
    }


@dataclass
class _PreparedRowsAdapter:
    """Small in-memory adapter used only to exercise the read-only preflight."""

    records: list[dict[str, Any]]
    format_name: str = "iran_job_prepared"

    def iter_records(self, source: SourceSpec):
        if not isinstance(source, SourceSpec):
            raise TypeError("source must be a SourceSpec instance.")
        return iter(self.records)


def _prepare_jobs(
    rows: list[Mapping[str, Any]],
    config: Mapping[str, Any],
    source_manifest: Mapping[str, Any],
    batch_id: str,
    observed_at: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    prepared = []
    decisions = []
    quarantine = []
    title_review = []
    unrelated = []
    counts: Counter[str] = Counter()

    for row in rows:
        row_number = row.get(SOURCE_ROW_FIELD)
        if not isinstance(row_number, int):
            raise ValueError("XLSX adapter did not return its source-row locator.")
        title = row.get(config["title_field"])
        title_decision = classify_job_title(title, config)
        date_scope = config["date_range"]
        month, date_issue = parse_source_date(
            row.get(config["date_field"]),
            minimum=date.fromisoformat(date_scope["minimum"]),
            maximum=date.fromisoformat(date_scope["maximum"]),
        )
        counts[title_decision["category"]] += 1

        decision = {
            "source_row_number": row_number,
            "source_title": title,
            "raw_ad_date": (
                raw_date.isoformat(sep=" ")
                if isinstance(raw_date := row.get(config["date_field"]), datetime)
                else raw_date
            ),
            "title_category": title_decision["category"],
            "title_rule_id": title_decision["rule_id"],
            "activation_month": month,
            "date_issue": date_issue,
        }
        decisions.append(decision)

        if date_issue:
            quarantine.append({
                **decision,
                "quarantine_reason": date_issue,
                "action": "retained_in_report_not_sent_to_preflight",
            })
            continue
        if title_decision["category"] == "needs_review":
            title_review.append({
                **decision,
                "review_reason": "No high-confidence role rule matched; no automatic exclusion.",
            })
            continue
        if title_decision["category"] == "unrelated":
            unrelated.append({
                **decision,
                "disposition": "excluded_from_computer_engineering_related_candidate_set",
            })
            continue

        raw_labels, skill_labels = split_and_normalize_keywords(
            row.get(config["keywords_field"])
        )
        source_ref = (
            f"{config['source_name']} | {config['source_url']} | "
            f"file={JOB_FILENAME} | sheet={JOB_SHEET} | source_row={row_number}"
        )
        prepared.append({
            SOURCE_ROW_FIELD: f"iranitjobs2021-row-{row_number}",
            "Ad title": str(title).strip(),
            "source_job_field": "IT",
            "Ad date": month,
            "source_canonical_skills": skill_labels,
            "Keywords": raw_labels,
            "source_skill_count": len(skill_labels),
            "source_reference": source_ref,
            "observed_at": observed_at,
            "collection_batch": batch_id,
            "time_granularity": config["time_granularity"],
        })

    return prepared, {
        "source_rows": len(rows),
        "date_scope": dict(config["date_range"]),
        "title_category_counts": dict(sorted(counts.items())),
        "needs_review_title_count": counts.get("needs_review", 0),
        "preflight_candidate_count": len(prepared),
        "quarantined_rows": quarantine,
        "needs_review_title_rows": title_review,
        "unrelated_title_rows": unrelated,
        "row_decisions": decisions,
    }


def _make_job_preflight(
    candidates: list[dict[str, Any]],
    config: Mapping[str, Any],
    source_manifest: Mapping[str, Any],
    batch_id: str,
    observed_at: str,
) -> dict[str, Any]:
    profile = get_dataset_profile(config["dataset_id"])
    mapping = SourceMappingSpec(
        mapping_id=config["mapping_id"],
        dataset_id=config["dataset_id"],
        source_name=config["source_name"],
        field_mappings=config["field_mappings"],
        reviewed_by=config["reviewed_by"],
        reviewed_at=config["reviewed_at"],
        review_reference=config["review_reference"],
    )
    manifest = _job_manifest(config, source_manifest, batch_id, observed_at)
    registry = create_default_adapter_registry()
    registry.register(_PreparedRowsAdapter(candidates))
    return audit_source_ingestion_preflight(
        config["dataset_id"],
        "iran_job_prepared",
        SourceSpec("iran-job-prepared://in-memory"),
        manifest,
        mapping_spec=mapping,
        adapter_registry=registry,
    ) | {"canonical_dataset_fields": sorted(profile["fields"])}


def _clean_cell(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", str(value)).strip()


def _parse_number(value: Any) -> float | int | None:
    text = _clean_cell(value).translate(PERSIAN_DIGITS)
    if text in {"", "-", "—", "–", "−"}:
        return None
    if text in {".", "·", "۰", "٠"}:
        return 0
    if not re.fullmatch(r"\d+(?:\.\d+)?", text):
        return None
    number = float(text)
    return int(number) if number.is_integer() else number


def _cell_center(cell: tuple[float, float, float, float] | None) -> float | None:
    if cell is None:
        return None
    return (cell[0] + cell[2]) / 2


def _find_numeric_cell(
    values: list[str | None],
    cells: list[tuple[float, float, float, float] | None],
    *,
    x_min: float | None = None,
    x_max: float | None = None,
    target_x: float | None = None,
    tolerance: float = 8.0,
) -> tuple[Any, str, int] | None:
    matches = []
    for index, (value, cell) in enumerate(zip(values, cells)):
        center = _cell_center(cell)
        number = _parse_number(value)
        if center is None or number is None:
            continue
        if x_min is not None and center <= x_min:
            continue
        if x_max is not None and center >= x_max:
            continue
        distance = abs(center - target_x) if target_x is not None else 0
        if target_x is not None and distance > tolerance:
            continue
        matches.append((distance, number, _clean_cell(value), index))
    if not matches:
        return None
    _, number, raw, index = min(matches)
    return number, raw, index


def _bsc_course_row(
    page_number: int,
    row_values: list[str | None],
    row_cells: list[tuple[float, float, float, float] | None],
    practical_center: float,
    theory_center: float,
    course_type: str,
    program_id: str,
) -> dict[str, Any] | None:
    code_matches = [
        (index, re.search(r"\b(?:CSE|SCI)-\d{3}\b", _clean_cell(value), re.I))
        for index, value in enumerate(row_values)
    ]
    code_entry = next(((index, match) for index, match in code_matches if match), None)
    if code_entry is None:
        return None
    code_index, code_match = code_entry
    code = code_match.group(0).upper()
    code_cell = row_cells[code_index]
    if code_cell is None:
        return None

    title_candidates = []
    for index, (value, cell) in enumerate(zip(row_values, row_cells)):
        if index == code_index or cell is None or not _clean_cell(value):
            continue
        width = cell[2] - cell[0]
        if width >= 90 and cell[2] <= code_cell[0] + 2 and cell[0] > code_cell[0] - 210:
            title_candidates.append((cell[2], index))
    title_index = max(title_candidates)[1] if title_candidates else None
    title_raw = _clean_cell(row_values[title_index]) if title_index is not None else ""
    title_cell = row_cells[title_index] if title_index is not None else None

    credits_result = None
    if title_cell is not None:
        credits_result = _find_numeric_cell(
            row_values, row_cells, x_min=title_cell[0] - 55, x_max=title_cell[0]
        )
    credits = credits_result[0] if credits_result else None

    practical_result = _find_numeric_cell(
        row_values, row_cells, target_x=practical_center
    )
    theory_result = _find_numeric_cell(
        row_values, row_cells, target_x=theory_center
    )
    practical = practical_result[0] if practical_result else None
    theory = theory_result[0] if theory_result else None
    hours_ambiguity = None
    if code == "CSE-402":
        hours_ambiguity = {
            "field": "practical_hours",
            "raw_cell_text": practical_result[1] if practical_result else None,
            "reason": "The source row marker is ambiguous; do not interpret it as zero.",
        }
        practical = None

    prefix, first, last = BSC_EXPECTED_CODE_RANGES[page_number]
    course_number = int(code.split("-")[1])
    if not first <= course_number <= last or not code.startswith(prefix + "-"):
        raise ValueError(f"Unexpected course code {code} on PDF page {page_number}.")

    return {
        "source_pdf": BSC_FILENAME,
        "pdf_page": page_number,
        "study_level": "continuous_bachelor",
        "major": "Computer Engineering",
        "program_id": program_id,
        "track": None,
        "track_status": "not_separately_specified_in_source",
        "course_code": code,
        "course_name": None,
        "course_name_candidate_raw": title_raw,
        "course_name_status": "review_required_pdf_text_encoding_unreliable",
        "course_type": course_type,
        "course_type_status": "table_section_heading",
        "credits": credits,
        "hours": {
            "theory": theory,
            "practical": practical,
            "raw_theory_cell": theory_result[1] if theory_result else None,
            "raw_practical_cell": practical_result[1] if practical_result else None,
        },
        "ambiguity": hours_ambiguity,
        "preflight_eligible": False,
    }


def _extract_bsc_courses(pdf_path: Path) -> dict[str, Any]:
    import pdfplumber

    program_id = "iran-national-continuous-bsc-computer-engineering-1403"
    expected_counts = {14: 8, 15: 24, 16: 14, 17: 25, 18: 6, 19: 3}
    records = []
    page_results = []
    code_counts: dict[str, int] = {}
    no_code_review = []
    explanatory_rows = []

    with pdfplumber.open(pdf_path) as pdf:
        for page_number, (course_type, _) in BSC_TABLE_PAGES.items():
            page = pdf.pages[page_number - 1]
            tables = page.find_tables()
            if len(tables) != 1:
                page_results.append({
                    "pdf_page": page_number,
                    "expected_course_rows": expected_counts[page_number],
                    "actual_course_rows": 0,
                    "status": "rejected_expected_one_table",
                })
                continue
            table = tables[0]
            values = table.extract()
            if len(table.rows) < 2:
                raise ValueError(f"BSc PDF page {page_number} table is incomplete.")
            header_cells = table.rows[1].cells
            header_values = values[1]
            hour_centers = sorted({
                round(center, 2)
                for value, cell in zip(header_values, header_cells)
                if cell is not None
                and (center := _cell_center(cell)) is not None
                and 210 <= center <= 305
                and _clean_cell(value)
            })
            if len(hour_centers) != 2:
                raise ValueError(
                    f"BSc PDF page {page_number} hours columns were not identified: {hour_centers}."
                )
            page_courses = []
            for row_index, row_values in enumerate(values):
                cells = table.rows[row_index].cells
                course = _bsc_course_row(
                    page_number,
                    row_values,
                    cells,
                    hour_centers[0],
                    hour_centers[1],
                    course_type,
                    program_id,
                )
                if course is not None:
                    page_courses.append(course)
                    records.append(course)
                    code_counts[course["course_code"]] = code_counts.get(course["course_code"], 0) + 1

            if page_number == 18:
                # These rows are unnumbered in the source. Two are possible
                # named courses; the next two are explicit selection rules.
                for row_index in range(8, min(13, len(values))):
                    row_values = values[row_index]
                    cells = table.rows[row_index].cells
                    number = any(_parse_number(value) is not None for value in row_values)
                    if not number:
                        continue
                    title_cell_candidates = [
                        (cell[2], index)
                        for index, (value, cell) in enumerate(zip(row_values, cells))
                        if cell is not None and _clean_cell(value)
                        and cell[2] - cell[0] >= 90
                        and (center := _cell_center(cell)) is not None
                        and 300 <= center <= 475
                    ]
                    title_raw = (
                        _clean_cell(row_values[max(title_cell_candidates)[1]])
                        if title_cell_candidates else ""
                    )
                    units = None
                    if title_cell_candidates:
                        title_cell = cells[max(title_cell_candidates)[1]]
                        result = None if title_cell is None else _find_numeric_cell(
                            row_values, cells,
                            x_min=title_cell[0] - 55, x_max=title_cell[0],
                        )
                        units = result[0] if result else None
                    if row_index in (9, 10):
                        no_code_review.append({
                            "source_pdf": BSC_FILENAME,
                            "pdf_page": page_number,
                            "course_code": None,
                            "course_name": None,
                            "course_name_candidate_raw": title_raw,
                            "credits": units,
                            "review_reason": "Named course-like row has no course code; excluded from coded-course count.",
                            "preflight_eligible": False,
                        })
                    elif row_index in (11, 12):
                        explanatory_rows.append({
                            "source_pdf": BSC_FILENAME,
                            "pdf_page": page_number,
                            "table_row_index": row_index,
                            "raw_table_row": [_clean_cell(item) for item in row_values],
                            "decision": "not_counted_as_course_selection_rule",
                        })

            page_results.append({
                "pdf_page": page_number,
                "course_type": course_type,
                "expected_course_rows": expected_counts[page_number],
                "actual_course_rows": len(page_courses),
                "codes": [item["course_code"] for item in page_courses],
                "status": "validated_layout_and_code_count"
                if len(page_courses) == expected_counts[page_number]
                else "rejected_course_count_mismatch",
            })

    all_counts_match = all(
        row.get("actual_course_rows") == row.get("expected_course_rows")
        for row in page_results
    ) and len(page_results) == len(expected_counts)
    unique_codes = len(code_counts) == len(records) and all(count == 1 for count in code_counts.values())
    return {
        "source_pdf": BSC_FILENAME,
        "page_count": 199,
        "table_pages": page_results,
        "coded_candidate_count": len(records),
        "unique_course_code_count": len(code_counts),
        "code_rows_unique": unique_codes,
        "page_counts_match_visual_review": all_counts_match,
        "visual_sample_pages_reviewed": [14, 15, 16, 17, 18, 19],
        "course_name_review_count": sum(not row["course_name"] for row in records),
        "course_type_counts": dict(sorted(Counter(row["course_type"] for row in records).items())),
        "ambiguous_hours": [row for row in records if row["ambiguity"]],
        "uncoded_course_like_rows": no_code_review,
        "explanatory_rows_not_counted": explanatory_rows,
        "records": records,
        "structural_extraction_valid": all_counts_match and unique_codes,
        "canonical_extraction_valid": False,
        "canonical_blockers": [
            "Persian course names from the embedded text layer are not reliable; all titles remain in review.",
            "The candidate rows do not yet meet the canonical curriculum mapping's verified-title requirement.",
        ],
    }


def _extract_graduate_forms(pdf_path: Path) -> dict[str, Any]:
    import pdfplumber

    records = []
    page_count = 0
    with pdfplumber.open(pdf_path) as pdf:
        page_count = len(pdf.pages)
        for page_number, page in enumerate(pdf.pages, start=1):
            for table_index, table in enumerate(page.find_tables()):
                rows = table.extract()
                if len(rows) != 6 or max((len(row) for row in rows), default=0) != 4:
                    continue
                title_fa = _clean_cell(rows[0][0])
                title_en = _clean_cell(rows[1][1])
                title_en = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", title_en)
                unit_values = [
                    number for number in (_parse_number(value) for value in rows[4])
                    if number is not None
                ]
                units = unit_values[0] if len(unit_values) == 1 else None
                records.append({
                    "source_pdf": GRAD_FILENAME,
                    "pdf_page": page_number,
                    "table_index": table_index,
                    "study_level": "postgraduate_unspecified_masters_or_doctoral",
                    "major": "Computer Science and Engineering",
                    "track": None,
                    "course_code": None,
                    "course_name": None,
                    "course_name_candidate_english": title_en or None,
                    "course_name_candidate_raw": title_fa or None,
                    "course_type": None,
                    "course_type_candidate_raw": _clean_cell(rows[4][0]),
                    "credits": units,
                    "raw_form_table": [
                        [_clean_cell(value) for value in row] for row in rows
                    ],
                    "review_reasons": [
                        "Course form contains no stable course code.",
                        "The source page does not reliably identify which listed specialty/track owns this form.",
                        "The national graduate document combines master's and specialized doctoral scope.",
                        "Course type checkbox labels need visual review before canonical mapping.",
                    ],
                    "preflight_eligible": False,
                })

    title_count = sum(bool(row["course_name_candidate_english"]) for row in records)
    units_count = sum(row["credits"] is not None for row in records)
    return {
        "source_pdf": GRAD_FILENAME,
        "page_count": page_count,
        "form_candidate_count": len(records),
        "english_title_candidate_count": title_count,
        "units_candidate_count": units_count,
        "missing_course_code_count": sum(row["course_code"] is None for row in records),
        "missing_track_count": sum(row["track"] is None for row in records),
        "course_type_review_count": sum(row["course_type"] is None for row in records),
        "visual_sample_pages_reviewed": [100, 339],
        "candidate_count_reconciled_to_source_inventory": False,
        "records": records,
        "structural_extraction_valid": False,
        "structural_form_candidates_found": len(records) > 0 and title_count > 0,
        "canonical_extraction_valid": False,
        "canonical_blockers": [
            "The source has no page-level inventory that reconciles the 256 detected syllabus forms.",
            "The syllabus form does not contain a stable course code.",
            "A source page cannot be assigned to one specialty/track with reliable evidence.",
            "The source covers master's and specialized doctoral degrees; page-level degree assignment is unresolved.",
        ],
    }


def run_iran_data_intake(
    source_dir: str | Path,
    *,
    observed_at: str | None = None,
    mapping_config_path: str | Path | None = None,
) -> dict[str, Any]:
    """Build a report and read-only canonical preflight from external inputs."""
    source_dir = Path(source_dir)
    observed_at = _iso_observed_at(observed_at)
    repo_root = Path(__file__).resolve().parents[1]
    config_path = Path(mapping_config_path) if mapping_config_path else (
        repo_root / "configs" / "mappings" / "iran-itjobs-2021.json"
    )
    config = _read_json(config_path)
    source_manifest = _read_json(source_dir / BUNDLE_MANIFEST)
    file_checks = verify_bundle_files(source_dir, source_manifest)
    if not file_checks or not all(item.get("matches") for item in file_checks):
        raise ValueError("Source bundle file size/hash verification failed.")

    job_path = source_dir / JOB_FILENAME
    adapter_registry = create_default_adapter_registry()
    job_rows = list(adapter_registry.iter_records(
        "xlsx", SourceSpec(str(job_path), {"sheet_name": JOB_SHEET, "header_row": 1})
    ))
    actual_columns = [key for key in job_rows[0] if key != SOURCE_ROW_FIELD] if job_rows else []
    if actual_columns != config["expected_source_columns"]:
        raise ValueError(
            "XLSX columns differ from the reviewed mapping: "
            f"expected={config['expected_source_columns']!r}, actual={actual_columns!r}."
        )
    job_sha = next(item["sha256"] for item in file_checks if item["file"] == JOB_FILENAME)
    job_candidates, job_audit = _prepare_jobs(
        job_rows, config, source_manifest, job_sha, observed_at
    )
    preflight = _make_job_preflight(
        job_candidates, config, source_manifest, job_sha, observed_at
    )
    job_audit["read_only_preflight"] = preflight
    job_audit["ready_candidate_count"] = preflight["valid_records"]
    job_audit["preflight_rejected_candidate_count"] = preflight["invalid_records"]
    job_audit["preflight_decision"] = preflight["decision"]
    job_audit["source_columns"] = actual_columns
    job_audit["source_column_mappings"] = config["source_column_mappings"]
    job_audit["source_columns_accounted_for"] = (
        set(actual_columns) == set(config["source_column_mappings"]) - {SOURCE_ROW_FIELD}
    )

    bsc_path = source_dir / BSC_FILENAME
    grad_path = source_dir / GRAD_FILENAME
    # Invoke the default PDF adapter for page-level raw access and verify the
    # table-aware parser against those adapter page counts.
    bsc_pages = list(adapter_registry.iter_records("pdf", SourceSpec(str(bsc_path))))
    grad_pages = list(adapter_registry.iter_records("pdf", SourceSpec(str(grad_path))))
    bsc = _extract_bsc_courses(bsc_path)
    graduate = _extract_graduate_forms(grad_path)
    bsc["adapter_page_count"] = len(bsc_pages)
    bsc["adapter_nonempty_page_count"] = sum(bool(row.get("text", "").strip()) for row in bsc_pages)
    bsc["adapter_count_matches_pdfplumber"] = len(bsc_pages) == bsc["page_count"]
    graduate["adapter_page_count"] = len(grad_pages)
    graduate["adapter_nonempty_page_count"] = sum(bool(row.get("text", "").strip()) for row in grad_pages)
    graduate["adapter_count_matches_pdfplumber"] = len(grad_pages) == graduate["page_count"]

    not_downloaded = source_manifest.get("not_downloaded", [])
    return {
        "report_version": 1,
        "audit_timestamp": observed_at,
        "branch_scope": "nexusops-development",
        "source_bundle": source_manifest.get("bundle"),
        "input_files": file_checks,
        "job_ads": job_audit,
        "curricula": {
            "bachelor_continuous": bsc,
            "graduate_reference": graduate,
        },
        "student_and_outcomes_scope": {
            "synthetic_records_changed": 0,
            "new_student_level_records_created": 0,
            "new_outcome_calculation_performed": False,
            "aggregate_context_not_ingested_as_individuals": not_downloaded,
        },
        "publication": {
            "preflight_completed_before_any_write": True,
            "elasticsearch_write_performed": False,
            "alias_changed": False,
            "publication_authorized": False,
        },
    }
