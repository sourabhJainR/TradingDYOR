from tradingdyor.autonomous import run_cycle, run_market


def test_autonomous_cycle_paginates_and_creates_market_briefs():
    calls = []
    def screen(market, **kwargs):
        calls.append((market, kwargs["offset"], kwargs["limit"]))
        rows = [{"ticker": "AAA", "name": "Alpha", "exchange": "NASDAQ",
                 "snapshot": {"market_cap": 10, "currency": "USD", "price_as_of": "2026-12-24T00:00:00Z"}}]
        if kwargs["offset"]:
            rows = [{"ticker": "BBB", "name": "Beta", "exchange": "NYSE",
                     "snapshot": {"market_cap": 20, "currency": "USD"}}]
        return {"status": "available", "candidate_count": 24, "next_offset": kwargs["offset"] + kwargs["limit"],
                "included": rows, "excluded": [], "universe_sources": ["https://exchange.example/list"]}
    brief_calls = []
    def brief(ticker, **kwargs):
        brief_calls.append(ticker)
        return {"research": {"status": "complete"}, "recommendation": {"action": "HOLD"}}

    result = run_cycle(["US"], max_candidates=24, brief_limit=2, screen_fn=screen, brief_fn=brief)
    market = result["markets"][0]
    assert result["status"] == "available"
    assert calls == [("US", 0, 12), ("US", 12, 12)]
    assert [row["ticker"] for row in market["shortlist"]] == ["BBB", "AAA"]
    assert brief_calls == ["BBB", "AAA"]
    assert result["safety"]["automated_trading"] is False


def test_partial_provider_failure_is_reported_without_false_success():
    def screen(_market, **_kwargs):
        return {"status": "partial", "candidate_count": 1, "next_offset": 1,
                "included": [{"ticker": "AAA", "snapshot": {}}], "excluded": []}
    def brief(_ticker, **_kwargs):
        raise TimeoutError()

    result = run_market("US", max_candidates=1, brief_limit=1, screen_fn=screen, brief_fn=brief)
    assert result["status"] == "partial"
    assert result["briefs"][0]["status"] == "unavailable"
    assert result["errors"] == [{"stage": "brief", "ticker": "AAA", "error_type": "TimeoutError"}]


def test_autonomous_cycle_fails_closed_when_all_markets_unavailable():
    def screen(_market, **_kwargs):
        return {"status": "unavailable", "candidate_count": 0, "included": [], "excluded": []}
    result = run_cycle(["US", "INDIA"], screen_fn=screen, brief_fn=lambda *_a, **_k: {})
    assert result["status"] == "unavailable"
    assert all(row["status"] == "unavailable" for row in result["markets"])


def test_missing_brief_status_is_unavailable_not_success():
    def screen(_market, **_kwargs):
        return {"status": "available", "candidate_count": 1, "next_offset": 1,
                "included": [{"ticker": "AAA", "snapshot": {}}], "excluded": []}
    result = run_market("US", max_candidates=1, brief_limit=1,
                        screen_fn=screen, brief_fn=lambda *_a, **_k: {})
    assert result["briefs"][0]["status"] == "unavailable"
    assert result["status"] == "partial"


def test_provider_failures_in_excluded_rows_make_market_partial():
    def screen(_market, **_kwargs):
        return {"status": "available", "candidate_count": 1, "next_offset": 1,
                "included": [], "excluded": [{"ticker": "AAA", "status": "timeout"}]}
    result = run_market("US", max_candidates=1, screen_fn=screen)
    assert result["status"] == "partial"
    assert result["universe"]["failed_candidate_count"] == 1


def test_report_explicitly_separates_investment_assessment_from_model_performance():
    from tradingdyor.investment_view import summarize_model_performance
    metrics = summarize_model_performance([])
    assert metrics["investment_recommendation"] is None
    assert metrics["status"] == "insufficient_sample"



def test_cycle_runs_saved_screener_watchlist_and_alerts(tmp_path):
    from tradingdyor.product import ProductStore
    store = ProductStore(tmp_path / "product.sqlite")
    store.save_screener("Quality", "US", {"min_roe": 0.15})
    store.save_watchlist("Core", ["AAA"])
    store.add_alert("Price alert", "AAA", "price", "gt", 50)
    calls = []
    def screen(market, **kwargs):
        calls.append(kwargs["filters"])
        return {"status": "available", "candidate_count": 1, "page_size": 1,
                "next_offset": 1, "included": [{"ticker": "BBB", "snapshot": {"market_cap": 1}}],
                "excluded": []}
    def brief(ticker, **_kwargs):
        return {"research": {"status": "complete"}, "fundamentals": {"price": 60}}
    result = run_cycle(["US"], max_candidates=1, brief_limit=1,
                       screen_fn=screen, brief_fn=brief, product_store=store)
    assert calls == [{}, {"min_roe": 0.15}]
    assert result["saved_screeners"][0]["name"] == "Quality"
    assert result["watchlists"][0]["name"] == "Core"
    assert result["alert_evaluation"]["triggered"][0]["ticker"] == "AAA"


def test_autonomous_cycle_archives_fresh_official_universe_when_enabled(tmp_path, monkeypatch):
    import tradingdyor.universe as universe_module

    class FakeUniverseProvider:
        def load(self, market, refresh=False):
            assert market == "US"
            return {
                "status": "available",
                "fetched_at": "2026-12-25T00:00:00+00:00",
                "source_urls": ["https://exchange.example/list"],
                "symbols": [{"ticker": "AAA", "name": "Alpha", "exchange": "NASDAQ"}],
            }

    monkeypatch.setattr(universe_module, "UniverseProvider", FakeUniverseProvider)
    monkeypatch.setenv("TRADINGDYOR_ARCHIVE_UNIVERSES", "true")
    monkeypatch.setenv("TRADINGDYOR_UNIVERSE_HISTORY_DB", str(tmp_path / "universe.sqlite"))
    monkeypatch.setenv("TRADINGDYOR_ALERT_OUTBOX_DB", str(tmp_path / "outbox.sqlite"))

    result = run_cycle(
        ["US"], max_candidates=1, brief_limit=1,
        screen_fn=lambda *_a, **_k: {
            "status": "available", "candidate_count": 1, "next_offset": 1,
            "included": [{"ticker": "AAA", "snapshot": {}}], "excluded": [],
        },
        brief_fn=lambda *_a, **_k: {"research": {"status": "complete"}},
    )
    assert result["universe_archives"][0]["symbol_count"] == 1
    assert len(result["universe_archives"][0]["manifest_sha256"]) == 64
