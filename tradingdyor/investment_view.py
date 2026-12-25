from __future__ import annotations

from datetime import datetime, timezone
import math
from urllib.parse import urlparse
from typing import Any


def build_investment_view(
    *,
    ticker: str,
    current_price: float | None,
    currency: str | None,
    evidence_coverage: float,
    price_as_of: str | None,
    valuation: dict[str, Any] | None,
    horizon_months: int,
    risks: list[str] | None = None,
    catalysts: list[str] | None = None,
    invalidation: list[str] | None = None,
    contradictions: list[str] | None = None,
) -> dict[str, Any]:
    """Independent scenario-based investment assessment; never reads model scores or hit rates."""
    if not isinstance(ticker, str):
        raise ValueError("ticker must be a string")
    symbol = ticker.strip().upper()
    if not symbol or len(symbol) > 15 or not symbol[0].isalnum() or any(
        ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-" for ch in symbol
    ):
        raise ValueError("invalid ticker")
    for label, values in (("risks", risks), ("catalysts", catalysts),
                          ("invalidation", invalidation), ("contradictions", contradictions)):
        if values is not None and (
            not isinstance(values, list) or not all(isinstance(x, str) and x.strip() for x in values)
        ):
            raise ValueError(f"{label} must be a list of non-empty strings")
    if isinstance(horizon_months, bool) or not isinstance(horizon_months, int) or not 1 <= horizon_months <= 60:
        raise ValueError("horizon_months must be an integer between 1 and 60")
    if (isinstance(evidence_coverage, bool) or not isinstance(evidence_coverage, (int, float))
            or not math.isfinite(float(evidence_coverage)) or not 0 <= evidence_coverage <= 1):
        raise ValueError("evidence_coverage must be a finite number between 0 and 1")
    if current_price is not None and (
        isinstance(current_price, bool) or not isinstance(current_price, (int, float))
        or not math.isfinite(float(current_price)) or current_price <= 0
    ):
        raise ValueError("current_price must be a finite positive number")
    now = datetime.now(timezone.utc)
    price_time = None
    if price_as_of:
        if not isinstance(price_as_of, str):
            raise ValueError("price_as_of must be an ISO-8601 timestamp with timezone")
        try:
            price_time = datetime.fromisoformat(price_as_of.replace("Z", "+00:00"))
            if price_time.tzinfo is None:
                raise ValueError
            price_time = price_time.astimezone(timezone.utc)
        except ValueError:
            raise ValueError("price_as_of must be an ISO-8601 timestamp with timezone")
    age_days = (now - price_time).total_seconds() / 86400 if price_time else None

    cases = {}
    reasons = []
    valuation_sources = []
    valid_valuation = isinstance(valuation, dict)
    if valid_valuation:
        raw_cases = valuation.get("cases", {})
        if not isinstance(raw_cases, dict):
            raise ValueError("valuation.cases must be an object")
        for name in ("bear", "base", "bull"):
            case = raw_cases.get(name)
            if not isinstance(case, dict):
                valid_valuation = False
                break
            value = case.get("fair_value")
            assumptions = case.get("assumptions")
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(float(value)) or value <= 0):
                raise ValueError(f"{name} fair_value must be a finite positive number")
            if not isinstance(assumptions, list) or not assumptions or not all(isinstance(x, str) and x.strip() for x in assumptions):
                raise ValueError(f"{name} assumptions must be a non-empty list")
            cases[name] = {"fair_value": float(value), "assumptions": assumptions}
        sources = valuation.get("sources", [])
        if not isinstance(sources, list):
            raise ValueError("valuation.sources must be a list")
        valuation_sources = [
            x for x in sources
            if isinstance(x, str) and urlparse(x).scheme == "https" and urlparse(x).hostname
        ]
        source_domains = {urlparse(x).hostname.lower().removeprefix("www.") for x in valuation_sources}
        valid_valuation = valid_valuation and len(source_domains) >= 2
        if valid_valuation and not cases["bear"]["fair_value"] <= cases["base"]["fair_value"] <= cases["bull"]["fair_value"]:
            raise ValueError("fair values must satisfy bear <= base <= bull")

    fresh_price = age_days is not None and -0.02 <= age_days <= 7
    if current_price is None or not fresh_price:
        reasons.append("Current price is missing or stale; scenario returns are not calculated.")
    if not valid_valuation:
        reasons.append("A sourced bear/base/bull valuation with explicit assumptions is required.")
    if evidence_coverage < 0.65:
        reasons.append("Evidence coverage is below the minimum investment-assessment threshold.")
    if valid_valuation and len({urlparse(x).hostname.lower() for x in valuation_sources}) < 2:
        reasons.append("At least two independent valuation source domains are required.")
    decision_context_complete = bool(risks and catalysts and invalidation) and not contradictions
    if not (risks and catalysts and invalidation):
        reasons.append("Risks, catalysts and thesis-invalidation conditions must be documented.")
    if contradictions:
        reasons.append("Contradictory evidence is unresolved; the investment view is held pending review.")

    scenarios = {}
    if current_price is not None and fresh_price and valid_valuation:
        for name, case in cases.items():
            scenarios[name] = {
                "fair_value": case["fair_value"],
                "return": case["fair_value"] / current_price - 1,
                "assumptions": case["assumptions"],
            }
        base_return = scenarios["base"]["return"]
        bear_return = scenarios["bear"]["return"]
        if evidence_coverage >= 0.65 and decision_context_complete and len(
            {urlparse(x).hostname.lower().removeprefix("www.") for x in valuation_sources}
        ) >= 2:
            if base_return >= 0.20 and bear_return > -0.35:
                action = "BUY"
            elif base_return <= -0.15:
                action = "SELL"
            else:
                action = "HOLD"
        else:
            action = "HOLD"
        reasons.append("Investment view is derived from sourced scenario values and current price, not model-performance metrics.")
    else:
        action = "HOLD"

    return {
        "ticker": symbol,
        "investment_assessment": {
            "action": action,
            "horizon_months": horizon_months,
            "currency": currency,
            "current_price": current_price,
            "price_as_of": price_as_of,
            "price_age_days": round(age_days, 2) if age_days is not None else None,
            "evidence_coverage": evidence_coverage,
            "scenarios": scenarios,
            "valuation_sources": valuation_sources,
            "risks": risks or [],
            "catalysts": catalysts or [],
            "thesis_invalidation": invalidation or [],
            "contradictions": contradictions or [],
            "reasons": reasons,
            "status": "assessed" if scenarios and evidence_coverage >= 0.65 and decision_context_complete and len(
                {urlparse(x).hostname.lower().removeprefix("www.") for x in valuation_sources}
            ) >= 2 else "insufficient_evidence",
            "decision_rule": {
                "buy": "base-case upside >= 20% and bear-case downside > -35%",
                "sell": "base-case downside <= -15%",
                "otherwise": "HOLD",
                "minimum_evidence_coverage": 0.65,
                "maximum_price_age_days": 7,
            },
            "advisory_only": True,
        },
        "model_performance": {
            "included": False,
            "reason": "Model accuracy, calibration and realized returns are reported separately.",
        },
    }


def summarize_model_performance(outcomes: list[Any]) -> dict[str, Any]:
    """Metrics about the research model only; this function does not emit an investment action."""
    if not outcomes:
        return {"status": "insufficient_sample", "observations": 0,
                "directional_accuracy": None, "avg_excess_return": None,
                "risk_breach_rate": None, "investment_recommendation": None}
    resolved = [x for x in outcomes if x.directional_hit is not None]
    excess = [x.excess_return for x in outcomes if x.excess_return is not None]
    return {
        "status": "measured" if len(outcomes) >= 30 else "insufficient_sample",
        "observations": len(outcomes),
        "directional_accuracy": sum(bool(x.directional_hit) for x in resolved) / len(resolved) if resolved else None,
        "avg_excess_return": sum(excess) / len(excess) if excess else None,
        "risk_breach_rate": sum(bool(x.risk_breached) for x in outcomes) / len(outcomes),
        "avg_max_adverse_return": sum(x.max_adverse_return for x in outcomes) / len(outcomes),
        "investment_recommendation": None,
    }
