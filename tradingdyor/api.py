from pathlib import Path
from datetime import datetime, timezone
import os
import hashlib
import json
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from .models import SecuritySnapshot
from .decision import decide
from .sources import SOURCES
from .research import rank_universe
from .learning import RoutingPolicy
from .research_engine import research_ticker, research_universe
from .store import count
from .filings import sec_filings, filing_signal_tags
from .counterfactual import evaluate_branches
from .strategy_validation import walk_forward_strategies, summarize_strategy_walk_forward
from .walk_forward import evaluate_walk_forward, summarize_walk_forward
from .experience import Experience, ExperienceMemory
from .outcome_learning import DecisionEpisode, OutcomeMemory, evaluate_episode, stable_episode_id
from .market_data import snapshot_ticker
from .market_intelligence import market_intelligence
from .institutional import parse_13f, summarize_positions
from .macro_adapter import live_macro, fred_series
from .sector_adapter import sector_state
from .patents import search_patents
from .decision_fabric import DecisionFabric
from .monthly_optimizer import build_monthly_recommendations
from .news_sentiment import fetch_company_news
from .point_in_time import Observation, PointInTimeStore
from .macro_intelligence import macro_state
from .regime_intelligence import EventMemory
from .event_intelligence import build_forecast, extract_event_candidates
from .advance_tax import from_official_observation, official_source_status, tax_calendar, AdvanceTaxMemory
from .product import ProductStore
from .investment_view import build_investment_view, summarize_model_performance

from .research_graph import ResearchGraph
from .orchestrator import ResearchOrchestrator
from .research_collectors import COLLECTORS

app=FastAPI(title="TradingDYOR", version="0.5.0")
policy=RoutingPolicy.load()
experience=ExperienceMemory()
fabric=DecisionFabric(policy, experience)
outcomes=OutcomeMemory()
WEB_ROOT=Path(__file__).resolve().parent.parent / "web"

@app.get("/health")
def health():
    return {"status":"ok","sources":len(SOURCES),"evidence_records":count(),"ui":"spa"}

@app.get("/sources")
def sources(): return [s.__dict__ for s in SOURCES]

@app.get("/")
def spa(): return FileResponse(WEB_ROOT / "index.html")

@app.get("/sources.html")
def sources_library(): return FileResponse(WEB_ROOT / "sources.html")

@app.get("/brief/{ticker}")
def one_page_brief_app(ticker: str): return FileResponse(WEB_ROOT / "brief.html")

@app.post("/research/score")
def score(snapshot: SecuritySnapshot):
    if not 0 <= snapshot.evidence_coverage <= 1: raise HTTPException(400,"evidence_coverage must be between 0 and 1")
    return decide(snapshot).model_dump(mode="json")

@app.post("/research/universe")
def universe(snapshots: list[SecuritySnapshot]):
    if not snapshots: raise HTTPException(400,"at least one snapshot is required")
    return {k:[x.model_dump(mode="json") for x in v] for k,v in rank_universe(snapshots).items()}

