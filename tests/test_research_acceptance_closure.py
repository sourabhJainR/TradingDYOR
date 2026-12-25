from datetime import datetime, timezone

import pandas as pd
from fastapi.testclient import TestClient

from tradingdyor.api import app, _persist_graph_claim_observations
from tradingdyor.point_in_time import PointInTimeStore


def test_graph_claim_persistence_requires_source_time_and_keeps_future_evidence_ineligible(tmp_path, monkeypatch):
    path = tmp_path / "pit.sqlite"
    monkeypatch.setenv("TRADINGDYOR_PIT_DB", str(path))
    nodes = {
        "filings": {"result": {"claims": [
            {"claim": "filing:10-K", "value": "filed", "source": "SEC",
             "url": "https://sec.gov/filing", "available_at": "2026-12-24T00:00:00+00:00"},
            {"claim": "retrieval-only", "value": "unverified", "source": "aggregator",
             "url": "https://aggregator.example/item"},
            {"claim": "future-filing", "value": "future", "source": "SEC",
             "url": "https://sec.gov/future", "available_at": "2099-01-01T00:00:00+00:00"},
        ]}},
    }
    result = _persist_graph_claim_observations("AAA", nodes)
    assert result["observations_added"] == 2
    assert result["eligible_observations_added"] == 1
    store = PointInTimeStore(path)
    try:
        past = store.latest("AAA", datetime(2026, 12, 25, tzinfo=timezone.utc))
        assert [row.value for row in past] == ["filed"]
    finally:
        store.close()


def test_source_reliability_api_records_only_explicit_adjudications(tmp_path, monkeypatch):
    monkeypatch.setenv("TRADINGDYOR_SOURCE_RELIABILITY_DB", str(tmp_path / "reliability.sqlite"))
    client = TestClient(app)
    response = client.post("/research/source-reliability/adjudications", json={
        "claim_id": "sec-revenue-2026q3", "source_url": "https://sec.gov/Archives/filing",
        "outcome": "supported", "reviewer": "independent-reviewer",
    })
    assert response.status_code == 200
    summary = client.get("/research/source-reliability")
    assert summary.status_code == 200
    source = summary.json()["sources"][0]
    assert source["source_domain"] == "sec.gov"
    assert source["resolved_claims"] == 1
    assert source["status"] == "provisional"
    assert source["uses_for_automatic_scoring"] is False


def test_backtest_defaults_to_market_specific_benchmark_and_reports_costs(monkeypatch):
    import yfinance

    calls = []
    dates = pd.bdate_range("2020-01-01", periods=900)

    class FakeTicker:
        def __init__(self, ticker):
            calls.append(ticker)

        def history(self, **_kwargs):
            return pd.DataFrame({"Close": [100.0 + i * 0.1 for i in range(len(dates))]}, index=dates)

    monkeypatch.setattr(yfinance, "Ticker", FakeTicker)
    client = TestClient(app)
    response = client.get("/research/backtest/ABC.NS")
    assert response.status_code == 200
    assert calls == ["ABC.NS", "^NSEI"]
    payload = response.json()
    assert payload["benchmark"] == "^NSEI"
    assert payload["methodology"]["transaction_cost_bps_round_trip"] == 10.0
    assert payload["methodology"]["predictive_skill_claimed"] is False
    assert len(payload["methodology"]["data_manifest"]["asset_adjusted_close_sha256"]) == 64
    assert len(payload["methodology"]["data_manifest"]["benchmark_adjusted_close_sha256"]) == 64
