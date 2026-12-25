import json
from datetime import datetime, timedelta, timezone

from tradingdyor.universe import UniverseProvider


NASDAQ = "Symbol|Security Name|Test Issue|ETF\nAAA|Alpha Inc|N|N\n"
OTHER = "ACT Symbol|Security Name|Exchange|Test Issue|ETF\nBBB|Beta Inc|N|N\n"


class Response:
    def __init__(self, content):
        self.content = content.encode("utf-8")
    def raise_for_status(self):
        return None
    def close(self):
        return None


class Session:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = 0
    def get(self, *_args, **_kwargs):
        self.calls += 1
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def _expire_cache(provider):
    path = provider._cache_path("US")
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["fetched_at"] = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    path.write_text(json.dumps(payload), encoding="utf-8")


def test_universe_cache_expiry_refreshes_and_survives_provider_restart(tmp_path):
    session = Session([Response(NASDAQ), Response(OTHER), Response(NASDAQ), Response(OTHER)])
    provider = UniverseProvider(tmp_path, session=session, ttl_seconds=60)
    first = provider.load("US")
    assert first["cache_status"] == "refreshed"
    assert session.calls == 2

    _expire_cache(provider)
    refreshed = provider.load("US")
    assert refreshed["cache_status"] == "refreshed"
    assert session.calls == 4

    restarted = UniverseProvider(tmp_path, session=Session([RuntimeError("should not fetch")]))
    cached = restarted.load("US")
    assert cached["cache_status"] == "fresh"
    assert cached["symbols"] == refreshed["symbols"]


def test_expired_universe_cache_returns_explicit_stale_fallback_on_provider_failure(tmp_path):
    session = Session([Response(NASDAQ), Response(OTHER), RuntimeError("HTTP 503")])
    provider = UniverseProvider(tmp_path, session=session, ttl_seconds=60)
    provider.load("US")
    _expire_cache(provider)
    stale = provider.load("US")
    assert stale["status"] == "stale"
    assert stale["cache_status"] == "stale_fallback"
    assert stale["symbols"]
    assert stale["error_type"] == "RuntimeError"
