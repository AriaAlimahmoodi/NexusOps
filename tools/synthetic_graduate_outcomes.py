"""Generate clearly labeled, deterministic synthetic graduate outcome scenarios.

The scenario rates are assumptions for exercising analytics, not estimates of
Iranian graduate outcomes. No real people, institutions, salaries, or survey
observations are represented. Employment months mean months employed inside
the stated follow-up window.
"""
from __future__ import annotations

import random
from datetime import datetime, timezone
from collections import Counter

GENERATOR = "tools.synthetic_graduate_outcomes.build_synthetic_graduate_outcomes"
GENERATION_VERSION = "1.0.0"
COLLECTION_BATCH = "nexusops-synthetic-graduate-outcomes-v1-20261205"
GRADUATION_YEARS = tuple(range(2015, 2025))
FOLLOW_UP_WINDOWS = (6, 12, 24)
SEED = 20261205

# Status probabilities are intentionally authored scenario assumptions.
# They must not be interpreted as measured employment rates or forecasts.
SCENARIOS = {
    "low_employment_v1": {
        "weights": {
            "employed_related": 0.40,
            "employed_unrelated": 0.15,
            "seeking_work": 0.25,
            "further_study": 0.10,
            "not_followed_up": 0.10,
        }
    },
    "balanced_v1": {
        "weights": {
            "employed_related": 0.55,
            "employed_unrelated": 0.15,
            "seeking_work": 0.15,
            "further_study": 0.10,
            "not_followed_up": 0.05,
        }
    },
    "high_employment_v1": {
        "weights": {
            "employed_related": 0.70,
            "employed_unrelated": 0.10,
            "seeking_work": 0.10,
            "further_study": 0.07,
            "not_followed_up": 0.03,
        }
    },
}
SCENARIO_ORDER = tuple(SCENARIOS)

MASTER_TRACKS = (
    "software",
    "artificial_intelligence",
    "computer_architecture",
    "algorithms_computation",
    "computer_networks",
    "secure_computing",
    "data_science",
    "internet_of_things",
)
TRACK_SKILLS = {
    "bachelor_general": (
        "algorithms", "operating-systems", "networking", "software-engineering",
        "python", "cpp", "databases", "data-analysis",
    ),
    "software": (
        "software-engineering", "algorithms", "databases", "python", "java",
        "cloud-computing", "software-testing",
    ),
    "artificial_intelligence": (
        "artificial-intelligence", "machine-learning", "deep-learning",
        "computer-vision", "natural-language-processing", "python",
    ),
    "computer_architecture": (
        "computer-architecture", "embedded-systems", "fpga", "vhdl",
        "verilog", "cpp",
    ),
    "algorithms_computation": (
        "algorithms", "data-analysis", "data-mining", "python",
        "distributed-systems",
    ),
    "computer_networks": (
        "networking", "cloud-computing", "distributed-systems",
        "cybersecurity", "operating-systems",
    ),
    "secure_computing": (
        "cybersecurity", "networking", "operating-systems", "databases",
    ),
    "data_science": (
        "data-analysis", "statistics", "machine-learning", "databases",
        "python", "data-mining",
    ),
    "internet_of_things": (
        "internet-of-things", "embedded-systems", "networking", "cpp",
        "cybersecurity", "fpga",
    ),
    "phd_research_area_based_unspecified": (
        "research-methods", "algorithms", "artificial-intelligence",
        "distributed-systems", "data-analysis", "cybersecurity",
        "computer-architecture", "networking",
    ),
}
TRACK_FIELDS = {
    "bachelor_general": ("software_development", "data_analysis", "network_cloud"),
    "software": ("software_development", "software_testing", "systems_engineering"),
    "artificial_intelligence": ("ai_data", "data_science", "software_development"),
    "computer_architecture": ("embedded_hardware", "systems_engineering"),
    "algorithms_computation": ("software_development", "data_science", "systems_engineering"),
    "computer_networks": ("network_cloud", "cybersecurity", "systems_engineering"),
    "secure_computing": ("cybersecurity", "network_cloud"),
    "data_science": ("data_science", "ai_data", "software_development"),
    "internet_of_things": ("embedded_hardware", "network_cloud", "cybersecurity"),
    "phd_research_area_based_unspecified": (
        "research_development", "ai_data", "data_science", "systems_engineering",
    ),
}
JOB_TITLES = {
    "software_development": ("Software Developer", "Software Engineer"),
    "data_analysis": ("Data Analyst", "Business Intelligence Analyst"),
    "software_testing": ("Software Test Engineer", "QA Analyst"),
    "systems_engineering": ("Systems Engineer", "Platform Engineer"),
    "ai_data": ("AI Engineer", "Machine Learning Engineer"),
    "data_science": ("Data Analyst", "Data Scientist"),
    "network_cloud": ("Network Engineer", "Cloud Engineer"),
    "cybersecurity": ("Security Analyst", "Security Engineer"),
    "embedded_hardware": ("Embedded Systems Engineer", "Hardware Design Engineer"),
    "research_development": ("Research Engineer", "R&D Engineer"),
}


def _scenario_status(rng: random.Random, scenario_id: str) -> str:
    weights = SCENARIOS[scenario_id]["weights"]
    labels = tuple(weights)
    return rng.choices(labels, weights=tuple(weights.values()), k=1)[0]


