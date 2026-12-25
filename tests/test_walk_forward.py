
import numpy as np
import pandas as pd
import pytest

from tradingdyor.walk_forward import evaluate_walk_forward, summarize_walk_forward


def test_walk_forward_uses_non_overlapping_next_session_entries_and_costs():
    dates = pd.bdate_range("2018-01-01", periods=1000, tz="UTC")
    asset = pd.Series(np.linspace(100, 220, len(dates)), index=dates)
    benchmark = pd.Series(np.linspace(100, 150, len(dates)), index=dates)
    result = evaluate_walk_forward(asset, benchmark, train_sessions=120, test_sessions=40,
                                   transaction_cost_bps=20)
    assert len(result) > 0
    assert result["out_of_sample"].all()
    assert (pd.to_datetime(result["entry_at"]) > pd.to_datetime(result["decision_at"])).all()
    assert (pd.to_datetime(result["entry_at"]).iloc[1:].to_numpy() >=
            pd.to_datetime(result["exit_at"]).iloc[:-1].to_numpy()).all()
    assert (result["net_return"] <= result["gross_return"]).all()
    assert result["benchmark_return"].notna().all()


def test_walk_forward_rejects_invalid_costs_and_session_windows():
    prices = pd.Series([100.0] * 500, index=pd.bdate_range("2020-01-01", periods=500))
    with pytest.raises(ValueError):
        evaluate_walk_forward(prices, train_sessions=20)
    with pytest.raises(ValueError):
        evaluate_walk_forward(prices, transaction_cost_bps=-1)


def test_walk_forward_never_claims_predictive_skill_from_small_sample():
    dates = pd.bdate_range("2020-01-01", periods=500)
    prices = pd.Series(np.linspace(100, 150, len(dates)), index=dates)
    result = evaluate_walk_forward(prices, train_sessions=120, test_sessions=63)
    summary = summarize_walk_forward(result)
    assert summary["status"] == "insufficient_sample"
    assert summary["predictive_skill_claimed"] is False
