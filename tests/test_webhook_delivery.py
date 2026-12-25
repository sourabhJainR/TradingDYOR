from datetime import datetime, timezone
import hashlib
import hmac
import json

from tradingdyor.webhook_delivery import WebhookOutbox


class _Response:
    def raise_for_status(self):
        return None


class _Session:
    def __init__(self):
        self.calls = []

    def post(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return _Response()


def test_webhook_delivery_is_signed_idempotent_and_never_places_trades(tmp_path, monkeypatch):
    import tradingdyor.webhook_delivery as module
    monkeypatch.setattr(module, "_validate_endpoint", lambda _url: True)
    store = WebhookOutbox(tmp_path / "outbox.sqlite")
    try:
        alert = {"id": 7, "ticker": "NVDA", "status": "triggered"}
        assert store.enqueue([alert]) == 1
        assert store.enqueue([alert]) == 0
        session = _Session()
        result = store.deliver_due(
            endpoint="https://hooks.example/alerts", secret="secret", session=session,
            now=datetime.now(timezone.utc),
        )
        assert result["delivered"] == 1
        body = session.calls[0][1]["data"]
        expected = hmac.new(b"secret", body, hashlib.sha256).hexdigest()
        assert session.calls[0][1]["headers"]["X-TradingDYOR-Signature"] == f"sha256={expected}"
        assert result["automated_trading"] is False
    finally:
        store.close()


def test_webhook_delivery_requires_secret_and_rejects_private_endpoint(tmp_path, monkeypatch):
    import tradingdyor.webhook_delivery as module
    monkeypatch.setattr(module, "_validate_endpoint", lambda _url: False)
    store = WebhookOutbox(tmp_path / "outbox.sqlite")
    try:
        assert store.deliver_due(endpoint="http://127.0.0.1/hook", secret="secret")["status"] == "rejected"
        assert store.deliver_due(endpoint="", secret="")["status"] == "disabled"
    finally:
        store.close()


def test_webhook_redirect_is_not_treated_as_success(tmp_path, monkeypatch):
    import tradingdyor.webhook_delivery as module
    monkeypatch.setattr(module, "_validate_endpoint", lambda _url: True)

    class Redirect:
        status_code = 302
        def raise_for_status(self):
            return None

    class RedirectSession:
        def post(self, *_args, **_kwargs):
            return Redirect()

    store = WebhookOutbox(tmp_path / "outbox.sqlite")
    try:
        store.enqueue([{"ticker": "AAA", "status": "triggered"}])
        result = store.deliver_due(
            endpoint="https://hooks.example/alerts", secret="secret",
            session=RedirectSession(), now=datetime.now(timezone.utc),
        )
        assert result["delivered"] == 0
        assert result["failed_this_attempt"] == 1
        assert result["pending"] == 1
    finally:
        store.close()