@app.get("/research/screener")
def research_screener(
    market: str = "US",
    exchange: str | None = None,
    offset: int = 0,
    limit: int = 12,
    timeout_seconds: float = 12.0,
    sector: str | None = None,
    min_market_cap: float | None = None,
    max_pe: float | None = None,
    min_revenue_growth: float | None = None,
    min_earnings_growth: float | None = None,
    min_roe: float | None = None,
    max_debt_to_equity: float | None = None,
    min_momentum_12m: float | None = None,
    max_volatility_90d: float | None = None,
    min_dividend_yield: float | None = None,
    min_average_volume: float | None = None,
    industry: str | None = None,
    max_ps: float | None = None,
    max_ev_to_ebitda: float | None = None,
    min_profit_margin: float | None = None,
    min_operating_margin: float | None = None,
    min_free_cash_flow: float | None = None,
):
    from .universe import screen_universe
    filters = {
        "sector": sector,
        "min_market_cap": min_market_cap,
        "max_pe": max_pe,
        "min_revenue_growth": min_revenue_growth,
        "min_earnings_growth": min_earnings_growth,
        "min_roe": min_roe,
        "max_debt_to_equity": max_debt_to_equity,
        "min_momentum_12m": min_momentum_12m,
        "max_volatility_90d": max_volatility_90d,
        "min_dividend_yield": min_dividend_yield,
        "min_average_volume": min_average_volume,
        "industry": industry,
        "max_ps": max_ps,
        "max_ev_to_ebitda": max_ev_to_ebitda,
        "min_profit_margin": min_profit_margin,
        "min_operating_margin": min_operating_margin,
        "min_free_cash_flow": min_free_cash_flow,
    }
    try:
        result = screen_universe(
            market, exchange=exchange, offset=offset, limit=limit,
            timeout_seconds=timeout_seconds, filters=filters,
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except OSError as exc:
        raise HTTPException(503, {"message": "screener cache is unavailable", "error_type": type(exc).__name__})
    if result.get("status") == "unavailable":
        raise HTTPException(503, {
            "message": "exchange universe unavailable and no usable cache exists",
            "error_type": result.get("error_type"),
        })
    return result


@app.get("/research/ticker/{ticker}")
def ticker(ticker: str): return research_ticker(ticker.upper())

@app.post("/research/live-universe")
def live_universe(tickers: list[str]):
    if not tickers: raise HTTPException(400,"at least one ticker is required")
    return research_universe([x.upper() for x in tickers[:200]])

@app.get("/research/evidence/{ticker}")
def research_evidence(ticker: str):
    filings = sec_filings(ticker.upper(), limit=20)
    return {
        "ticker": ticker.upper(),
        "filings": [f.__dict__ for f in filings],
        "event_tags": [
            {"form": f.form, "filed": f.filed, "tags": filing_signal_tags(f"{f.form} {f.primary_document}"), "url": f.url}
            for f in filings
        ],
    }

@app.get("/research/market-intelligence/{ticker}")
def research_market_intelligence(ticker: str):
    return market_intelligence(ticker.upper())



def _source_datetime(value):
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _point_in_time_path():
    return os.environ.get("TRADINGDYOR_PIT_DB", ".tradingdyor/point_in_time.sqlite")


def _event_memory_path():
    return os.environ.get("TRADINGDYOR_EVENT_DB", ".tradingdyor/events.json")


def _persist_brief_observations(ticker, snapshot, events, news):
    now = datetime.now(timezone.utc)
    price_as_of = _source_datetime(snapshot.get("price_as_of"))
    snapshot_retrieved_at = _source_datetime(snapshot.get("retrieved_at")) or now
    news_retrieved_at = _source_datetime(news.get("retrieved_at"))
    added = 0
    eligible_added = 0
    try:
        store = PointInTimeStore(_point_in_time_path())
        try:
            def record(observation):
                nonlocal added, eligible_added
                inserted = store.add(observation)
                if inserted:
                    added += 1
                    anchor = _source_datetime(observation.availability_time())
                    eligible_added += int(anchor is not None and anchor <= now)

            market_url = f"https://finance.yahoo.com/quote/{ticker}"
            for metric in (
                "price", "market_cap", "average_volume", "dividend_yield", "pe", "revenue_growth", "roe",
                "debt_to_equity", "momentum_12m", "volatility_90d",
            ):
                value = snapshot.get(metric)
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    continue
                record(Observation(
                    ticker=ticker, as_of=now, metric=metric, value=float(value),
                    source="market-data", source_url=market_url,
                    available_at=price_as_of if metric in {"price", "momentum_12m", "volatility_90d"} else None,
                    retrieved_at=snapshot_retrieved_at,
                    provider="yfinance", extraction_version="brief-v2",
                ))
            filing_rows = events.get("filings", {}).get("filings", [])
            for filing in filing_rows if isinstance(filing_rows, list) else []:
                if not isinstance(filing, dict):
                    continue
                url = filing.get("url")
                filed = _source_datetime(filing.get("filed"))
                if not isinstance(url, str) or not url.startswith(("https://", "http://")):
                    continue
                form = str(filing.get("form") or "filing")
                document = str(filing.get("document") or "")
                record(Observation(
                    ticker=ticker,
                    as_of=now,
                    metric=f"filing:{form}:{filed.isoformat() if filed else 'unknown'}",
                    value=document,
                    source="SEC",
                    source_url=url,
                    available_at=filed,
                    retrieved_at=now,
                    provider="SEC",
                    extraction_version="brief-v1",
                ))
            articles = news.get("articles", [])
            for article in articles if isinstance(articles, list) else []:
                if not isinstance(article, dict):
                    continue
                url = article.get("url")
                if not isinstance(url, str) or not url.startswith(("https://", "http://")):
                    continue
                providers = article.get("source_providers", [])
                source = "+".join(str(item) for item in providers) or "news"
                published_at = _source_datetime(article.get("published_at") or article.get("publish_time"))
                observed_at = _source_datetime(article.get("observed_at") or article.get("seen_at"))
                available_at = _source_datetime(article.get("available_at"))
                story_id = str(article.get("story_id") or "")
                identity = story_id or hashlib.sha256(url.encode("utf-8")).hexdigest()
                record(Observation(
                    ticker=ticker,
                    as_of=now,
                    metric=f"news:{identity}",
                    value=str(article.get("title") or ""),
                    source=source,
                    source_url=url,
                    available_at=available_at,
                    published_at=published_at,
                    observed_at=observed_at,
                    retrieved_at=_source_datetime(article.get("retrieved_at")) or news_retrieved_at or now,
                    provider=source,
                    content_digest=str(article.get("content_hash") or identity),
                    extraction_version=str(article.get("extraction_version") or "brief-v1"),
                ))
        finally:
            store.close()
        status = "stored" if added and eligible_added == added else "partial" if added else "empty"
        return {
            "status": status,
            "observations_added": added,
            "eligible_observations_added": eligible_added,
            "error_type": None,
        }
    except Exception as exc:
        return {
            "status": "partial" if added else "unavailable",
            "observations_added": added,
            "eligible_observations_added": eligible_added,
            "error_type": type(exc).__name__,
        }







def _persist_research_manifest(ticker: str, snapshot: dict, nodes: dict, news: dict) -> dict:
    from .research_manifest import build_research_manifest, ResearchManifestStore
    path = os.environ.get("TRADINGDYOR_RESEARCH_MANIFEST_DB", ".tradingdyor/research_manifests.sqlite")
    try:
        manifest = build_research_manifest(ticker, snapshot, nodes, news)
        store = ResearchManifestStore(path)
        try:
            recorded = store.record(manifest)
        finally:
            store.close()
        return {
            "status": "stored", "manifest_sha256": manifest["manifest_sha256"],
            "evidence_count": manifest["evidence_count"],
            "provider_count": manifest["provider_count"],
            "recorded_at": recorded["recorded_at"],
            "created": recorded["created"],
        }
    except Exception as exc:
        return {"status": "unavailable", "error_type": type(exc).__name__}


def _source_reliability_summary() -> dict:
    from .source_reliability import SourceReliabilityStore
    path = os.environ.get("TRADINGDYOR_SOURCE_RELIABILITY_DB", ".tradingdyor/source_reliability.sqlite")
    try:
        store = SourceReliabilityStore(path)
        try:
            return store.summary()
        finally:
            store.close()
    except Exception as exc:
        return {"status": "unavailable", "sources": [], "error_type": type(exc).__name__,
                "automatic_scoring": False}


def _persist_graph_claim_observations(ticker: str, nodes: dict) -> dict:
    now = datetime.now(timezone.utc)
    added = 0
    eligible = 0
    try:
        store = PointInTimeStore(_point_in_time_path())
        try:
            for node in nodes.values():
                result = node.get("result") if isinstance(node, dict) else None
                claims = result.get("claims", []) if isinstance(result, dict) else []
                for claim in claims if isinstance(claims, list) else []:
                    if not isinstance(claim, dict):
                        continue
                    label = str(claim.get("claim") or "").strip()
                    if label.startswith("news:"):
                        continue
                    url = claim.get("url")
                    if not isinstance(url, str) or not url.startswith("https://"):
                        continue
                    available = _source_datetime(claim.get("available_at"))
                    published = _source_datetime(claim.get("published_at"))
                    observed = _source_datetime(claim.get("observed_at"))
                    if not any((available, published, observed)):
                        continue
                    value = str(claim.get("value") or "")
                    source = str(claim.get("source") or "Unknown")
                    identity = hashlib.sha256(
                        f"{label}|{value}|{source}|{url}".encode("utf-8")
                    ).hexdigest()
                    inserted = store.add(Observation(
                        ticker=ticker, as_of=now, metric=f"claim:{identity[:24]}",
                        value=value, source=source, source_url=url,
                        available_at=available, published_at=published, observed_at=observed,
                        retrieved_at=now, provider=str(claim.get("provider") or source),
                        content_digest=str(claim.get("content_digest") or identity),
                        extraction_version=str(claim.get("extraction_version") or "graph-claim-v1"),
                    ))
                    if inserted:
                        added += 1
                        anchor = available or published or observed
                        eligible += int(anchor <= now)
        finally:
            store.close()
        return {"status": "stored" if added else "empty",
                "observations_added": added, "eligible_observations_added": eligible}
    except Exception as exc:
        return {"status": "partial" if added else "unavailable",
                "observations_added": added, "eligible_observations_added": eligible,
                "error_type": type(exc).__name__}

@app.get("/research/brief/{ticker}")
def research_brief(ticker: str, timespan: str = "7d"):
    """Build a partial-tolerant one-page brief from the research graph and current news."""
    symbol = ticker.strip().upper()
    if not symbol or len(symbol) > 15 or not symbol[0].isalnum() or any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-" for ch in symbol):
        raise HTTPException(400, "invalid ticker symbol")
    if timespan not in {"1d", "3d", "7d", "14d", "30d"}:
        raise HTTPException(400, "timespan must be one of 1d, 3d, 7d, 14d, 30d")
    brief_collectors = dict(COLLECTORS)
    brief_collectors["news"] = lambda value: COLLECTORS["news"](value, timespan=timespan)
    try:
        run = ResearchOrchestrator(fabric, outcome_memory=outcomes).run(symbol, brief_collectors)
    except Exception as exc:
        raise HTTPException(502, f"research graph unavailable: {type(exc).__name__}")
    nodes = run.graph.get("nodes", {}) if isinstance(run.graph, dict) else {}

    def node_result(name: str) -> dict:
        node = nodes.get(name, {})
        result = node.get("result") if isinstance(node, dict) else None
        return result if isinstance(result, dict) else {}

    fundamentals = node_result("fundamentals")
    snapshot = fundamentals.get("snapshot") or {}
    company_name = snapshot.get("company_name")
    decision = run.decision if isinstance(run.decision, dict) and run.decision.get("action") else {
        "ticker": symbol,
        "action": "HOLD",
        "score": 0.0,
        "confidence": 0.0,
        "evidence_coverage": 0.0,
        "strategy_agreement": 0.0,
        "thesis": "HOLD: company fundamentals were unavailable; no recommendation is supported.",
        "key_reasons": ["Fundamental snapshot unavailable"],
        "risks": ["Research providers did not return enough evidence"],
        "invalidation": [],
        "research_status": "unavailable",
        "missing_research_tasks": ["fundamentals"],
    }
    news_node = nodes.get("news") if isinstance(nodes, dict) else None
    if isinstance(news_node, dict):
        news_result = news_node.get("result")
        if isinstance(news_result, dict) and isinstance(news_result.get("news"), dict):
            news = news_result["news"]
        else:
            news = {
                "status": "unavailable" if news_node.get("status") in {"failed", "unavailable"} else "empty",
                "providers": [],
                "articles": [],
                "sentiment": {
                    "status": "unscored", "score": None, "sample_count": 0,
                    "publisher_count": 0, "confidence": 0.0,
                    "reason": "news graph node returned no structured result",
                },
            }
    else:
        market = "INDIA" if symbol.endswith((".NS", ".BO")) else "US"
        news = fetch_company_news(symbol, company_name, timespan=timespan, market=market)
    point_in_time = _persist_brief_observations(symbol, snapshot, {"filings": node_result("filings")}, news)
    graph_point_in_time = _persist_graph_claim_observations(symbol, nodes)
    data_manifest = _persist_research_manifest(symbol, snapshot, nodes, news)
    event_result = node_result("events")
    tracked_events = event_result.get("events", []) if isinstance(event_result.get("events"), list) else []
    source_names = {
        "fundamentals": "Company fundamentals",
        "filings": "Regulatory filings",
        "insiders": "Insider activity",
        "earnings": "Earnings",
        "corporate_actions": "Corporate actions",
        "sector": "Sector context",
        "macro": "Macro context",
        "patents": "Innovation and patents",
        "institutional": "Institutional activity",
        "news": "Multi-source news",
        "events": "Tracked event forecasts",
    }
    sources = []
    for key, label in source_names.items():
        node = nodes.get(key, {}) if isinstance(nodes, dict) else {}
        sources.append({
            "name": label,
            "status": node.get("status", "not_selected") if isinstance(node, dict) else "unknown",
            "evidence_count": node.get("evidence_count", 0) if isinstance(node, dict) else 0,
        })
    for provider in news.get("providers", []):
        sources.append({
            "name": provider.get("name", "News provider"),
            "status": provider.get("status", "unknown"),
            "retrieved_at": news.get("retrieved_at"),
        })
    return {
        "ticker": symbol,
        "company": {
            "name": company_name,
            "sector": snapshot.get("sector"),
            "industry": snapshot.get("industry"),
            "market_cap": snapshot.get("market_cap"),
            "price": snapshot.get("price"),
            "currency": snapshot.get("currency") or ("INR" if symbol.endswith((".NS", ".BO")) else "USD"),
            "as_of": snapshot.get("as_of"),
            "price_as_of": snapshot.get("price_as_of"),
            "retrieved_at": snapshot.get("retrieved_at"),
        },
        "recommendation": decision,
        "recommendation_type": "research_model_signal_not_investment_assessment",
        "investment_assessment": None,
        "fundamentals": snapshot,
        "metric_provenance": {
            key: {
                "provider": "Yahoo Finance via yfinance",
                "retrieved_at": snapshot.get("retrieved_at"),
                "as_of": snapshot.get("price_as_of") if key in {"price", "momentum_12m", "volatility_90d"} else None,
                "currency": snapshot.get("currency") if key in {"price", "market_cap", "free_cash_flow"} else None,
                "unit": ("currency_per_share" if key == "price" else "currency" if key in {"market_cap", "free_cash_flow"} else "shares_per_day" if key == "average_volume" else "multiple" if key in {"pe", "ps", "ev_to_ebitda", "debt_to_equity"} else "annualized_decimal_volatility" if key == "volatility_90d" else "decimal_return_or_margin"),
            }
            for key in ("price", "market_cap", "average_volume", "dividend_yield", "pe", "ps", "ev_to_ebitda", "revenue_growth", "earnings_growth", "roe", "profit_margin", "operating_margin", "debt_to_equity", "free_cash_flow", "momentum_12m", "volatility_90d")
            if snapshot.get(key) is not None
        },
        "events": {
            "filings": node_result("filings"),
            "earnings": node_result("earnings"),
            "insiders": node_result("insiders"),
            "corporate_actions": node_result("corporate_actions"),
            "sector": node_result("sector"),
            "macro": node_result("macro"),
            "patents": node_result("patents"),
            "tracked": tracked_events,
            "event_pressure": event_result.get("event_pressure"),
            "event_status": event_result.get("status", "unavailable"),
            "macro_status": node_result("macro").get("status", "unavailable"),
        },
        "news": news,
        "research": {
            "status": decision.get("research_status", "complete"),
            "evidence_yield": run.evidence_yield,
            "duration_ms": run.duration_ms,
            "provider_metrics": list(getattr(run, "provider_metrics", ()) or ()),
            "cost_measurement": {"status": "not_metered", "reason": "provider billing data is not available from current public data adapters"},
            "contradictions": run.contradictions,
            "claim_reconciliation": (getattr(run, "provenance", {}) or {}).get("reconciled", []),
        },
        "evidence": {
            "coverage": decision.get("evidence_coverage", 0.0),
            "sources": sources,
            "source_reliability": _source_reliability_summary(),
        },
        "point_in_time": {**point_in_time, "graph_claims": graph_point_in_time},
        "data_manifest": data_manifest,
        "advisory_only": True,
    }


@app.get("/research/history/{ticker}")
def research_history(ticker: str, as_of: datetime | None = None):
    symbol = ticker.strip().upper()
    if not symbol or len(symbol) > 15 or not symbol[0].isalnum() or any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-" for ch in symbol):
        raise HTTPException(400, "invalid ticker symbol")
    try:
        store = PointInTimeStore(_point_in_time_path())
    except Exception as exc:
        raise HTTPException(503, f"point-in-time store unavailable: {type(exc).__name__}")
    try:
        rows = store.latest(symbol, as_of)
        return {
            "ticker": symbol,
            "as_of": as_of,
            "observation_count": len(rows),
            "observations": [{
                "metric": row.metric, "value": row.value, "source": row.source,
                "source_url": row.source_url, "confidence": row.confidence,
                "available_at": row.available_at, "published_at": row.published_at,
                "observed_at": row.observed_at, "retrieved_at": row.retrieved_at,
                "provider": row.provider, "content_digest": row.content_digest,
                "extraction_version": row.extraction_version,
            } for row in rows],
        }
    except Exception as exc:
        raise HTTPException(503, f"point-in-time history unavailable: {type(exc).__name__}")
    finally:
        store.close()


@app.get("/research/news/{ticker}")
def research_news(ticker: str, timespan: str = "7d", limit: int = 25, market: str | None = None):
    symbol = ticker.strip().upper()
    selected_market = market or ("INDIA" if symbol.endswith((".NS", ".BO")) else "US")
    try:
        return fetch_company_news(symbol, timespan=timespan, limit=limit, market=selected_market)
    except ValueError as exc:
        raise HTTPException(400, str(exc))

@app.get("/research/macro")
def research_macro(series_id: str | None = None):
    data = live_macro()
    if series_id:
        data["fred"] = fred_series(series_id)
    return data

@app.get("/research/sector/{sector}")
def research_sector(sector: str):
    return sector_state(sector)

@app.get("/research/institutional/{manager_cik}")
def research_institutional(manager_cik: str, limit: int = 4):
    positions = parse_13f(manager_cik, max(1, min(limit, 8)))
    return summarize_positions(positions)

@app.post("/research/counterfactual/{ticker}")
def research_counterfactual(ticker: str, changes: dict[str, dict[str, float]], budget: int = 3):
    snapshot = snapshot_ticker(ticker.upper())
    selected = fabric.select_branches(list(changes), budget=max(1, min(3, budget)))
    selected_changes = {name: changes[name] for name in selected}
    return {"ticker": ticker.upper(), "selected_branches": selected, "branches": [b.__dict__ for b in evaluate_branches(snapshot, selected_changes)]}

@app.get("/research/monthly-recommendations")
def monthly_recommendations(
    market: str = "US",
    tickers: str | None = None,
    benchmark: str | None = None,
):
    selected = [x.strip() for x in tickers.split(",") if x.strip()] if tickers else None
    try:
        return build_monthly_recommendations(market, selected, benchmark)
    except ValueError as exc:
        raise HTTPException(400, str(exc))




@app.get("/research/macro-intelligence")
def macro_intelligence(market: str = "US"):
    try:
        return macro_state(market)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/research/regime-history")
def regime_history():
    from .regime_intelligence import extreme_event_history, classify_market_regime
    return {"current": classify_market_regime().__dict__, "historical_anchors": extreme_event_history()}


@app.get("/research/events")
def research_events():
    memory = EventMemory(_event_memory_path())
    return {"status": memory.load_status, "error_type": memory.load_error_type, "events": [x.__dict__ for x in memory.events], "calibration": memory.calibration()}


@app.post("/research/events/forecast")
def forecast_event(payload: dict):
    try:
        event = build_forecast(
            payload["category"], payload["entity"], payload["expected_at"],
            int(payload.get("window_days", 1)), float(payload.get("importance", 0.5)),
            float(payload.get("probability", 0.5)), float(payload.get("expected_direction", 0.0)),
            payload.get("source", "user-provided"),
            payload.get("affected_metrics", []), payload.get("thesis_impacts", []),
        )
        memory = EventMemory(_event_memory_path())
        memory.record_forecast(event)
        return event.__dict__
    except (RuntimeError, OSError) as exc:
        raise HTTPException(503, str(exc))
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc))


