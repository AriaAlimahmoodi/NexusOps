from tools.data_normalization import normalize_real_record


def valid_labor_market_record(**overrides):
    record = {
        "market_record_id": "LM-0001",
        "skill": "  Python  ",
        "demand_score": "4.25",
        "frequency": "120",
        "source": " https://example.org/records/1 ",
        "observed_at": "2026-11-14T09:00:00Z",
        "collection_batch": "jobvision-2026-11-14",
        "time_granularity": "monthly",
    }
    record.update(overrides)
    return record


def test_normalizer_coerces_canonical_numeric_types_and_trims_strings():
    normalized, issues = normalize_real_record(
        "labor_market", valid_labor_market_record()
    )

    assert issues == []
    assert normalized["skill"] == "Python"
    assert normalized["demand_score"] == 4.25
    assert normalized["frequency"] == 120
    assert isinstance(normalized["frequency"], int)
    assert normalized["source"] == "https://example.org/records/1"
    assert normalized["data_classification"] == "real"


def test_normalizer_discards_fields_outside_the_registered_contract():
    source = valid_labor_market_record(
        JobVision_PrivateColumn="must-not-leak",
        salary_range="unsupported-capability",
        remote_policy="unsupported-capability",
    )

    normalized, issues = normalize_real_record("labor_market", source)

    assert issues == []
    assert "JobVision_PrivateColumn" not in normalized
    assert "salary_range" not in normalized
    assert "remote_policy" not in normalized
    assert set(normalized).issubset({
        "market_record_id", "job_title", "job_field", "skill",
        "demand_score", "frequency", "experience_level", "source_type",
        "source", "observed_at", "collection_batch", "time_granularity",
        "published_at", "valid_from", "valid_until", "data_classification",
    })


def test_normalizer_preserves_supported_provenance_separately_from_dataset_fields():
    normalized, issues = normalize_real_record(
        "labor_market",
        valid_labor_market_record(
            published_at=" 2026-11-13T09:00:00Z ",
            valid_from="2026-11-01T00:00:00Z",
            valid_until="2026-11-30T23:59:59Z",
        ),
    )

    assert issues == []
    assert normalized["published_at"] == "2026-11-13T09:00:00Z"
    assert normalized["valid_from"] == "2026-11-01T00:00:00Z"
    assert normalized["valid_until"] == "2026-11-30T23:59:59Z"


def test_absent_optional_provenance_fields_are_not_synthesized_as_null():
    normalized, issues = normalize_real_record(
        "labor_market", valid_labor_market_record()
    )

    assert issues == []
    assert "published_at" not in normalized
    assert "valid_from" not in normalized
    assert "valid_until" not in normalized


def test_absent_required_dataset_fields_remain_invalid():
    source = valid_labor_market_record()
    source.pop("frequency")

    normalized, issues = normalize_real_record("labor_market", source)

    assert "frequency" not in normalized
    assert any(
        issue["code"] == "MISSING_DATA_FIELD"
        and issue["field"] == "frequency"
        for issue in issues
    )


def test_normalizer_enforces_registered_numeric_ranges():
    _, issues = normalize_real_record(
        "labor_market", valid_labor_market_record(demand_score="5.5")
    )

    assert any(
        issue["code"] == "NUMERIC_VALUE_OUT_OF_RANGE"
        and issue["field"] == "demand_score"
        for issue in issues
    )


def test_normalizer_rejects_boolean_as_numeric_metric():
    _, issues = normalize_real_record(
        "labor_market", valid_labor_market_record(frequency=True)
    )

    assert any(
        issue["code"] == "INVALID_FIELD_TYPE"
        and issue["field"] == "frequency"
        for issue in issues
    )


def test_normalizer_rejects_missing_required_provenance():
    _, issues = normalize_real_record(
        "labor_market", valid_labor_market_record(source="")
    )

    assert any(
        issue["code"] == "MISSING_PROVENANCE_FIELD"
        and issue["field"] == "source"
        for issue in issues
    )


