from concurrent.futures import ThreadPoolExecutor

import pytest

from tools.persian_ui.publication_ledger import PublicationInProgress, PublicationLedger


def test_receipt_survives_ledger_restart_and_replay_is_exact(tmp_path):
    path = tmp_path / "state.sqlite3"
    first = PublicationLedger(path)
    assert first.claim("owner", "a" * 64) is None
    receipt = {"status": "published", "alias": "records", "count": 3}
    first.complete("owner", "a" * 64, receipt)
    restarted = PublicationLedger(path)
    assert restarted.claim("owner", "a" * 64) == receipt
    assert restarted.claim("different-owner", "a" * 64) is None


def test_incomplete_publication_is_blocked_after_restart(tmp_path):
    path = tmp_path / "state.sqlite3"
    PublicationLedger(path).claim("owner", "b" * 64)
    with pytest.raises(PublicationInProgress):
        PublicationLedger(path).claim("owner", "b" * 64)


def test_concurrent_claims_only_reserve_once(tmp_path):
    path = tmp_path / "state.sqlite3"
    ledger = PublicationLedger(path)
    def claim(_):
        try:
            return ledger.claim("owner", "c" * 64)
        except PublicationInProgress:
            return "blocked"
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(claim, range(8)))
    assert results.count(None) == 1
    assert results.count("blocked") == 7



def test_candidate_intent_survives_restart_for_reconciliation(tmp_path):
    path = tmp_path / "state.sqlite3"
    first = PublicationLedger(path)
    first.claim("owner", "d" * 64)
    first.record_candidate("owner", "d" * 64, {
        "dataset_id": "labor_market", "alias": "labor_market_real",
        "previous_index": "labor_market_real__old",
        "candidate_index": "labor_market_real__v_candidate",
        "expected_count": 17, "incoming_count": 12,
    })
    pending = PublicationLedger(path).pending("owner", "d" * 64)
    assert pending == {
        "state": "publishing", "dataset_id": "labor_market",
        "alias": "labor_market_real", "previous_index": "labor_market_real__old",
        "candidate_index": "labor_market_real__v_candidate", "expected_count": 17, "incoming_count": 12,
    }