@app.post("/research/events/extract")
def extract_events(payload: dict):
    try:
        events = extract_event_candidates(
            str(payload["text"]), str(payload.get("category", "macro")),
            str(payload.get("entity", "market")), str(payload.get("source", "research")),
        )
        memory = EventMemory(_event_memory_path())
        for event in events:
            memory.record_forecast(event)
        return {"events": [x.__dict__ for x in events]}
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc))


@app.post("/research/events/{event_id}/observe")
def observe_event(event_id: str, payload: dict):
    try:
        event = EventMemory(_event_memory_path()).record_observation(
            event_id, str(payload["observed_at"]), float(payload["market_reaction"]),
            float(payload["surprise"]) if payload.get("surprise") is not None else None,
        )
        return event.__dict__
    except KeyError:
        raise HTTPException(404, "event forecast not found")
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))
    except (ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc))


@app.get("/research/advance-tax")
def advance_tax_status(year: int | None = None):
    from datetime import datetime
    target = year or datetime.now().year
    memory = AdvanceTaxMemory()
    return {"source_status": official_source_status(), "calendar": tax_calendar(target), "history": memory.history(), "latest": memory.latest()}


@app.post("/research/advance-tax")
def record_advance_tax(payload: dict):
    try:
        signal = from_official_observation(
            str(payload["period"]), payload.get("collection"),
            payload.get("yoy_growth"), payload.get("corporate_growth"),
            payload.get("personal_growth"), payload.get("source", "Income Tax Department"),
        )
        memory = AdvanceTaxMemory()
        memory.record(signal)
        return signal
    except (KeyError, ValueError, TypeError) as exc:
        raise HTTPException(400, str(exc))