def test_normalizer_does_not_mutate_source_record():
    source = valid_labor_market_record(
        JobVision_PrivateColumn="must-not-leak"
    )
    original = dict(source)

    normalize_real_record("labor_market", source)

    assert source == original



def test_integer_normalization_preserves_exact_longs_and_rejects_overflow():
    from tools.data_normalization import _normalize_value
    assert _normalize_value("9007199254740993", "id", "long") == (9007199254740993, None)
    assert _normalize_value("9223372036854775807", "id", "long") == (9223372036854775807, None)
    assert _normalize_value("18446744073709551615", "id", "unsigned_long") == (18446744073709551615, None)
    for value, kind in [("2147483648", "integer"), ("9223372036854775808", "long"),
                        ("1.25", "integer"), ("1e999999", "long"), (True, "integer"),
                        (-1, "unsigned_long")]:
        result, error = _normalize_value(value, "id", kind)
        assert result is None and error


def test_di5_registered_object_rejects_unregistered_children_and_invalid_types():
    from tools.data_normalization import _normalize_field
    from tools.datasets.synthetic_education_v2 import SOURCE_REFERENCE

    valid = {"pdf_page": "12", "file": " syllabus.pdf "}
    normalized, error = _normalize_field(valid, "source_reference", SOURCE_REFERENCE)
    assert error is None
    assert normalized == {"pdf_page": 12, "file": "syllabus.pdf"}
    assert valid["pdf_page"] == "12"
    for invalid in [{"unknown": "x"}, {"pdf_page": "not a number"}, {"pdf_page": True},
                    {"file": {"unknown": "x"}}, ["not an object"]]:
        normalized, error = _normalize_field(invalid, "source_reference", SOURCE_REFERENCE)
        assert normalized is None and error


def test_di5_keyword_byte_range_and_unicode_validity():
    from tools.data_normalization import _normalize_value
    boundary = "آ" * 16383
    assert _normalize_value(boundary, "skill", "keyword") == (boundary, None)
    for value in [boundary + "a", [boundary + "a"], "\ud800"]:
        normalized, error = _normalize_value(value, "skill", "keyword")
        assert normalized is None and error
    assert _normalize_value(boundary + "a", "description", "text") == (boundary + "a", None)
    _, issues = normalize_real_record("labor_market", valid_labor_market_record(source=boundary + "a"))
    assert any(issue["code"] == "INVALID_PROVENANCE_TYPE" for issue in issues)


def test_di5_float_storage_range_and_non_numeric_types():
    from tools.data_normalization import _normalize_value
    for value, kind in [("1e39", "float"), ("1e5", "half_float"), ("1e309", "double"),
                        (True, "float"), (b"3.5", "float"), ([], "double")]:
        normalized, error = _normalize_value(value, "metric", kind)
        assert normalized is None and error
    assert _normalize_value("1e39", "double", "double") == (1e39, None)
    assert _normalize_value("65504", "metric", "half_float") == (65504.0, None)


def test_di5_real_normalizer_uses_registered_object_shape():
    _, issues = normalize_real_record(
        "university_courses", {"source_reference": {"unregistered": "data"}}
    )
    assert any(issue["code"] == "INVALID_FIELD_TYPE" and issue["field"] == "source_reference"
               for issue in issues)


def test_required_array_empty_only_when_registered():
    from tools.data_normalization import normalize_real_record

    posting = {
        "posting_id": "p1", "job_field": "software", "activation_month": "2024-01",
        "skills": [], "skill_count": 0, "source": "fixture", "collection_batch": "batch",
        "observed_at": "2026-01-01T00:00:00Z", "time_granularity": "month",
    }
    normalized, issues = normalize_real_record("job_postings", posting)
    assert not issues
    assert normalized["skills"] == []
    for value in (None, ""):
        _, issues = normalize_real_record("job_postings", {**posting, "skills": value})
        assert any(issue["field"] == "skills" for issue in issues)
    del posting["skills"]
    _, issues = normalize_real_record("job_postings", posting)
    assert any(issue["field"] == "skills" for issue in issues)
