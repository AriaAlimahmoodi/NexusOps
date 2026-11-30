"""Versioned synthetic market sampler and stability metrics (no real inputs)."""

from __future__ import annotations

from collections import Counter
import random

from tools.synthetic_scenario import POSTING_TEMPLATES


GENERATOR = "tools.synthetic_stability.generate_synthetic_market_sample"
GENERATION_VERSION = "2.1.0"
COLLECTION_BATCH = "nexusops-synthetic-stability-v2-1"
SEEDS = (11, 29, 47, 83, 101)
SAMPLE_SIZES = (24, 100, 500, 1000, 5000)
OPTIONAL_SKILL_PROBABILITY = 0.35


def skill_vocabulary():
    return sorted({skill for _, _, _, skills in POSTING_TEMPLATES for skill in skills})


def expected_skill_frequencies():
    vocabulary = skill_vocabulary()
    total_role_weight = len(POSTING_TEMPLATES)
    optional_weights = {skill: float(position + 1) for position, skill in enumerate(vocabulary)}
    expected = {skill: 0.0 for skill in vocabulary}
    for _, _, _, role_skills in POSTING_TEMPLATES:
        role_probability = 1.0 / total_role_weight
        core = set(role_skills)
        remaining = [skill for skill in vocabulary if skill not in core]
        denominator = sum(optional_weights[skill] for skill in remaining)
        for skill in vocabulary:
            if skill in core:
                expected[skill] += role_probability
            else:
                expected[skill] += (
                    role_probability
                    * OPTIONAL_SKILL_PROBABILITY
                    * optional_weights[skill]
                    / denominator
                )
    return expected


def generate_synthetic_market_sample(sample_size: int, seed: int) -> list[dict]:
    """Generate fully labeled postings; seed and size are part of provenance."""
    if isinstance(sample_size, bool) or not isinstance(sample_size, int) or sample_size <= 0:
        raise ValueError("sample_size must be a positive integer")
    if isinstance(seed, bool) or not isinstance(seed, int):
        raise ValueError("seed must be an integer")

    rng = random.Random(seed)
    vocabulary = skill_vocabulary()
    optional_weights = [float(position + 1) for position in range(len(vocabulary))]
    base_quota, remainder = divmod(sample_size, len(POSTING_TEMPLATES))
    extra_roles = list(range(len(POSTING_TEMPLATES)))
    rng.shuffle(extra_roles)
    role_quotas = [base_quota] * len(POSTING_TEMPLATES)
    for template_index in extra_roles[:remainder]:
        role_quotas[template_index] += 1
    rows = []
    sequence = 1
    for template_index, (_, job_field, _, role_skills) in enumerate(POSTING_TEMPLATES):
        for _ in range(role_quotas[template_index]):
            title = POSTING_TEMPLATES[template_index][0]
            skills = list(role_skills)
            if rng.random() < OPTIONAL_SKILL_PROBABILITY:
                remaining = [skill for skill in vocabulary if skill not in skills]
                weights = [optional_weights[vocabulary.index(skill)] for skill in remaining]
                skills.append(rng.choices(remaining, weights=weights, k=1)[0])
            rows.append({
                "posting_id": f"SYN-STAB-{seed}-N{sample_size}-{sequence:05d}",
                "posting_title": f"[SYNTHETIC STABILITY] {title} {sequence:05d}",
                "job_field": job_field,
                "activation_month": f"scenario-{((sequence - 1) % 12) + 1:02d}",
                "skills": skills,
                "raw_skill_labels": list(skills),
                "skill_count": len(skills),
                "country": "IR",
                "data_classification": "synthetic",
                "collection_batch": f"{COLLECTION_BATCH}-seed-{seed}-n-{sample_size}",
                "generation_version": GENERATION_VERSION,
                "generator": GENERATOR,
                "source": (
                    "Synthetic stability fixture uses seeded stratified quotas "
                    "across the six scenario job fields; "
                    f"seed={seed}; sample_size={sample_size}; not a market sample"
                ),
                "time_granularity": "synthetic_scenario_sequence",
            })
            sequence += 1
    rng.shuffle(rows)
    return rows