def build_synthetic_graduate_outcomes() -> dict:
    """Return 10,000 fictional outcome records balanced by cohort and track."""
    rng = random.Random(SEED)
    observed_at = datetime.now(timezone.utc).isoformat()
    records = []
    scenario_counts = Counter()
    status_counts = Counter()
    level_counts = Counter()
    year_counts = Counter()
    track_counts = Counter()

    def add_record(*, year: int, level: str, track: str, ordinal: int) -> None:
        scenario_id = SCENARIO_ORDER[ordinal % len(SCENARIO_ORDER)]
        outcome_status = _scenario_status(rng, scenario_id)
        follow_up = (
            0 if outcome_status == "not_followed_up"
            else rng.choice(FOLLOW_UP_WINDOWS)
        )
        skills = sorted(rng.sample(
            TRACK_SKILLS[track],
            k=min(len(TRACK_SKILLS[track]), rng.randint(2, 4)),
        ))

        job_title = None
        job_field = None
        time_to_first_job = None
        employment_months = None
        career_relevance = None
        if outcome_status in {"employed_related", "employed_unrelated"}:
            fields = list(TRACK_FIELDS[track])
            if outcome_status == "employed_unrelated":
                fields = [field for field in (
                    "business_operations", "sales_services", "administration"
                )]
                job_title = rng.choice((
                    "Operations Associate", "Sales Specialist", "Office Coordinator",
                ))
                job_field = rng.choice(fields)
                career_relevance = 0.0
            else:
                job_field = rng.choice(TRACK_FIELDS[track])
                job_title = rng.choice(JOB_TITLES[job_field])
                career_relevance = round(rng.choice((0.55, 0.65, 0.75, 0.85, 0.95, 1.0)), 2)

            time_to_first_job = rng.randint(1, follow_up)
            employment_months = follow_up - time_to_first_job + 1

        additional_training = (
            None if outcome_status == "not_followed_up"
            else rng.random() < (0.45 if scenario_id == "low_employment_v1" else 0.35)
        )
        if level == "bsc":
            program_id = "SYN-NCE-BSC-OUTCOME-SCENARIO"
        elif level == "msc":
            program_id = f"SYN-NCE-MSC-{track.upper()}-OUTCOME-SCENARIO"
        else:
            program_id = "SYN-NCE-PHD-RESEARCH-AREA-BASED-OUTCOME-SCENARIO"

        graduate_id = f"SYN-OUTCOME-V1-{ordinal:05d}"
        records.append({
            "graduate_id": graduate_id,
            "major": "Computer Engineering (synthetic scenario)",
            "graduation_year": year,
            "study_level": level,
            "institution": f"[SYNTHETIC] Institution {1 + ordinal % 12:02d}",
            "program_id": program_id,
            "year_calendar": "synthetic_scenario",
            "country": "IR",
            "employment_status": outcome_status,
            "follow_up_months": follow_up,
            "employment_months": employment_months,
            "time_to_first_job_months": time_to_first_job,
            "career_relevance": career_relevance,
            "job_title": job_title,
            "job_field": job_field,
            "additional_training": additional_training,
            "additional_skills": skills,
            "scenario_id": scenario_id,
            "scenario_track_id": track,
            "data_classification": "synthetic",
            "collection_batch": COLLECTION_BATCH,
            "observed_at": observed_at,
            "generation_version": GENERATION_VERSION,
            "generator": GENERATOR,
            "source": (
                "SYNTHETIC SCENARIO ONLY; fictional records generated from authored "
                "scenario assumptions; not observed outcomes, a survey, or a forecast."
            ),
            "time_granularity": "graduation_year",
        })
        scenario_counts[scenario_id] += 1
        status_counts[(scenario_id, outcome_status)] += 1
        level_counts[level] += 1
        year_counts[year] += 1
        track_counts[track] += 1

    ordinal = 0
    for year in GRADUATION_YEARS:
        for _ in range(400):
            add_record(
                year=year, level="bsc", track="bachelor_general", ordinal=ordinal
            )
            ordinal += 1

        for track in MASTER_TRACKS:
            for _ in range(60):
                add_record(year=year, level="msc", track=track, ordinal=ordinal)
                ordinal += 1

        for _ in range(120):
            add_record(
                year=year,
                level="phd",
                track="phd_research_area_based_unspecified",
                ordinal=ordinal,
            )
            ordinal += 1

    ids = [record["graduate_id"] for record in records]
    if len(records) != 10_000 or len(set(ids)) != len(records):
        raise RuntimeError("Synthetic outcome generation failed its size/ID contract.")

    return {
        "records": records,
        "metadata": {
            "data_classification": "synthetic",
            "collection_batch": COLLECTION_BATCH,
            "generation_version": GENERATION_VERSION,
            "generator": GENERATOR,
            "seed": SEED,
            "record_count": len(records),
            "scenario_counts": dict(sorted(scenario_counts.items())),
            "status_counts_by_scenario": {
                f"{scenario}|{status}": count
                for (scenario, status), count in sorted(status_counts.items())
            },
            "counts_by_level": dict(sorted(level_counts.items())),
            "counts_by_year": dict(sorted(year_counts.items())),
            "counts_by_scenario_track": dict(sorted(track_counts.items())),
            "assumption_note": (
                "All scenario proportions are authored purely for synthetic "
                "analytics exercise; they are not estimates about real Iran."
            ),
            "phd_catalog_note": (
                "PhD rows use a research-area-based placeholder because the "
                "national program does not define a fixed doctoral course catalog."
            ),
        },
    }
