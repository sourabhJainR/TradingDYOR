from datetime import datetime, timedelta, timezone
import pytest
from tradingdyor.investment_view import build_investment_view, summarize_model_performance
from tradingdyor.product import ProductStore

def test_watchlists_and_screeners_persist_and_validate(tmp_path):
    store = ProductStore(tmp_path / "product.sqlite")
    saved = store.save_watchlist("Core", ["aapl", "MSFT", "AAPL"])
    assert saved["tickers"] == ["AAPL", "MSFT"]
    assert store.list_watchlists()[0]["name"] == "Core"
    store.save_screener("Quality", "US", {"min_roe": 0.15, "max_pe": 35})
    assert store.list_screeners()[0]["filters"]["min_roe"] == 0.15
    with pytest.raises(ValueError):
        store.save_screener("Bad", "US", {"sort_by": "prediction"})

def test_alerts_keep_missing_data_unavailable_and_never_trade(tmp_path):
    store = ProductStore(tmp_path / "product.sqlite")
    store.add_alert("Price floor", "NVDA", "price", "lt", 100)
    result = store.evaluate_alerts({"NVDA": {"price": 90}})
    assert result["triggered"][0]["ticker"] == "NVDA"
    assert result["automated_trading"] is False
    missing = store.evaluate_alerts({})
    assert missing["unavailable"][0]["status"] == "missing"

def test_comparison_snapshots_are_dated_and_not_ranked_as_investment(tmp_path):
    store = ProductStore(tmp_path / "product.sqlite")
    store.save_snapshot("MSFT", {"as_of": "2026-12-24T00:00:00+00:00", "recommendation": {"action": "BUY"}})
    result = store.compare_snapshots(["MSFT", "NVDA"])
    assert "MSFT" in result["snapshots"]
    assert result["missing"] == ["NVDA"]
    assert result["investment_view_not_inferred"] is True

def test_investment_view_uses_only_valuation_and_evidence_inputs():
    now = datetime.now(timezone.utc).isoformat()
    result = build_investment_view(
        ticker="MSFT", current_price=100, currency="USD", evidence_coverage=0.8,
        price_as_of=now, horizon_months=12,
        valuation={"cases":{
            "bear":{"fair_value":80,"assumptions":["Revenue growth slows"]},
            "base":{"fair_value":125,"assumptions":["Margins remain stable"]},
            "bull":{"fair_value":150,"assumptions":["Cloud growth accelerates"]}},
            "sources":["https://example.com/valuation-methodology","https://sec.gov/filing"]},
        risks=["Valuation multiple may contract"], catalysts=["Next earnings release"],
        invalidation=["Revenue growth falls below plan"])
    assert result["investment_assessment"]["action"] == "BUY"
    assert result["model_performance"]["included"] is False

def test_stale_or_unsourced_valuation_forces_hold():
    result = build_investment_view(
        ticker="NVDA", current_price=100, currency="USD", evidence_coverage=1.0,
        price_as_of=(datetime.now(timezone.utc)-timedelta(days=30)).isoformat(),
        valuation=None, horizon_months=12)
    assert result["investment_assessment"]["action"] == "HOLD"
    assert result["investment_assessment"]["status"] == "insufficient_evidence"

def test_model_performance_never_returns_investment_action():
    result = summarize_model_performance([])
    assert result["status"] == "insufficient_sample"
    assert result["investment_recommendation"] is None



def test_investment_view_requires_independent_domains_and_thesis_context():
    now = datetime.now(timezone.utc).isoformat()
    result = build_investment_view(
        ticker="MSFT", current_price=100, currency="USD", evidence_coverage=0.9,
        price_as_of=now, horizon_months=12,
        valuation={"cases":{
            "bear":{"fair_value":80,"assumptions":["Downside"]},
            "base":{"fair_value":130,"assumptions":["Base"]},
            "bull":{"fair_value":160,"assumptions":["Upside"]}},
            "sources":["https://example.com/valuation","https://www.example.com/filing"]},
        risks=["Risk"], catalysts=["Catalyst"], invalidation=["Invalidation"])
    assert result["investment_assessment"]["action"] == "HOLD"
    assert result["investment_assessment"]["status"] == "insufficient_evidence"



def test_unresolved_valuation_contradictions_force_hold():
    now = datetime.now(timezone.utc).isoformat()
    result = build_investment_view(
        ticker="MSFT", current_price=100, currency="USD", evidence_coverage=0.9,
        price_as_of=now, horizon_months=12,
        valuation={"cases":{
            "bear":{"fair_value":80,"assumptions":["Downside"]},
            "base":{"fair_value":130,"assumptions":["Base"]},
            "bull":{"fair_value":160,"assumptions":["Upside"]}},
            "sources":["https://example.com/valuation","https://sec.gov/filing"]},
        risks=["Risk"], catalysts=["Catalyst"], invalidation=["Invalidation"],
        contradictions=["Management guidance conflicts with filed revenue trend"])
    assert result["investment_assessment"]["action"] == "HOLD"
    assert result["investment_assessment"]["status"] == "insufficient_evidence"


def test_saved_screener_accepts_extended_financial_filters(tmp_path):
    store = ProductStore(tmp_path / "extended.sqlite")
    saved = store.save_screener("Advanced", "US", {
        "industry": "Semiconductors", "max_ps": 10, "max_ev_to_ebitda": 25,
        "min_profit_margin": 0.2, "min_operating_margin": 0.15,
        "min_free_cash_flow": 100,
    })
    assert saved["filters"]["industry"] == "Semiconductors"
    assert store.get_screener("Advanced")["filters"]["max_ps"] == 10
