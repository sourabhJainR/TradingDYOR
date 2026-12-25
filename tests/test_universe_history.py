from datetime import datetime, timezone

from tradingdyor.universe_history import UniverseHistoryStore


def test_universe_history_is_immutable_idempotent_and_point_in_time(tmp_path):
    store = UniverseHistoryStore(tmp_path / "history.sqlite")
    try:
        old = {
            "status": "available", "fetched_at": "2026-01-01T00:00:00+00:00",
            "source_urls": ["https://exchange.example/list"],
            "symbols": [{"ticker": "AAA", "name": "Alpha", "exchange": "NYSE"}],
        }
        first = store.record("US", old)
        second = store.record("US", old)
        assert first["snapshot_id"] == second["snapshot_id"]
        assert len(store.history("US")) == 1
        later = dict(old, fetched_at="2026-03-01T00:00:00+00:00",
                     symbols=[{"ticker": "BBB", "name": "Beta", "exchange": "NASDAQ"}])
        store.record("US", later)
        before = store.membership("US", datetime(2026, 2, 1, tzinfo=timezone.utc))
        after = store.membership("US", datetime(2026, 4, 1, tzinfo=timezone.utc))
        assert [row["ticker"] for row in before["tickers"]] == ["AAA"]
        assert [row["ticker"] for row in after["tickers"]] == ["BBB"]
    finally:
        store.close()


def test_universe_history_never_uses_capture_time_as_source_availability(tmp_path):
    store = UniverseHistoryStore(tmp_path / "history.sqlite")
    try:
        store.record("INDIA", {
            "status": "available", "fetched_at": None,
            "source_urls": ["https://exchange.example/list"],
            "symbols": [{"ticker": "ABC.NS"}],
        }, captured_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
        result = store.membership("INDIA", datetime(2026, 2, 1, tzinfo=timezone.utc))
        assert result["status"] == "unavailable"
    finally:
        store.close()


def test_stale_universe_snapshot_is_not_eligible_for_historical_membership(tmp_path):
    store = UniverseHistoryStore(tmp_path / "history.sqlite")
    try:
        store.record("US", {
            "status": "stale", "fetched_at": "2026-01-01T00:00:00+00:00",
            "source_urls": ["https://exchange.example/list"],
            "symbols": [{"ticker": "OLD"}],
        })
        result = store.membership("US", datetime(2026, 2, 1, tzinfo=timezone.utc))
        assert result["status"] == "unavailable"
        assert result["tickers"] == []
    finally:
        store.close()
