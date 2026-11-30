from tools.synthetic_stability import (
    GENERATION_VERSION,
    SAMPLE_SIZES,
    SEEDS,
    generate_synthetic_market_sample,
    run_stability_evaluation,
    spearman,
)


def _courses():
    skills = [
        "algorithms", "software-engineering", "databases", "data-analysis",
        "operating-systems", "distributed-systems", "networking",
        "cybersecurity", "research-methods",
    ]
    return [
        {
            "program_id": "SYN-PROG-COMPUTER-ENGINEERING-POSTGRADUATE",
            "skills": [skills[index % len(skills)], skills[(index + 3) % len(skills)]],
        }
        for index in range(256)
    ]


def test_synthetic_market_sampler_is_reproducible_and_traceable():
    first = generate_synthetic_market_sample(100, 29)
    repeated = generate_synthetic_market_sample(100, 29)
    other_seed = generate_synthetic_market_sample(100, 47)

    assert first == repeated
    assert first != other_seed
    assert len(first) == 100
    assert len({row["posting_id"] for row in first}) == 100
    assert all(row["data_classification"] == "synthetic" for row in first)
    assert all(row["generation_version"] == GENERATION_VERSION for row in first)
    assert all("n-100" in row["collection_batch"] for row in first)
    counts = {
        field: sum(row["job_field"] == field for row in first)
        for field in {row["job_field"] for row in first}
    }
    assert len(counts) == 6
    assert max(counts.values()) - min(counts.values()) <= 1


def test_rank_correlation_handles_ties_and_reverse_order():
    assert spearman({"a": 1, "b": 2, "c": 3}, {"a": 2, "b": 4, "c": 6}) == 1.0
    assert spearman({"a": 1, "b": 2, "c": 3}, {"a": 6, "b": 4, "c": 2}) == -1.0
    assert 0 <= spearman({"a": 1, "b": 1, "c": 3}, {"a": 1, "b": 2, "c": 3}) <= 1


def test_preregistered_evaluation_covers_five_seeds_and_multiple_sizes():
    report = run_stability_evaluation(_courses())

    assert tuple(report["seeds"]) == SEEDS
    assert tuple(report["sample_sizes"]) == SAMPLE_SIZES
    assert len(report["runs"]) == len(SEEDS) * len(SAMPLE_SIZES)
    assert report["total_generated_postings_across_runs"] == 5 * sum(SAMPLE_SIZES)
    assert report["acceptance_criteria"]["demand_spearman_min"] == 0.8
    assert report["acceptance_criteria"]["gap_sign_agreement_min"] == 0.9
    assert all(run["data_classification"] == "synthetic" for run in report["runs"])
    assert all(
        run["metrics"]["coverage_score_max_abs_delta"] == 0
        for run in report["runs"]
    )
    assert report["acceptance_criteria"]["curriculum_coverage_score_max_abs_delta"] == 1e-8
    assert set(report["reference"]["curriculum_coverage_score_0_to_5_by_skill"]) == {
        "algorithms", "software-engineering", "databases", "data-analysis",
        "operating-systems", "distributed-systems", "networking",
        "cybersecurity", "research-methods",
    }