def _average_ranks(values: dict[str, float]) -> dict[str, float]:
    ordered = sorted(values, key=lambda key: (values[key], key))
    ranks = {}
    start = 0
    while start < len(ordered):
        end = start + 1
        while end < len(ordered) and values[ordered[end]] == values[ordered[start]]:
            end += 1
        average = (start + 1 + end) / 2
        for position in range(start, end):
            ranks[ordered[position]] = average
        start = end
    return ranks


def spearman(left: dict[str, float], right: dict[str, float]) -> float:
    if set(left) != set(right) or len(left) < 2:
        raise ValueError("Spearman inputs must have identical keys and at least two items")
    left_ranks = _average_ranks(left)
    right_ranks = _average_ranks(right)
    keys = sorted(left)
    left_mean = sum(left_ranks[key] for key in keys) / len(keys)
    right_mean = sum(right_ranks[key] for key in keys) / len(keys)
    numerator = sum((left_ranks[k] - left_mean) * (right_ranks[k] - right_mean) for k in keys)
    left_ss = sum((left_ranks[k] - left_mean) ** 2 for k in keys)
    right_ss = sum((right_ranks[k] - right_mean) ** 2 for k in keys)
    denominator = (left_ss * right_ss) ** 0.5
    return numerator / denominator if denominator else 1.0


def top_k_overlap(left: dict[str, float], right: dict[str, float], k: int = 5) -> float:
    def top(values):
        return set(sorted(values, key=lambda key: (-values[key], key))[:k])
    return len(top(left) & top(right)) / k


def evaluate_sample(rows, coverage):
    frequencies = Counter(skill for row in rows for skill in row["skills"])
    max_frequency = max(frequencies.values(), default=1)
    demand = {
        skill: 5.0 * frequencies.get(skill, 0) / max_frequency
        for skill in coverage
    }
    gaps = {skill: demand[skill] - coverage[skill] for skill in coverage}
    return demand, gaps


def sign(value: float, tolerance: float = 1e-9) -> int:
    if value > tolerance:
        return 1
    if value < -tolerance:
        return -1
    return 0


def compare_sample(demand, gaps, coverage, reference_demand, reference_gaps, reference_coverage):
    sign_agreement = sum(sign(gaps[key]) == sign(reference_gaps[key]) for key in gaps) / len(gaps)
    return {
        "demand_spearman": round(spearman(demand, reference_demand), 6),
        "demand_top5_overlap": round(top_k_overlap(demand, reference_demand), 4),
        "coverage_score_max_abs_delta": round(
            max(abs(coverage[k] - reference_coverage[k]) for k in coverage), 8
        ),
        "gap_spearman": round(spearman(gaps, reference_gaps), 6),
        "gap_top5_overlap": round(top_k_overlap(gaps, reference_gaps), 4),
        "gap_sign_agreement": round(sign_agreement, 4),
        "unstable_gap_sign_skills": sorted(
            key for key in gaps if sign(gaps[key]) != sign(reference_gaps[key])
        ),
    }


