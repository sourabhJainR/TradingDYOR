from __future__ import annotations

from datetime import datetime, timezone
import os
from typing import Any, Callable

from .api import research_brief
from .universe import screen_universe
from .product import ProductStore

PAGE_SIZE = 12
SUPPORTED_MARKETS = ("US", "INDIA")


def _candidate_rank(candidate: dict[str, Any]) -> tuple[float, str]:
    value = (candidate.get("snapshot") or {}).get("market_cap")
    try:
        cap = float(value)
    except (TypeError, ValueError):
        cap = -1.0
    if cap != cap or cap in (float("inf"), float("-inf")):
        cap = -1.0
    return (-cap, str(candidate.get("ticker", "")))


def run_market(
    market: str,
    *,
    max_candidates: int = 24,
    brief_limit: int = 4,
    screen_fn: Callable[..., dict[str, Any]] = screen_universe,
    brief_fn: Callable[..., dict[str, Any]] = research_brief,
    filters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    market = market.strip().upper()
    if market not in SUPPORTED_MARKETS:
        raise ValueError(f"unsupported market: {market}")
    if not 1 <= max_candidates <= 120:
        raise ValueError("max_candidates must be between 1 and 120")
    if not 1 <= brief_limit <= 12:
        raise ValueError("brief_limit must be between 1 and 12")

    offset = 0
    candidates: list[dict[str, Any]] = []
    exclusions = 0
    failed_candidate_count = 0
    page_statuses: list[str] = []
    universe_sources: list[str] = []
    universe_fetched_at = None
    candidate_count = 0
    errors: list[dict[str, str]] = []
    scanned_count = 0

    while offset < max_candidates:
        page_limit = min(PAGE_SIZE, max_candidates - offset)
        try:
            page = screen_fn(
                market, offset=offset, limit=page_limit, timeout_seconds=15.0,
                filters=filters or {},
            )
        except Exception as exc:
            errors.append({"stage": "screen", "error_type": type(exc).__name__})
            break

        status = str(page.get("status", "unavailable"))
        page_statuses.append(status)
        scanned_count += int(page.get("page_size") or len(page.get("included") or []) + len(page.get("excluded") or []))
        candidate_count = max(candidate_count, int(page.get("candidate_count") or 0))
        universe_fetched_at = page.get("universe_fetched_at") or universe_fetched_at
        universe_sources = list(dict.fromkeys(universe_sources + list(page.get("universe_sources") or [])))
        excluded_rows = page.get("excluded") or []
        exclusions += len(excluded_rows)
        failed_candidate_count += sum(
            row.get("status") in {"unavailable", "timeout", "not_started"}
            for row in excluded_rows if isinstance(row, dict)
        )
        candidates.extend(
            row for row in page.get("included", [])
            if isinstance(row, dict) and isinstance(row.get("ticker"), str)
        )

        next_offset = page.get("next_offset")
        if not isinstance(next_offset, int) or next_offset <= offset:
            break
        offset = next_offset
        if status == "unavailable" or offset >= candidate_count:
            break

    candidates = sorted(candidates, key=_candidate_rank)
    selected = candidates[:brief_limit]
    briefs: list[dict[str, Any]] = []
    for candidate in selected:
        ticker = candidate["ticker"]
        try:
            brief = brief_fn(ticker, timespan="7d")
            research = brief.get("research") if isinstance(brief, dict) else None
            research_status = research.get("status") if isinstance(research, dict) else None
            if research_status not in {"complete", "partial", "unavailable"}:
                research_status = "unavailable"
            briefs.append({
                "ticker": ticker,
                "status": research_status,
                "brief": brief,
            })
        except Exception as exc:
            errors.append({"stage": "brief", "ticker": ticker, "error_type": type(exc).__name__})
            briefs.append({"ticker": ticker, "status": "unavailable", "error_type": type(exc).__name__})

    failed_pages = any(status != "available" for status in page_statuses)
    failed_briefs = any(row.get("status") != "complete" for row in briefs)
    status = "partial" if errors or failed_pages or failed_briefs or failed_candidate_count else "available"
    if not page_statuses or (not candidates and page_statuses[-1] == "unavailable"):
        status = "unavailable"

    return {
        "market": market,
        "status": status,
        "universe": {
            "candidate_count": candidate_count,
            "scanned_count": min(scanned_count, max_candidates),
            "included_count": len(candidates),
            "excluded_count": exclusions,
            "failed_candidate_count": failed_candidate_count,
            "fetched_at": universe_fetched_at,
            "source_urls": universe_sources,
            "page_statuses": page_statuses,
        },
        "shortlist": [
            {
                "ticker": row["ticker"],
                "name": row.get("name"),
                "exchange": row.get("exchange"),
                "market_cap": (row.get("snapshot") or {}).get("market_cap"),
                "currency": (row.get("snapshot") or {}).get("currency"),
                "price_as_of": (row.get("snapshot") or {}).get("price_as_of"),
            }
            for row in selected
        ],
        "briefs": briefs,
        "errors": errors,
        "advisory_only": True,
        "automated_trading": False,
    }


def run_cycle(
    markets: list[str] | tuple[str, ...] = SUPPORTED_MARKETS,
    *,
    max_candidates: int = 24,
    brief_limit: int = 4,
    screen_fn: Callable[..., dict[str, Any]] = screen_universe,
    brief_fn: Callable[..., dict[str, Any]] = research_brief,
    product_store: ProductStore | None = None,
) -> dict[str, Any]:
    store = product_store or ProductStore()
    selected_markets = {str(market).strip().upper() for market in markets}
    results = [
        run_market(
            market,
            max_candidates=max_candidates,
            brief_limit=brief_limit,
            screen_fn=screen_fn,
            brief_fn=brief_fn,
        )
        for market in markets
    ]
    universe_archives = []
    if os.environ.get("TRADINGDYOR_ARCHIVE_UNIVERSES", "false").strip().lower() in {"1", "true", "yes"}:
        from .universe import UniverseProvider
        from .universe_history import UniverseHistoryStore
        history_path = os.environ.get("TRADINGDYOR_UNIVERSE_HISTORY_DB", ".tradingdyor/universe_history.sqlite")
        for market in sorted(selected_markets):
            current_universe = UniverseProvider().load(market, refresh=False)
            if current_universe.get("status") != "available":
                universe_archives.append({"market": market, "status": current_universe.get("status", "unavailable")})
                continue
            history_store = UniverseHistoryStore(history_path)
            try:
                universe_archives.append(history_store.record(market, current_universe))
            finally:
                history_store.close()
    statuses = [row["status"] for row in results]
    saved_screener_results = []
    for saved in store.list_screeners()[:10]:
        if saved["market"] not in selected_markets:
            continue
        result = run_market(
            saved["market"], max_candidates=max_candidates, brief_limit=brief_limit,
            screen_fn=screen_fn, brief_fn=brief_fn, filters=saved["filters"],
        )
        saved_screener_results.append({"name": saved["name"], **result})
        statuses.append(result["status"])

    watchlist_results = []
    watchlist_snapshots: dict[str, dict[str, Any]] = {}
    watchlist_errors = []
    remaining_watchlist_budget = 30
    for watchlist in store.list_watchlists():
        if remaining_watchlist_budget <= 0:
            break
        selected = watchlist["tickers"][:remaining_watchlist_budget]
        remaining_watchlist_budget -= len(selected)
        researched = {}
        for ticker in selected:
            try:
                brief = brief_fn(ticker, timespan="7d")
                if not isinstance(brief, dict):
                    raise ValueError("brief provider returned an invalid response")
                store.save_snapshot(ticker, brief)
                research_status = (brief.get("research") or {}).get("status", "unavailable")
                researched[ticker] = {"status": research_status, "brief": brief}
                fundamentals = brief.get("fundamentals")
                if research_status == "complete" and isinstance(fundamentals, dict):
                    watchlist_snapshots[ticker] = dict(fundamentals)
                    evidence = brief.get("evidence") or {}
                    if evidence.get("coverage") is not None:
                        watchlist_snapshots[ticker]["evidence_coverage"] = evidence["coverage"]
                elif research_status != "complete":
                    watchlist_errors.append({
                        "watchlist": watchlist["name"], "ticker": ticker,
                        "status": research_status,
                    })
            except Exception as exc:
                watchlist_errors.append({"watchlist": watchlist["name"], "ticker": ticker,
                                         "error_type": type(exc).__name__})
                researched[ticker] = {"status": "unavailable"}
        watchlist_results.append({"name": watchlist["name"], "results": researched})
        statuses.append(
            "partial" if any(row.get("status") != "complete" for row in researched.values())
            else "available"
        )
    alert_results = store.evaluate_alerts(watchlist_snapshots)
    from .webhook_delivery import WebhookOutbox
    outbox_path = os.environ.get("TRADINGDYOR_ALERT_OUTBOX_DB", str(store.path.parent / "alert_outbox.sqlite"))
    outbox = WebhookOutbox(outbox_path)
    try:
        queued_alerts = outbox.enqueue(alert_results["triggered"])
        alert_delivery = outbox.deliver_due()
    finally:
        outbox.close()
    if watchlist_errors or alert_results["unavailable"] or alert_delivery["status"] in {"partial", "rejected"}:
        statuses.append("partial")
    overall = "unavailable" if not statuses or all(x == "unavailable" for x in statuses) else (
        "available" if all(x == "available" for x in statuses) else "partial"
    )
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "revision": os.environ.get("GITHUB_SHA", "local"),
        "status": overall,
        "markets": results,
        "universe_archives": universe_archives,
        "saved_screeners": saved_screener_results,
        "watchlists": watchlist_results,
        "watchlist_errors": watchlist_errors,
        "alert_evaluation": alert_results,
        "alert_delivery": {**alert_delivery, "queued": queued_alerts},
        "safety": {
            "advisory_only": True,
            "automated_trading": False,
            "brokerage_access": False,
            "missing_or_unavailable_evidence_is_not_a_positive_signal": True,
        },
    }