def _price_series_digest(series) -> str | None:
    if series is None or getattr(series, "empty", True):
        return None
    rows = [(index.isoformat() if hasattr(index, "isoformat") else str(index), float(value))
            for index, value in series.dropna().items()]
    canonical = json.dumps(rows, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@app.get("/research/backtest/{ticker}")
def research_backtest(
    ticker: str,
    benchmark: str | None = None,
    train_sessions: int = 252,
    test_sessions: int = 21,
    transaction_cost_bps: float = 10.0,
):
    import yfinance as yf
    symbol = ticker.strip().upper()
    if not symbol or len(symbol) > 15 or any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-" for ch in symbol):
        raise HTTPException(400, "invalid ticker")
    default_benchmark = "^BSESN" if symbol.endswith(".BO") else "^NSEI" if symbol.endswith(".NS") else "^GSPC"
    selected_benchmark = benchmark or default_benchmark
    if selected_benchmark and (len(selected_benchmark) > 20 or any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789^.-" for ch in selected_benchmark)):
        raise HTTPException(400, "invalid benchmark symbol")
    try:
        history = yf.Ticker(symbol).history(period="10y", auto_adjust=True)
        benchmark_history = yf.Ticker(selected_benchmark).history(period="10y", auto_adjust=True) if selected_benchmark else None
        if history.empty:
            raise HTTPException(404, "no price history available")
        results = evaluate_walk_forward(
            history["Close"],
            benchmark_history["Close"] if benchmark_history is not None and not benchmark_history.empty else None,
            train_sessions=train_sessions, test_sessions=test_sessions,
            transaction_cost_bps=transaction_cost_bps,
        )
        return {
            "ticker": symbol, "benchmark": selected_benchmark or None,
            "summary": summarize_walk_forward(results),
            "observations": results.astype(object).where(results.notna(), None).to_dict(orient="records"),
            "methodology": {
                "entry": "next available session close after the signal timestamp",
                "strategy_selection": "training window only",
                "test_windows": "non-overlapping",
                "transaction_cost_bps_round_trip": transaction_cost_bps,
                "benchmark": "same entry and exit dates",
                "predictive_skill_claimed": False,
                "data_manifest": {
                    "provider": "Yahoo Finance via yfinance",
                    "retrieved_at": datetime.now(timezone.utc).isoformat(),
                    "asset_adjusted_close_sha256": _price_series_digest(history["Close"]),
                    "benchmark_adjusted_close_sha256": _price_series_digest(benchmark_history["Close"]) if benchmark_history is not None and not benchmark_history.empty else None,
                },
            },
        }
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"walk-forward evaluation unavailable: {type(exc).__name__}")

@app.get("/learning/experience")
def learning_experience(): return {"stats": experience.capability_stats()}

@app.post("/learning/experience")
def record_experience(payload: dict):
    row = Experience(**payload)
    experience.record(row)
    return {"recorded": True, "stats": experience.capability_stats()}

@app.get("/learning/policy")
def learning_policy(): return policy.snapshot()

@app.get("/learning/calibration")
def learning_calibration():
    return outcomes.calibration_stats()

@app.get("/learning/outcomes")
def learning_outcomes():
    return {"stats": outcomes.outcome_stats(),
            "pending": [x.__dict__ for x in outcomes.pending()],
            "outcomes": [x.__dict__ for x in outcomes.outcomes[-100:]]}

@app.post("/learning/decision")
def record_decision(payload: dict):
    try:
        episode = DecisionEpisode(**payload)
        outcomes.record_decision(episode)
        return {"recorded": True, "episode_id": episode.id}
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc))