def run_stability_evaluation(courses, *, seeds=SEEDS, sample_sizes=SAMPLE_SIZES):
    """Compare each deterministic sample to the mechanism's expected values."""
    vocabulary = skill_vocabulary()
    graduate_program_courses = [
        course for course in courses
        if course.get("program_id") == "SYN-PROG-COMPUTER-ENGINEERING-POSTGRADUATE"
    ]
    if not graduate_program_courses:
        raise ValueError("Synthetic graduate program courses are required")
    coverage_counts = Counter(
        skill for course in graduate_program_courses for skill in set(course.get("skills", []))
    )
    coverage = {
        skill: round(5.0 * coverage_counts.get(skill, 0) / len(graduate_program_courses), 8)
        for skill in vocabulary
    }
    expected_frequencies = expected_skill_frequencies()
    maximum_expected = max(expected_frequencies.values())
    reference_demand = {
        skill: 5.0 * expected_frequencies[skill] / maximum_expected
        for skill in vocabulary
    }
    reference_gaps = {
        skill: reference_demand[skill] - coverage[skill]
        for skill in vocabulary
    }
    reference_coverage = dict(coverage)
    runs = []
    for size in sample_sizes:
        for seed in seeds:
            rows = generate_synthetic_market_sample(size, seed)
            demand, gaps = evaluate_sample(rows, coverage)
            metrics = compare_sample(
                demand, gaps, coverage,
                reference_demand, reference_gaps, reference_coverage,
            )
            accepted = (
                metrics["demand_spearman"] >= 0.8
                and metrics["demand_top5_overlap"] >= 0.8
                and metrics["coverage_score_max_abs_delta"] <= 1e-8
                and metrics["gap_spearman"] >= 0.8
                and metrics["gap_top5_overlap"] >= 0.8
                and metrics["gap_sign_agreement"] >= 0.9
            )
            runs.append({
                "seed": seed,
                "sample_size": size,
                "generated_postings": len(rows),
                "data_classification": "synthetic",
                "collection_batch": f"{COLLECTION_BATCH}-seed-{seed}-n-{size}",
                "generation_version": GENERATION_VERSION,
                "metrics": metrics,
                "accepted": accepted,
            })

    by_size = []
    for size in sample_sizes:
        sample_runs = [run for run in runs if run["sample_size"] == size]
        passed = [run for run in sample_runs if run["accepted"]]
        by_size.append({
            "sample_size": size,
            "seeds_tested": len(sample_runs),
            "passing_seeds": len(passed),
            "all_seeds_pass": len(passed) == len(sample_runs),
            "minimum_demand_spearman": min(r["metrics"]["demand_spearman"] for r in sample_runs),
            "minimum_demand_top5_overlap": min(r["metrics"]["demand_top5_overlap"] for r in sample_runs),
            "maximum_coverage_score_abs_delta": max(
                r["metrics"]["coverage_score_max_abs_delta"] for r in sample_runs
            ),
            "minimum_gap_spearman": min(r["metrics"]["gap_spearman"] for r in sample_runs),
            "minimum_gap_top5_overlap": min(r["metrics"]["gap_top5_overlap"] for r in sample_runs),
            "minimum_gap_sign_agreement": min(r["metrics"]["gap_sign_agreement"] for r in sample_runs),
        })
    stable_sizes = [row["sample_size"] for row in by_size if row["all_seeds_pass"]]
    return {
        "evaluation_name": "synthetic scenario stability; not market measurement",
        "generator": GENERATOR,
        "generation_version": GENERATION_VERSION,
        "classification": "synthetic",
        "role_template_version": "synthetic_scenario.POSTING_TEMPLATES/v1",
        "seeds": list(seeds),
        "sample_sizes": list(sample_sizes),
        "total_generated_postings_across_runs": sum(row["generated_postings"] for row in runs),
        "reference": {
            "basis": "analytical expectation of the documented synthetic role/skill generator",
            "coverage_courses": len(graduate_program_courses),
            "curriculum_coverage_score_0_to_5_by_skill": coverage,
            "expected_skill_frequency_per_posting": expected_frequencies,
            "normalized_demand": reference_demand,
            "expected_gap": reference_gaps,
        },
        "acceptance_criteria": {
            "demand_spearman_min": 0.8,
            "demand_top5_overlap_min": 0.8,
            "curriculum_coverage_score_max_abs_delta": 1e-8,
            "gap_spearman_min": 0.8,
            "gap_top5_overlap_min": 0.8,
            "gap_sign_agreement_min": 0.9,
            "criteria_rationale": (
                "Pre-registered: rank correlation and top-five overlap constrain ranking drift; "
                "curriculum coverage is a 0-to-5 normalized score (5 * courses listing the "
                "skill / all graduate-program courses), held on the same fixed synthetic "
                "curriculum and invariant; "
                "gap sign must agree for at least 90% of the nine skill dimensions."
            ),
        },
        "summary_by_sample_size": by_size,
        "minimum_sample_size_passing_all_seeds": min(stable_sizes) if stable_sizes else None,
        "runs": runs,
        "interpretation_limit": (
            "Results describe only stability under this synthetic generator; no inference about Iran."
        ),
    }
