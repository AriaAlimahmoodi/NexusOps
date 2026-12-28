import pytest

from scripts.audit_hardware_roles import audit


def test_empty_csv_reports_missing_columns_without_leaving_partial_output(tmp_path):
    source = tmp_path / "input.csv"
    destination = tmp_path / "output.csv"
    source.write_text("", encoding="utf-8")

    with pytest.raises(ValueError, match="Missing required JobVision columns"):
        audit(source, destination)

    assert not destination.exists()
    assert not destination.with_suffix(".partial").exists()
