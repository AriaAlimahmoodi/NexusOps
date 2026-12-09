from io import BytesIO

import pytest

from scripts import elasticsearch_logical_recovery as recovery


@pytest.mark.parametrize("program, expected", [
    ("SYN-IR-SUT-BSC-CE", recovery.RecoveryError),
    ("SYN-PROG-COMPUTER-ENGINEERING-POSTGRADUATE", None),
])
def test_partial_recovery_resolves_trusted_graduate(monkeypatch, program, expected):
    monkeypatch.setattr(recovery, "_source_records_for_index", lambda *_: [{"graduate_id": "g"}])
    monkeypatch.setattr(recovery, "_record_from_artifact", lambda value: ("r", None, value))

    class ReadOnly:
        def search(self, **kwargs):
            assert kwargs["query"] == {"terms": {"graduate_id": ["g"]}}
            return {"hits": {"total": {"value": 1}, "hits": [
                {"_source": {"graduate_id": "g", "program_id": program}}
            ]}}

    monkeypatch.setattr(recovery, "_load_artifact", lambda _: (
        {"scope": {"active_indices": [{"index": "course_graduate_records_synthetic"}],
                   "official_aliases": {}}}, BytesIO(),
    ))
    reached = []
    def destination_check(*args):
        reached.append(True)
        raise recovery.RecoveryError("destination boundary")
    monkeypatch.setattr(recovery, "_check_destination_names", destination_check)
    with pytest.raises(recovery.RecoveryError, match="excluded" if expected else "destination boundary"):
        recovery.restore_backup(ReadOnly(), None, "test-recovery")
    assert reached == ([] if expected else [True])
