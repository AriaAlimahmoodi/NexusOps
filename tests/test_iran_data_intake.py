import json
from datetime import datetime
from pathlib import Path

from tools.iran_data_intake import (
    _bsc_course_row,
    _make_job_preflight,
    _prepare_jobs,
    classify_job_title,
    parse_source_date,
    split_and_normalize_keywords,
)


ROOT = Path(__file__).resolve().parents[1]
CONFIG = json.loads(
    (ROOT / "configs" / "mappings" / "iran-itjobs-2021.json").read_text(
        encoding="utf-8"
    )
)


def test_title_classification_retains_uncertain_titles_for_review():
    assert classify_job_title("Back-end Developer", CONFIG)["category"] == "relevant"
    assert classify_job_title("Graphic Designer", CONFIG)["category"] == "unrelated"
    assert classify_job_title("Product Manager", CONFIG)["category"] == "needs_review"
    assert classify_job_title("", CONFIG)["rule_id"] == "empty_title"


def test_date_scope_quarantines_the_unverifiable_century_without_correction():
    month, issue = parse_source_date(datetime(2911, 12, 22))

    assert month is None
    assert issue == "outside_manifest_date_scope"
    assert parse_source_date(datetime(2020, 10, 22)) == ("2020-10", None)


def test_out_of_scope_dates_and_uncertain_titles_are_retained_in_review_outputs():
    rows = [
        {
            "__nexusops_source_row_number__": 832,
            "Ad title": "front-end developer",
            "Ad date": datetime(2911, 12, 22),
            "Keywords": "JavaScript|React",
        },
        {
            "__nexusops_source_row_number__": 833,
            "Ad title": "product manager",
            "Ad date": datetime(2020, 10, 22),
            "Keywords": "",
        },
        {
            "__nexusops_source_row_number__": 834,
            "Ad title": "SEO specialist",
            "Ad date": datetime(2020, 10, 22),
            "Keywords": "",
        },
    ]

    candidates, audit = _prepare_jobs(
        rows,
        CONFIG,
        {"files": []},
        "a" * 64,
        "2026-11-30T00:00:00Z",
    )

    assert candidates == []
    assert audit["quarantined_rows"][0]["source_row_number"] == 832
    assert audit["quarantined_rows"][0]["raw_ad_date"] == "2911-12-22 00:00:00"
    assert audit["needs_review_title_rows"][0]["source_row_number"] == 833
    assert audit["unrelated_title_rows"][0]["source_row_number"] == 834
    assert len(audit["row_decisions"]) == len(rows)


def test_pipe_skill_labels_use_shared_canonical_aliases_and_dedupe():
    raw, canonical = split_and_normalize_keywords(
        "Python | python | System Verilog | SQL"
    )

    assert raw == ["Python", "python", "System Verilog", "SQL"]
    assert canonical == ["python", "systemverilog", "sql"]


def test_bsc_layout_row_keeps_ambiguous_cse_402_practical_hours_unknown():
    row_values = [None] * 16
    row_cells = [None] * 16
    values_and_cells = {
        4: (".", (226.0, 170.0, 250.0, 190.0)),
        7: ("۳۲", (261.0, 170.0, 286.0, 190.0)),
        10: ("۲", (296.0, 170.0, 320.0, 190.0)),
        13: ("مهارت‌های نرم شغلی", (330.0, 170.0, 466.0, 190.0)),
        15: ("CSE-402", (472.0, 170.0, 522.0, 190.0)),
    }
    for index, (value, cell) in values_and_cells.items():
        row_values[index] = value
        row_cells[index] = cell

    course = _bsc_course_row(
        19,
        row_values,
        row_cells,
        practical_center=238.0,
        theory_center=273.0,
        course_type="skills_and_employability",
        program_id="iran-national-continuous-bsc-computer-engineering-1403",
    )

    assert course is not None
    assert course["course_code"] == "CSE-402"
    assert course["credits"] == 2
    assert course["hours"]["theory"] == 32
    assert course["hours"]["practical"] is None
    assert course["ambiguity"]["raw_cell_text"] == "."
    assert course["course_name"] is None
    assert course["course_name_candidate_raw"]


def test_existing_source_mapping_preflight_is_read_only_and_accepts_one_job():
    candidate = {
        "__nexusops_source_row_number__": "iranitjobs2021-row-2",
        "Ad title": "Python Developer",
        "source_job_field": "IT",
        "Ad date": "2020-10",
        "source_canonical_skills": ["python", "sql"],
        "Keywords": ["Python", "SQL"],
        "source_skill_count": 2,
        "source_reference": "IranITJobs2021.xlsx | row 2",
        "observed_at": "2026-11-30T00:00:00Z",
        "collection_batch": "a" * 64,
        "time_granularity": "month",
    }
    source_manifest = {
        "files": [{
            "file": "IranITJobs2021.xlsx",
            "source_url": "https://github.com/niktaakbarpour/IranITJobs2021",
        }]
    }

    report = _make_job_preflight(
        [candidate], CONFIG, source_manifest, "a" * 64, "2026-11-30T00:00:00Z"
    )

    assert report["decision"] == "preflight_passed"
    assert report["total_records"] == 1
    assert report["valid_records"] == 1
    assert report["records_published"] == 0
    assert report["elasticsearch_write_performed"] is False
    assert report["alias_changed"] is False
