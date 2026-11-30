"""Run the preregistered synthetic skill-gap stability evaluation."""

import argparse
import json
from pathlib import Path

from scripts.publish_synthetic_education import load_bundle, sha256_file
from tools.synthetic_stability import run_stability_evaluation


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Validated synthetic education v2 archive")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("docs/verification/synthetic-gap-stability-results.json"),
    )
    args = parser.parse_args()

    _, source_sha256, rows = load_bundle(args.archive)
    report = run_stability_evaluation(rows["university_courses"])
    report["education_archive_sha256"] = source_sha256
    report["report_version"] = 1
    report["education_row_counts"] = {
        dataset: len(values) for dataset, values in rows.items()
    }
    report["audit_report"] = "docs/verification/iran-data-intake-report.json"
    report["audit_report_sha256"] = sha256_file(
        Path(__file__).resolve().parents[1]
        / "docs" / "verification" / "iran-data-intake-report.json"
    )
    output_path = args.output
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "status": "evaluation_written",
        "output": output_path.as_posix(),
        "runs": len(report["runs"]),
        "generated_postings_across_runs": report["total_generated_postings_across_runs"],
        "minimum_passing_sample_size": report["minimum_sample_size_passing_all_seeds"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
