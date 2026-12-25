from __future__ import annotations

from datetime import datetime, timezone
import os
from typing import Any, Callable

from .api import research_brief
from .universe import screen_universe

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

    while offset < max_candidates:
        page_limit = min(PAGE_SIZE, max_candidates - offset)
        try:
            page = screen_fn(market, offset=offset, limit=page_limit, timeout_seconds=15.0, filters={})
        except Exception as exc:
            errors.append({"stage": "screen", "error_type": type(exc).__name__})
            break

        status = str(page.get("status", "unavailable"))
        page_statuses.append(status)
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
            "scanned_count": min(offset, max_candidates),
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
) -> dict[str, Any]:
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
    statuses = [row["status"] for row in results]
    overall = "unavailable" if not statuses or all(x == "unavailable" for x in statuses) else (
        "available" if all(x == "available" for x in statuses) else "partial"
    )
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "revision": os.environ.get("GITHUB_SHA", "local"),
        "status": overall,
        "markets": results,
        "safety": {
            "advisory_only": True,
            "automated_trading": False,
            "brokerage_access": False,
            "missing_or_unavailable_evidence_is_not_a_positive_signal": True,
        },
    }
