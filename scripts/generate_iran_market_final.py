"""Generate the final synthetic Iran labor-market CSV from the reviewed pilot."""
from argparse import ArgumentParser
from calendar import monthrange
from collections import Counter
import csv
from datetime import date, timedelta
import hashlib
import io
import json
from pathlib import Path
from random import Random

from tools.dataset_registry import canonical_mapping
from tools.persian_ui.synthetic_postings import IRAN_CE_POSTINGS_ID, _timestamp, validated_postings

PILOT_SHA256 = "c32b722859e53d88e712135444ada333b339de0e5283f282d1a30900f90f6f13"
BATCH = "synthetic-iran-ce-final-2020-2025-v1"
SEED = 20251210
SCALE = 100
YEARS = dict(zip(map(str, range(2020, 2026)), (12000, 14500, 17000, 20000, 18500, 18000)))


def generate(pilot, output, observed_at):
    raw = pilot.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PILOT_SHA256:
        raise ValueError("Reference CSV does not match the reviewed pilot digest.")
    _timestamp(observed_at)
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    fields = reader.fieldnames
    templates = list(validated_postings(reader, set(canonical_mapping(IRAN_CE_POSTINGS_ID)["properties"])))
    years = Counter(r["published_at"][:4] for r in templates)
    months = Counter(r["activation_month"] for r in templates)
    job_fields = Counter(r["job_field"] for r in templates)
    if (len(templates) != 1000 or len(fields) != 18 or len(months) != 72 or len(job_fields) != 12
            or {k: v * SCALE for k, v in years.items()} != YEARS):
        raise ValueError("Reference pilot distribution differs from the generation contract.")

    rng = Random(SEED)
    sequence = 0
    with output.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for _ in range(SCALE):
            rng.shuffle(templates)
            for template in templates:
                sequence += 1
                year, month = map(int, template["activation_month"].split("-"))
                original = date.fromisoformat(template["published_at"])
                # Sample a different valid day from the same synthetic month.
                day = rng.randrange(1, monthrange(year, month)[1])
                day += day >= original.day
                published = date(year, month, day)
                duration = date.fromisoformat(template["valid_until"]) - date.fromisoformat(template["valid_from"])
                row = dict(template, posting_id=f"syn-ir-ce-final-v1-{sequence:06}",
                           collection_batch=BATCH, generator="nexusops_iran_ce_final",
                           generation_version="1.0.0", observed_at=observed_at,
                           source="NexusOps synthetic scenario derived from reviewed pilot distributions",
                           published_at=published.isoformat(), valid_from=published.isoformat(),
                           valid_until=(published + timedelta(days=duration.days)).isoformat())
                for field in ("skills", "raw_skill_labels"):
                    row[field] = json.dumps(row[field], ensure_ascii=False, separators=(",", ":"))
                writer.writerow(row)

    with output.open("rb") as stream:
        output_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    metadata = {
        "batch": BATCH, "seed": SEED, "scale": SCALE, "observed_at": observed_at,
        "reference_sha256": PILOT_SHA256, "csv_sha256": output_hash,
        "rows": sequence, "year_counts": YEARS,
        "month_counts": {k: v * SCALE for k, v in sorted(months.items())},
        "job_field_counts": {k: v * SCALE for k, v in sorted(job_fields.items())},
        "basis": {
            "reference": "Reviewed synthetic pilot; not observations of actual postings.",
            "template": "Each pilot month, job field, title, skill combination and validity duration contributes 100 times.",
            "day": "Seeded uniform draw over all other days in the same calendar month.",
            "timeline": "Publication and validity start coincide. Validity duration is retained from the template.",
            "adjustments": "Exact pilot month totals are scaled by 100, preserving its summer 2024 and mid-2025 scenario profile.",
        },
    }
    output.with_suffix(".parameters.json").write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return metadata


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("pilot", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--observed-at", required=True, help="Generation observation timestamp")
    args = parser.parse_args()
    result = generate(args.pilot, args.output, args.observed_at)
    print(json.dumps({"rows": result["rows"], "sha256": result["csv_sha256"]}))


if __name__ == "__main__":
    main()
