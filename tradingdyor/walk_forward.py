from __future__ import annotations

import math
import pandas as pd


def _clean_prices(values: pd.Series | None) -> pd.Series:
    if values is None:
        return pd.Series(dtype=float)
    series = values.copy()
    series.index = pd.to_datetime(series.index, utc=True)
    series = pd.to_numeric(series, errors="coerce").dropna().sort_index()
    series = series[~series.index.duplicated(keep="last")]
    return series[series > 0].astype(float)


def _strategy_positions(prices: pd.Series) -> dict[str, pd.Series]:
    returns = prices.pct_change().fillna(0.0)
    momentum = (prices.pct_change(63) > 0).astype(float)
    mean_reversion = ((prices / prices.rolling(20, min_periods=20).mean() - 1) < -0.03).astype(float)
    daily_vol = returns.rolling(20, min_periods=20).std()
    long_vol = returns.rolling(60, min_periods=60).std()
    low_volatility = (daily_vol < long_vol).astype(float)
    return {
        "momentum": momentum.shift(1).fillna(0.0),
        "mean_reversion": mean_reversion.shift(1).fillna(0.0),
        "low_volatility": low_volatility.shift(1).fillna(0.0),
    }


def evaluate_walk_forward(
    prices: pd.Series,
    benchmark_prices: pd.Series | None = None,
    *,
    train_sessions: int = 252,
    test_sessions: int = 21,
    transaction_cost_bps: float = 10.0,
) -> pd.DataFrame:
    """Non-overlapping out-of-sample periods; all strategy selection uses prior data only."""
    if type(train_sessions) is not int or not 60 <= train_sessions <= 2520:
        raise ValueError("train_sessions must be between 60 and 2520")
    if type(test_sessions) is not int or not 5 <= test_sessions <= 504:
        raise ValueError("test_sessions must be between 5 and 504")
    if isinstance(transaction_cost_bps, bool) or not isinstance(transaction_cost_bps, (int, float)) or not math.isfinite(float(transaction_cost_bps)) or not 0 <= transaction_cost_bps <= 500:
        raise ValueError("transaction_cost_bps must be between 0 and 500")
    asset = _clean_prices(prices)
    benchmark = _clean_prices(benchmark_prices)
    columns = [
        "decision_at", "entry_at", "exit_at", "strategy", "position",
        "gross_return", "net_return", "benchmark_return", "excess_return",
        "transaction_cost", "max_adverse_return", "out_of_sample",
    ]
    if len(asset) < train_sessions + test_sessions + 2:
        return pd.DataFrame(columns=columns)
    positions = _strategy_positions(asset)
    rows = []
    entry_index = train_sessions + 1
    while entry_index + test_sessions < len(asset):
        train_start = max(0, entry_index - train_sessions)
        train_end = entry_index
        train_prices = asset.iloc[train_start:train_end]
        train_returns = train_prices.pct_change().fillna(0.0)
        train_positions = {name: values.reindex(train_prices.index).fillna(0.0) for name, values in positions.items()}
        ranked = []
        for name, held in train_positions.items():
            turnover = held.diff().abs().fillna(held.iloc[0])
            net = held * train_returns - turnover * (float(transaction_cost_bps) / 10000.0)
            ranked.append((float((1.0 + net).prod()), name))
        selected = max(ranked, key=lambda item: (item[0], item[1]))[1]
        decision_index = entry_index - 1
        position = int(positions[selected].iloc[decision_index] > 0)
        exit_index = min(entry_index + test_sessions, len(asset) - 1)
        entry_price = float(asset.iloc[entry_index])
        exit_price = float(asset.iloc[exit_index])
        gross = exit_price / entry_price - 1.0 if position else 0.0
        cost = 2.0 * float(transaction_cost_bps) / 10000.0 if position else 0.0
        net = (1.0 + gross) * (1.0 - cost) - 1.0 if position else 0.0
        benchmark_return = None
        excess = None
        if not benchmark.empty:
            aligned = benchmark.reindex([asset.index[entry_index], asset.index[exit_index]], method="ffill")
            if aligned.notna().all() and float(aligned.iloc[0]) > 0:
                benchmark_return = float(aligned.iloc[1] / aligned.iloc[0] - 1.0)
                excess = net - benchmark_return
        path = asset.iloc[entry_index:exit_index + 1]
        adverse = float(path.min() / entry_price - 1.0) if position else 0.0
        rows.append({
            "decision_at": asset.index[decision_index].isoformat(),
            "entry_at": asset.index[entry_index].isoformat(),
            "exit_at": asset.index[exit_index].isoformat(),
            "strategy": selected,
            "position": position,
            "gross_return": gross,
            "net_return": net,
            "benchmark_return": benchmark_return,
            "excess_return": excess,
            "transaction_cost": cost,
            "max_adverse_return": adverse,
            "out_of_sample": True,
        })
        entry_index += test_sessions
    return pd.DataFrame(rows, columns=columns)


def summarize_walk_forward(results: pd.DataFrame) -> dict:
    if results.empty:
        return {
            "status": "insufficient_sample", "observations": 0,
            "cagr": None, "benchmark_cagr": None, "excess_return": None,
            "hit_rate": None, "max_drawdown": None, "avg_max_adverse_return": None,
            "predictive_skill_claimed": False,
        }
    net = pd.to_numeric(results["net_return"], errors="coerce").dropna()
    benchmark = pd.to_numeric(results["benchmark_return"], errors="coerce").dropna()
    growth = float((1.0 + net).prod())
    start = pd.to_datetime(results["entry_at"].iloc[0], utc=True)
    end = pd.to_datetime(results["exit_at"].iloc[-1], utc=True)
    years = max((end - start).total_seconds() / (365.25 * 86400), 1.0 / 365.25)
    wealth = (1.0 + net).cumprod()
    drawdown = wealth / wealth.cummax() - 1.0
    benchmark_cagr = None
    if len(benchmark) == len(results):
        benchmark_growth = float((1.0 + benchmark).prod())
        benchmark_cagr = benchmark_growth ** (1.0 / years) - 1.0
    observations = int(len(net))
    return {
        "status": "measured" if observations >= 30 else "insufficient_sample",
        "observations": observations,
        "cagr": growth ** (1.0 / years) - 1.0,
        "benchmark_cagr": benchmark_cagr,
        "avg_excess_return": float(results["excess_return"].dropna().mean()) if results["excess_return"].notna().any() else None,
        "hit_rate": float((net > 0).mean()),
        "max_drawdown": float(drawdown.min()) if len(drawdown) else None,
        "avg_max_adverse_return": float(results["max_adverse_return"].mean()),
        "predictive_skill_claimed": False,
        "note": "Descriptive out-of-sample results only; not an independent proof of predictive skill.",
    }



def walk_forward_momentum(prices: pd.Series, train_months: int = 12,
                          test_months: int = 3) -> pd.DataFrame:
    """Backward-compatible monthly-window wrapper around the cost-aware evaluator."""
    if type(train_months) is not int or train_months < 3:
        raise ValueError("train_months must be an integer of at least 3")
    if type(test_months) is not int or test_months < 1:
        raise ValueError("test_months must be a positive integer")
    results = evaluate_walk_forward(
        prices, train_sessions=min(2520, train_months * 21),
        test_sessions=min(504, max(5, test_months * 21)),
    )
    if results.empty:
        return pd.DataFrame(columns=["date", "signal", "forward_return"])
    results = results.copy()
    results["date"] = results["entry_at"]
    results["signal"] = results["position"]
    results["forward_return"] = results["net_return"]
    return results