@app.post("/learning/outcome/{episode_id}/evaluate")
def evaluate_outcome(episode_id: str, benchmark: str | None = "^GSPC"):
    episode=outcomes.get(episode_id)
    if not episode: raise HTTPException(404, "decision episode not found")
    try:
        outcome=evaluate_episode(episode, benchmark=benchmark)
        outcomes.record_outcome(outcome)
        policy.learn_outcome(outcome, episode)
        policy.save()
        return outcome.__dict__
    except Exception as exc:
        raise HTTPException(502, f"outcome evaluation failed: {exc}")

@app.post("/learning/outcomes/evaluate-due")
def evaluate_due_outcomes(benchmark: str | None = "^GSPC"):
    evaluated=[]
    for episode in outcomes.pending():
        try:
            outcome=evaluate_episode(episode, benchmark=benchmark)
            outcomes.record_outcome(outcome)
            policy.learn_outcome(outcome, episode)
            evaluated.append(outcome.__dict__)
        except Exception:
            continue
    if evaluated: policy.save()
    return {"evaluated": len(evaluated), "outcomes": evaluated, "stats": outcomes.outcome_stats()}

@app.get("/learning/plan")
def learning_plan(required_evidence: float = 0.7):
    capabilities=["filings","fundamentals","insiders","earnings","institutional","sector","macro","patents"]
    return fabric.plan(capabilities,max(0,min(1,required_evidence))).__dict__

