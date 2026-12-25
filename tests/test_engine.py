from tradingdyor.models import SecuritySnapshot
from tradingdyor.decision import decide

def test_low_evidence_is_hold():
    d=decide(SecuritySnapshot(ticker="TEST",evidence_coverage=0.1))
    assert d.action=="HOLD"

def test_good_growth_can_generate_signal():
    s=SecuritySnapshot(ticker="TEST",revenue_growth=.40,earnings_growth=.50,roe=.30,
                       pe=18,debt_to_equity=.2,momentum_12m=.30,volatility_90d=.20,
                       evidence_coverage=.9)
    assert decide(s).action in {"BUY","HOLD"}


from tradingdyor.decision import decide
from tradingdyor.models import SecuritySnapshot


def test_same_tier_claim_conflict_forces_hold():
    snapshot = SecuritySnapshot(
        ticker="ABC", price=100, currency="USD", evidence_coverage=0.95,
        roe=0.25, revenue_growth=0.30, earnings_growth=0.25,
        debt_to_equity=0.1, momentum_12m=0.4, volatility_90d=0.2,
    )
    result = decide(snapshot, evidence_coverage=0.95, provenance={
        "reconciled": [{"claim": "revenue", "status": "contested",
                        "claim_ids": ["one", "two"]}]
    })
    assert result.action == "HOLD"
    assert any("forces HOLD" in reason for reason in result.key_reasons)


def test_missing_or_stale_price_timestamp_forces_hold():
    from datetime import datetime, timedelta, timezone
    from tradingdyor.decision import decide
    from tradingdyor.models import SecuritySnapshot

    snapshot = SecuritySnapshot(
        ticker="ABC", price=100, evidence_coverage=0.95, roe=0.3,
        revenue_growth=0.4, earnings_growth=0.3, momentum_12m=0.5,
        price_as_of=datetime.now(timezone.utc) - timedelta(days=30),
    )
    result = decide(snapshot, evidence_coverage=0.95)
    assert result.action == "HOLD"
    assert any("stale" in reason.lower() for reason in result.key_reasons)
    assert result.confidence <= 0.20
