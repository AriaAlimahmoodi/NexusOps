import pytest

from tools.retained_sources import SHARIF_SOFTWARE, validate_record, validate_synthetic_batch


def test_retained_sources():
    with pytest.raises(ValueError):
        validate_record({"program_id": SHARIF_SOFTWARE})
    for key in ("University-of-Tehran-CmPE-BS-user-image-undated-excerpt",
                "iran_national_computer_engineering_bsc", None):
        validate_record({"program_id": key})


def test_link_ownership_uses_graduate_id():
    batch = {"university_graduates": [{"graduate_id": "g1", "program_id": "SYN-IR-FUM-BSC-CE"},
                                     {"graduate_id": "g2"}],
             "course_graduate_records": [{"course_id": "shared", "graduate_id": "g1"}]}
    with pytest.raises(ValueError):
        validate_synthetic_batch(batch)
    batch["university_graduates"].pop(0)
    with pytest.raises(ValueError):
        validate_synthetic_batch(batch)
    batch["course_graduate_records"][0]["graduate_id"] = "g2"
    validate_synthetic_batch(batch)