@app.get("/research/patents/{organization}")
def research_patents(organization: str, limit: int = 25):
    return search_patents(organization, limit)

@app.get("/research/graph/{ticker}")
def research_graph_plan(ticker: str):
    graph = ResearchGraph()
    return ResearchOrchestrator(fabric).plan(graph)

@app.get("/research/run/{ticker}")
def research_run(ticker: str):
    run = ResearchOrchestrator(fabric, outcome_memory=outcomes).run(ticker.upper(), COLLECTORS)
    return run.__dict__


def _product_store():
    return ProductStore()


@app.get("/product/watchlists")
def product_watchlists():
    return {"watchlists": _product_store().list_watchlists()}


@app.post("/product/watchlists")
def save_product_watchlist(payload: dict):
    try:
        return _product_store().save_watchlist(payload.get("name"), payload.get("tickers"))
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.delete("/product/watchlists/{name}")
def delete_product_watchlist(name: str):
    if not _product_store().delete_watchlist(name):
        raise HTTPException(404, "watchlist not found")
    return {"deleted": True, "name": name}


@app.get("/product/screeners")
def product_screeners():
    return {"screeners": _product_store().list_screeners()}


@app.post("/product/screeners")
def save_product_screener(payload: dict):
    try:
        return _product_store().save_screener(
            payload.get("name"), payload.get("market", "US"), payload.get("filters", {})
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.delete("/product/screeners/{name}")
def delete_product_screener(name: str):
    if not _product_store().delete_screener(name):
        raise HTTPException(404, "screener not found")
    return {"deleted": True, "name": name}


@app.get("/product/alerts")
def product_alerts():
    return {"alerts": _product_store().list_alerts()}


@app.post("/product/alerts")
def create_product_alert(payload: dict):
    try:
        return _product_store().add_alert(
            payload.get("name"), payload.get("ticker"), payload.get("metric"),
            payload.get("operator"), payload.get("threshold"),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/product/alerts/evaluate")
def evaluate_product_alerts(payload: dict):
    try:
        return _product_store().evaluate_alerts(payload.get("snapshots", {}))
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/product/compare")
def compare_product_tickers(payload: dict):
    try:
        tickers = ProductStore._tickers(payload.get("tickers"))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    if len(tickers) > 10:
        raise HTTPException(400, "compare at most 10 tickers per request")
    store = _product_store()
    results, errors = {}, []
    for symbol in tickers:
        try:
            brief = research_brief(symbol)
            store.save_snapshot(symbol, brief)
            results[symbol] = brief
        except Exception as exc:
            errors.append({"ticker": symbol, "status": "unavailable",
                           "error_type": type(exc).__name__})
    return {"tickers": tickers, "results": results, "errors": errors,
            "investment_ranking": None,
            "note": "Comparison is evidence-led; no composite Buy ranking is inferred."}


@app.get("/product/compare/saved")
def compare_saved_product_tickers(tickers: str):
    try:
        return _product_store().compare_snapshots([x.strip() for x in tickers.split(",") if x.strip()])
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/product/performance")
def product_model_performance():
    return {"model_performance": summarize_model_performance(outcomes.outcomes),
            "calibration": outcomes.calibration_stats(),
            "investment_assessment": None}


@app.post("/product/investment-assessment")
def product_investment_assessment(payload: dict):
    try:
        if not isinstance(payload.get("ticker"), str):
            raise ValueError("ticker must be a string")
        from .source_verification import verify_sources
        valuation = payload.get("valuation")
        source_urls = valuation.get("sources", []) if isinstance(valuation, dict) else []
        source_verification = verify_sources(source_urls)
        contradictions = list(payload.get("contradictions") or [])
        if source_verification["status"] != "verified":
            contradictions.append("Valuation sources did not pass independent accessible-content verification")
        result = build_investment_view(
            ticker=payload["ticker"],
            current_price=payload.get("current_price"),
            currency=payload.get("currency"),
            evidence_coverage=float(payload.get("evidence_coverage", 0.0)),
            price_as_of=payload.get("price_as_of"),
            valuation=valuation,
            horizon_months=int(payload.get("horizon_months", 12)),
            risks=payload.get("risks"),
            catalysts=payload.get("catalysts"),
            invalidation=payload.get("invalidation"),
            contradictions=contradictions,
        )
        result["source_verification"] = source_verification
        return result
    except KeyError as exc:
        raise HTTPException(400, f"missing required field: {exc.args[0]}")
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, str(exc))


@app.get("/product/export/{ticker}")
def export_product_brief(ticker: str):
    symbol = ticker.strip().upper()
    try:
        brief = research_brief(symbol)
        stored = _product_store().save_snapshot(symbol, brief)
        return {"exported_at": datetime.now(timezone.utc).isoformat(),
                "snapshot": stored, "report": brief}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(502, f"brief export unavailable: {type(exc).__name__}")



@app.post("/product/screeners/{name}/run")
def run_saved_product_screener(name: str, offset: int = 0, limit: int = 12):
    if offset < 0 or not 1 <= limit <= 12:
        raise HTTPException(400, "offset must be non-negative and limit must be 1 to 12")
    saved = _product_store().get_screener(name)
    if saved is None:
        raise HTTPException(404, "screener not found")
    from .universe import screen_universe
    try:
        return screen_universe(
            saved["market"], offset=offset, limit=limit,
            timeout_seconds=12.0, filters=saved["filters"],
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except OSError as exc:
        raise HTTPException(503, f"screener unavailable: {type(exc).__name__}")


@app.post("/product/watchlists/{name}/research")
def research_product_watchlist(name: str):
    watchlist = next((x for x in _product_store().list_watchlists() if x["name"] == name), None)
    if watchlist is None:
        raise HTTPException(404, "watchlist not found")
    if len(watchlist["tickers"]) > 30:
        raise HTTPException(400, "research a maximum of 30 watchlist tickers per run")
    results, errors, snapshots = {}, [], {}
    store = _product_store()
    for symbol in watchlist["tickers"]:
        try:
            brief = research_brief(symbol)
            store.save_snapshot(symbol, brief)
            results[symbol] = brief
            research_status = (brief.get("research") or {}).get("status", "unavailable")
            fundamentals = brief.get("fundamentals") or {}
            if research_status == "complete" and isinstance(fundamentals, dict):
                snapshots[symbol] = dict(fundamentals)
                evidence = brief.get("evidence") or {}
                if evidence.get("coverage") is not None:
                    snapshots[symbol]["evidence_coverage"] = evidence["coverage"]
            else:
                errors.append({"ticker": symbol, "status": research_status})
        except Exception as exc:
            errors.append({"ticker": symbol, "status": "unavailable",
                           "error_type": type(exc).__name__})
    alert_result = store.evaluate_alerts(snapshots)
    return {"watchlist": name, "results": results, "errors": errors,
            "alerts": alert_result, "automated_trading": False}


@app.delete("/product/alerts/{alert_id}")
def delete_product_alert(alert_id: int):
    if not _product_store().delete_alert(alert_id):
        raise HTTPException(404, "alert not found")
    return {"deleted": True, "id": alert_id}


@app.patch("/product/alerts/{alert_id}")
def update_product_alert(alert_id: int, payload: dict):
    if not isinstance(payload.get("enabled"), bool):
        raise HTTPException(400, "enabled must be a boolean")
    if not _product_store().set_alert_enabled(alert_id, payload["enabled"]):
        raise HTTPException(404, "alert not found")
    return {"updated": True, "id": alert_id, "enabled": payload["enabled"]}


def _universe_history_path():
    return os.environ.get("TRADINGDYOR_UNIVERSE_HISTORY_DB", ".tradingdyor/universe_history.sqlite")


@app.post("/research/universe/archive/{market}")
def archive_research_universe(market: str, refresh: bool = True):
    from .universe import UniverseProvider
    from .universe_history import UniverseHistoryStore
    selected = market.strip().upper()
    try:
        universe = UniverseProvider().load(selected, refresh=refresh)
        if universe.get("status") != "available":
            raise HTTPException(503, {
                "message": "a fresh official exchange universe is required for archival",
                "status": universe.get("status"),
                "error_type": universe.get("error_type"),
            })
        store = UniverseHistoryStore(_universe_history_path())
        try:
            return store.record(selected, universe)
        finally:
            store.close()
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, f"universe archive unavailable: {type(exc).__name__}")


@app.get("/research/universe/history/{market}")
def research_universe_history(market: str, limit: int = 100):
    from .universe_history import UniverseHistoryStore
    try:
        store = UniverseHistoryStore(_universe_history_path())
        try:
            return {"market": market.upper(), "snapshots": store.history(market, limit)}
        finally:
            store.close()
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/research/universe/membership/{market}")
def research_universe_membership(market: str, as_of: datetime):
    from .universe_history import UniverseHistoryStore
    try:
        store = UniverseHistoryStore(_universe_history_path())
        try:
            return store.membership(market, as_of)
        finally:
            store.close()
    except ValueError as exc:
        raise HTTPException(400, str(exc))



@app.get("/research/manifests/{manifest_sha256}")
def research_manifest(manifest_sha256: str):
    from .research_manifest import ResearchManifestStore
    path = os.environ.get("TRADINGDYOR_RESEARCH_MANIFEST_DB", ".tradingdyor/research_manifests.sqlite")
    store = ResearchManifestStore(path)
    try:
        result = store.get(manifest_sha256)
        if result is None:
            raise HTTPException(404, "research manifest not found")
        return result
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    finally:
        store.close()


@app.post("/research/sources/verify")
def verify_research_sources(payload: dict):
    from .source_verification import verify_sources
    try:
        return verify_sources(payload.get("sources", []))
    except ValueError as exc:
        raise HTTPException(400, str(exc))



@app.get("/research/source-reliability")
def research_source_reliability(limit: int = 100):
    from .source_reliability import SourceReliabilityStore
    path = os.environ.get("TRADINGDYOR_SOURCE_RELIABILITY_DB", ".tradingdyor/source_reliability.sqlite")
    store = SourceReliabilityStore(path)
    try:
        return store.summary(limit=limit)
    finally:
        store.close()


@app.post("/research/source-reliability/adjudications")
def record_source_reliability_adjudication(payload: dict):
    from .source_reliability import SourceReliabilityStore
    path = os.environ.get("TRADINGDYOR_SOURCE_RELIABILITY_DB", ".tradingdyor/source_reliability.sqlite")
    store = SourceReliabilityStore(path)
    try:
        return store.record(
            claim_id=payload.get("claim_id", ""),
            source_url=payload.get("source_url", ""),
            outcome=payload.get("outcome", ""),
            reviewer=payload.get("reviewer", ""),
            note=payload.get("note", ""),
        )
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    finally:
        store.close()


@app.get("/research/news/{ticker}/verify")
def verify_research_news_sources(ticker: str, timespan: str = "7d", limit: int = 5):
    from .source_verification import verify_sources
    symbol = ticker.strip().upper()
    selected_market = "INDIA" if symbol.endswith((".NS", ".BO")) else "US"
    try:
        news = fetch_company_news(symbol, timespan=timespan, limit=max(1, min(limit, 8)),
                                  market=selected_market)
        urls = [row.get("url") for row in news.get("articles", []) if row.get("url")][:8]
        verification = verify_sources(urls)
        return {"ticker": symbol, "news_status": news.get("status"),
                "article_count": len(urls), "verification": verification,
                "news": news}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/product/alerts/deliver")
def deliver_product_alerts(payload: dict):
    from .webhook_delivery import WebhookOutbox
    alerts = payload.get("alerts", [])
    if not isinstance(alerts, list):
        raise HTTPException(400, "alerts must be a list")
    path = os.environ.get("TRADINGDYOR_ALERT_OUTBOX_DB", ".tradingdyor/alert_outbox.sqlite")
    store = WebhookOutbox(path)
    try:
        queued = store.enqueue(alerts)
        result = store.deliver_due()
        return {"queued": queued, **result, "automated_trading": False}
    finally:
        store.close()
