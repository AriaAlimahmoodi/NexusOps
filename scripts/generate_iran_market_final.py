"""Generate the final synthetic Iran labor-market CSV from the reviewed pilot."""
from argparse import ArgumentParser
from calendar import monthrange
from collections import Counter, defaultdict
import csv
from datetime import date, timedelta
import hashlib
import io
import json
from pathlib import Path
from random import Random
from itertools import combinations

from tools.dataset_registry import canonical_mapping
from tools.persian_ui.synthetic_postings import IRAN_CE_POSTINGS_ID, _timestamp, validated_postings

PILOT_SHA256 = "c32b722859e53d88e712135444ada333b339de0e5283f282d1a30900f90f6f13"
SCENARIO = Path(__file__).resolve().parents[1] / "configs/mappings/iran-market-scenario-v2.json"
SCALE = 100
YEARS = dict(zip(map(str, range(2020, 2026)), (12000, 14500, 17000, 20000, 18500, 18000)))


def allocate_months(settings):
    """Allocate each annual quota by integer largest remainder."""
    months = {}
    for year, quota in YEARS.items():
        keys = [f"{year}-{month:02}" for month in range(1, 13)]
        weights = [settings["month_weight_overrides"].get(key, settings["baseline_month_weight"])
                   for key in keys]
        total = sum(weights)
        allocations, remainders = zip(*(divmod(quota * weight, total) for weight in weights))
        counts = dict(zip(keys, allocations))
        for index in sorted(range(12), key=lambda i: (-remainders[i], keys[i]))[:quota - sum(allocations)]:
            counts[keys[index]] += 1
        months.update(counts)
    return months


def role_key(row):
    return row["job_field"], row["posting_title"]


def skill_choices(templates):
    """Keep the role core and only combine optional skills with observed pair support."""
    roles = defaultdict(list)
    for row in templates:
        roles[role_key(row)].append(row)
    choices = {}
    for role, records in roles.items():
        sets = [set(row["skills"]) for row in records]
        core = set.intersection(*sets)
        pairs = {pair for skills in sets for pair in combinations(sorted(skills), 2)}
        for year in YEARS:
            cohort = [set(row["skills"]) for row in records if row["published_at"].startswith(year)]
            if not cohort:
                cohort = sets
            frequency = Counter(skill for skills in cohort for skill in skills)
            sizes = Counter(map(len, cohort))
            optional = sorted(frequency.keys() - core)
            outcomes, weights = [], []
            for size, occurrences in sorted(sizes.items()):
                candidates, candidate_weights = [], []
                for subset in combinations(optional, size - len(core)):
                    candidate = tuple(sorted(core.union(subset)))
                    if any(pair not in pairs for pair in combinations(candidate, 2)):
                        continue
                    weight = 1
                    for skill in optional:
                        weight *= frequency[skill] + 1 if skill in subset else len(cohort) - frequency[skill] + 1
                    candidates.append(candidate)
                    candidate_weights.append(weight)
                total = sum(candidate_weights)
                outcomes.extend(candidates)
                weights.extend(occurrences * weight / total for weight in candidate_weights)
            if not outcomes:
                raise ValueError(f"No supported skill set for role {role!r} in {year}.")
            choices[role, year] = outcomes, weights
    return choices


def generate(pilot, output, observed_at):
    raw = pilot.read_bytes()
    if hashlib.sha256(raw).hexdigest() != PILOT_SHA256:
        raise ValueError("Reference CSV does not match the reviewed pilot digest.")
    _timestamp(observed_at)
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig"), newline=""), strict=True)
    fields = reader.fieldnames
    if fields is None:
        raise ValueError("Reference CSV has no header.")
    templates = list(validated_postings(reader, set(canonical_mapping(IRAN_CE_POSTINGS_ID)["properties"])))
    years = Counter(r["published_at"][:4] for r in templates)
    months = Counter(r["activation_month"] for r in templates)
    job_fields = Counter(r["job_field"] for r in templates)
    if (len(templates) != 1000 or len(fields) != 18 or len(months) != 72 or len(job_fields) != 12
            or {k: v * SCALE for k, v in years.items()} != YEARS):
        raise ValueError("Reference pilot distribution differs from the generation contract.")

    settings = json.loads(SCENARIO.read_text(encoding="utf-8-sig"))
    months = allocate_months(settings)
    rng = Random(settings["seed"])
    choices = skill_choices(templates)
    slots = templates * SCALE
    rng.shuffle(slots)
    sequence = 0
    with output.open("x", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for activation, count in months.items():
            year, month = map(int, activation.split("-"))
            for _ in range(count):
                template = slots[sequence]
                sequence += 1
                published = date(year, month, rng.randint(1, monthrange(year, month)[1]))
                duration = date.fromisoformat(template["valid_until"]) - date.fromisoformat(template["valid_from"])
                outcomes, weights = choices[role_key(template), str(year)]
                skills = list(rng.choices(outcomes, weights=weights, k=1)[0])
                encoded = json.dumps(skills, ensure_ascii=False, separators=(",", ":"))
                row = dict(template, posting_id=f"syn-ir-ce-final-v2-{sequence:06}",
                           collection_batch=settings["batch"], generator="nexusops_iran_ce_final",
                           generation_version=settings["version"], observed_at=observed_at,
                           source="NexusOps synthetic scenario using role-conditioned pilot evidence",
                           activation_month=activation, published_at=published.isoformat(),
                           valid_from=published.isoformat(), skills=encoded, raw_skill_labels=encoded,
                           skill_count=len(skills),
                           valid_until=(published + timedelta(days=duration.days)).isoformat())
                writer.writerow(row)

    with output.open("rb") as stream:
        output_hash = hashlib.file_digest(stream, "sha256").hexdigest()
    metadata = {
        **settings, "scale": SCALE, "observed_at": observed_at,
        "reference_sha256": PILOT_SHA256, "csv_sha256": output_hash,
        "rows": sequence, "year_counts": YEARS, "month_counts": months,
        "job_field_counts": {k: v * SCALE for k, v in sorted(job_fields.items())},
        "allocation": "Largest remainder from within-year weights; shuffled fixed job-field and role quotas.",
        "skill_sampling": (
            "Keep intersection core. Draw observed skill-set size and weight optional subsets by "
            "smoothed inclusion and exclusion frequencies in that role-year, with all pairs "
            "supported by the same pilot role. Fall back to the full role only if role-year is absent. "
            "Raw labels are the emitted synthetic canonical labels."
        ),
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
