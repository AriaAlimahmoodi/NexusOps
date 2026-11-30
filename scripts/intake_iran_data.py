"""Run read-only preparation, extraction and canonical preflight for Iran inputs."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.iran_data_intake import run_iran_data_intake


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--source-dir",
        required=True,
        type=Path,
        help="External folder containing the source manifest, XLSX and PDFs.",
    )
    parser.add_argument(
        "--report",
        type=Path,
        default=Path("docs/verification/iran-data-intake-report.json"),
        help="Generated review report path (default: docs/verification/iran-data-intake-report.json).",
    )
    parser.add_argument(
        "--observed-at",
        help="Optional ISO-8601 timestamp with timezone for deterministic reruns.",
    )
    args = parser.parse_args()

    try:
        report = run_iran_data_intake(
            args.source_dir,
            observed_at=args.observed_at,
        )
    except (OSError, UnicodeError, ValueError, TypeError, KeyError) as error:
        parser.error(str(error))

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    summary = {
        "report_path": str(args.report),
        "input_files_verified": sum(bool(row["matches"]) for row in report["input_files"]),
        "job_source_rows": report["job_ads"]["source_rows"],
        "job_preflight_candidates": report["job_ads"]["preflight_candidate_count"],
        "job_preflight_valid": report["job_ads"]["ready_candidate_count"],
        "job_preflight_invalid": report["job_ads"]["preflight_rejected_candidate_count"],
        "job_preflight_decision": report["job_ads"]["preflight_decision"],
        "job_quarantined_rows": len(report["job_ads"]["quarantined_rows"]),
        "job_title_review_rows": report["job_ads"]["needs_review_title_count"],
        "job_title_review_in_scope_rows": len(report["job_ads"]["needs_review_title_rows"]),
        "job_unrelated_title_count": report["job_ads"]["title_category_counts"].get("unrelated", 0),
        "job_unrelated_in_scope_rows": len(report["job_ads"]["unrelated_title_rows"]),
        "bsc_coded_candidates": report["curricula"]["bachelor_continuous"]["coded_candidate_count"],
        "bsc_course_titles_for_review": report["curricula"]["bachelor_continuous"]["course_name_review_count"],
        "bsc_structural_extraction_valid": report["curricula"]["bachelor_continuous"]["structural_extraction_valid"],
        "bsc_canonical_extraction_valid": report["curricula"]["bachelor_continuous"]["canonical_extraction_valid"],
        "graduate_form_candidates": report["curricula"]["graduate_reference"]["form_candidate_count"],
        "graduate_structural_extraction_valid": report["curricula"]["graduate_reference"]["structural_extraction_valid"],
        "elasticsearch_write_performed": report["publication"]["elasticsearch_write_performed"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if report["job_ads"]["preflight_decision"] == "preflight_passed" else 1


if __name__ == "__main__":
    sys.exit(main())
