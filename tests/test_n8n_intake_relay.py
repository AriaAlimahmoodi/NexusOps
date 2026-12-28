import httpx
import pytest

from tools.persian_ui.n8n_intake_relay import IntakeRelay


def test_relay_allows_only_loopback_or_internal_n8n_http_webhooks():
    assert IntakeRelay("http://n8n:5678/webhook-test/one-time")
    assert IntakeRelay("http://127.0.0.1:5678/webhook-test/one-time")
    with pytest.raises(ValueError, match="trusted intake webhook"):
        IntakeRelay("http://example.com:5678/webhook-test/one-time")


def test_redeem_is_one_use_and_returns_operation_result():
    def webhook(request):
        import json

        value = json.loads(request.content)["grant"]
        result = relay.redeem(value)
        assert result == {"status": "reviewed", "draft_id": "opaque"}
        with pytest.raises(LookupError):
            relay.redeem(value)
        return httpx.Response(200, json=result)

    relay = IntakeRelay(
        "http://n8n:5678/webhook-test/one-time",
        transport=httpx.MockTransport(webhook),
    )
    assert relay.dispatch(lambda: {"status": "reviewed", "draft_id": "opaque"}) == {
        "status": "reviewed",
        "draft_id": "opaque",
    }
