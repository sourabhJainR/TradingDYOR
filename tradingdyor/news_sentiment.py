from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import re
from statistics import mean, pstdev
from typing import Any
from urllib.parse import urlparse
import xml.etree.ElementTree as ET

import requests

GDELT_DOC_API = "https://api.gdeltproject.org/api/v2/doc/doc"
GOOGLE_NEWS_RSS = "https://news.google.com/rss/search"
DEFAULT_TIMEOUT_SECONDS = 8.0
MAX_NEWS_RESPONSE_BYTES = 1_000_000
MIN_SENTIMENT_ARTICLES = 5
MIN_SENTIMENT_PUBLISHERS = 3

_EVENT_TERMS = {
    "earnings": ("earnings", "revenue", "profit", "guidance", "quarterly results"),
    "merger_acquisition": ("acquisition", "merger", "takeover", "buyout"),
    "legal_regulatory": ("lawsuit", "investigation", "regulator", "antitrust", "sec probe", "fine"),
    "product_contract": ("launch", "product", "contract", "order", "partnership", "customer"),
    "leadership": ("ceo", "cfo", "resigns", "appointed", "steps down"),
    "cybersecurity": ("cyberattack", "breach", "ransomware", "cybersecurity"),
    "capital_allocation": ("buyback", "dividend", "debt offering", "share sale"),
}


def _parse_seen_at(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    raw = value.strip()
    for fmt in ("%Y%m%dT%H%M%S%z", "%Y%m%dT%H%M%SZ"):
        try:
            parsed = datetime.strptime(raw, fmt)
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            return parsed.astimezone(timezone.utc).isoformat()
        except ValueError:
            continue
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    except ValueError:
        return None


def _parse_published_at(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = parsedate_to_datetime(value.strip())
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).isoformat()
    except (TypeError, ValueError, OverflowError):
        return None


def _event_type(title: str) -> str:
    normalized = title.casefold()
    for event_type, terms in _EVENT_TERMS.items():
        if any(term in normalized for term in terms):
            return event_type
    return "general"


def _story_key(title: str, url: str, published_at: str | None = None,
               seen_at: str | None = None) -> str:
    normalized_title = re.sub(r"[^a-z0-9]+", " ", title.casefold()).strip()
    source_time = published_at or seen_at
    source_day = str(source_time)[:10] if source_time else ""
    identity = (normalized_title + "|" + source_day) if normalized_title else url.strip().casefold()
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()


def _number(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed == parsed and abs(parsed) != float("inf") else None


def _domain(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def _sentiment(articles: list[dict[str, Any]]) -> dict[str, Any]:
    # Only GDELT tone is used. Google News RSS adds source diversity and publication
    # timestamps, but its headlines are not converted into a sentiment score.
    observations = [
        (article["tone"], article.get("publisher_domains") or [article.get("publisher", "")])
        for article in articles
        if article.get("tone") is not None
    ]
    publishers = {publisher for _, domains in observations for publisher in domains if publisher}
    if len(observations) < MIN_SENTIMENT_ARTICLES or len(publishers) < MIN_SENTIMENT_PUBLISHERS:
        return {
            "status": "unscored",
            "method": "GDELT article tone aggregate",
            "score": None,
            "sample_count": len(observations),
            "publisher_count": len(publishers),
            "dispersion": None,
            "publisher_tone_range": None,
            "publisher_disagreement": "unscored",
            "confidence": 0.0,
            "reason": "insufficient independent articles or publisher diversity",
        }
    tones = [tone for tone, _ in observations]
    publisher_tones: dict[str, list[float]] = {}
    for tone, domains in observations:
        for domain in domains:
            if domain:
                publisher_tones.setdefault(domain, []).append(tone)
    publisher_means = [mean(values) for values in publisher_tones.values()]
    publisher_tone_range = max(publisher_means) - min(publisher_means) if len(publisher_means) > 1 else None
    publisher_disagreement = (
        "high" if publisher_tone_range is not None and publisher_tone_range >= 10
        else "moderate" if publisher_tone_range is not None and publisher_tone_range >= 5
        else "low" if publisher_tone_range is not None
        else "unscored"
    )
    dispersion = pstdev(tones) if len(tones) > 1 else 0.0
    confidence = min(1.0, len(tones) / 15.0) * min(1.0, len(publishers) / 5.0)
    confidence *= max(0.0, 1.0 - min(1.0, dispersion / 40.0) * 0.5)
    return {
        "status": "scored",
        "method": "GDELT article tone aggregate; not analyst consensus",
        "score": round(mean(tones), 3),
        "sample_count": len(tones),
        "publisher_count": len(publishers),
        "dispersion": round(dispersion, 3),
        "publisher_tone_range": round(publisher_tone_range, 3) if publisher_tone_range is not None else None,
        "publisher_disagreement": publisher_disagreement,
        "confidence": round(confidence, 3),
        "reason": None,
    }


def _event_details(event_type: str) -> tuple[str, list[str], list[str]]:
    details = {
        "earnings": ("high", ["revenue_growth", "earnings_growth", "margins", "guidance"],
                     ["Reassess revenue growth, earnings and margin assumptions."]),
        "merger_acquisition": ("high", ["cash_flow", "debt_to_equity", "share_count", "valuation"],
                               ["Reassess financing, dilution, cash-flow and valuation assumptions."]),
        "legal_regulatory": ("high", ["revenue_growth", "margins", "cash_flow", "legal_liabilities"],
                             ["Reassess legal liabilities, operating restrictions and margin assumptions."]),
        "product_contract": ("medium", ["revenue_growth", "backlog", "margins"],
                             ["Reassess contract conversion, backlog and margin assumptions."]),
        "leadership": ("medium", ["strategy_execution", "capital_allocation"],
                       ["Reassess execution and capital-allocation assumptions."]),
        "cybersecurity": ("high", ["revenue_growth", "margins", "legal_liabilities"],
                          ["Reassess disruption, remediation cost and legal-liability assumptions."]),
        "capital_allocation": ("medium", ["cash_flow", "debt_to_equity", "share_count"],
                               ["Reassess cash-flow, debt and share-count assumptions."]),
        "general": ("unclassified", [], []),
    }
    return details.get(event_type, ("unclassified", [], []))


def _story(
    *,
    title: str,
    url: str,
    publisher: str,
    publisher_domain: str,
    provider: str,
    published_at: str | None = None,
    seen_at: str | None = None,
    tone: float | None = None,
    event_entity: str = "",
) -> dict[str, Any] | None:
    title = title.strip()[:500]
    url = url.strip()
    if not title or not url.startswith(("https://", "http://")):
        return None
    domain = publisher_domain.strip().lower().removeprefix("www.") or _domain(url)
    story_id = _story_key(title, url, published_at, seen_at)
    event_type = _event_type(title)
    severity, affected_metrics, thesis_impacts = _event_details(event_type)
    source_time = published_at or seen_at
    source_day = str(source_time)[:10] if source_time else "undated"
    group_identity = (f"{event_entity.strip().upper()}|{event_type}|{source_day}"
                     if event_entity and source_time else f"{event_type}|{story_id}")
    event_id = hashlib.sha256(group_identity.encode("utf-8")).hexdigest()[:24]
    content_hash = hashlib.sha256(title.casefold().encode("utf-8")).hexdigest()
    return {
        "story_id": story_id,
        "event_id": event_id,
        "event_entity": event_entity.strip().upper() or None,
        "title": title,
        "url": url,
        "publisher": publisher.strip() or domain,
        "publisher_domains": [domain] if domain else [],
        "source_urls": [url],
        "source_providers": [provider],
        "publish_time": published_at,
        "published_at": published_at,
        "seen_at": seen_at,
        "observed_at": seen_at,
        "available_at": published_at or seen_at,
        "retrieved_at": None,
        "content_hash": content_hash,
        "content_hash_scope": "headline_only",
        "extraction_version": "news-v2",
        "event_type": event_type,
        "severity": severity,
        "affected_metrics": affected_metrics,
        "thesis_impacts": thesis_impacts,
        "tone": tone,
        "duplicate_count": 1,
    }


def _merge_story(grouped: dict[str, dict[str, Any]], article: dict[str, Any]) -> None:
    current = grouped.get(article["story_id"])
    if current is None:
        grouped[article["story_id"]] = article
        return
    current["duplicate_count"] += 1
    for field in ("publisher_domains", "source_urls", "source_providers"):
        current[field] = sorted(set(current.get(field, [])) | set(article.get(field, [])))
    if not current.get("publish_time") and article.get("publish_time"):
        current["publish_time"] = article["publish_time"]
    if not current.get("published_at") and article.get("published_at"):
        current["published_at"] = article["published_at"]
    if not current.get("seen_at") and article.get("seen_at"):
        current["seen_at"] = article["seen_at"]
    if not current.get("observed_at") and article.get("observed_at"):
        current["observed_at"] = article["observed_at"]
    if not current.get("available_at") and article.get("available_at"):
        current["available_at"] = article["available_at"]
    if current.get("tone") is None and article.get("tone") is not None:
        current["tone"] = article["tone"]
    current["publisher_count"] = len(current["publisher_domains"])


def _fetch_gdelt(
    query: str, timespan: str, limit: int, timeout: float, session: Any,
    event_entity: str = "",
) -> dict[str, Any]:
    try:
        response = session.get(
            GDELT_DOC_API,
            params={
                "query": query, "mode": "ArtList", "format": "json",
                "sort": "HybridRel", "maxrecords": limit, "timespan": timespan,
            },
            timeout=timeout,
        )
        response.raise_for_status()
        raw_content = getattr(response, "content", None)
        if isinstance(raw_content, (bytes, bytearray)) and len(raw_content) > MAX_NEWS_RESPONSE_BYTES:
            raise ValueError("GDELT response exceeded the configured size limit")
        payload = response.json()
        raw_articles = payload.get("articles", []) if isinstance(payload, dict) else []
        if not isinstance(raw_articles, list):
            raise ValueError("GDELT response articles field is not a list")
        articles = []
        for raw in raw_articles:
            if not isinstance(raw, dict):
                continue
            title = str(raw.get("title") or "")
            url = str(raw.get("url") or "")
            domain = str(raw.get("domain") or raw.get("sourceCommonName") or _domain(url))
            article = _story(
                title=title, url=url, publisher=domain, publisher_domain=domain,
                provider="GDELT", seen_at=_parse_seen_at(raw.get("seendate")),
                tone=_number(raw.get("tone")), event_entity=event_entity,
            )
            if article:
                articles.append(article)
        return {"status": "available" if articles else "empty", "articles": articles, "error": None}
    except Exception as exc:
        return {"status": "unavailable", "articles": [], "error": type(exc).__name__}


def _fetch_google_news(
    query: str, market: str, limit: int, timeout: float, session: Any,
    event_entity: str = "",
) -> dict[str, Any]:
    locale = {"US": ("US", "US:en", "en-US"), "INDIA": ("IN", "IN:en", "en-IN")}[market]
    try:
        response = session.get(
            GOOGLE_NEWS_RSS,
            params={
                "q": query, "hl": locale[2], "gl": locale[0], "ceid": locale[1],
            },
            timeout=timeout,
        )
        response.raise_for_status()
        raw_content = getattr(response, "content", None)
        if isinstance(raw_content, (bytes, bytearray)) and len(raw_content) > MAX_NEWS_RESPONSE_BYTES:
            raise ValueError("Google News RSS response exceeded the configured size limit")
        if raw_content is None:
            raw_text = getattr(response, "text", "")
            raw_content = raw_text.encode("utf-8") if isinstance(raw_text, str) else b""
        root = ET.fromstring(raw_content)
        articles = []
        for item in root.findall(".//item")[:limit]:
            title = item.findtext("title") or ""
            url = item.findtext("link") or ""
            source = item.find("source")
            publisher = (source.text or "").strip() if source is not None else ""
            source_url = source.attrib.get("url", "") if source is not None else ""
            article = _story(
                title=title, url=url, publisher=publisher,
                publisher_domain=_domain(source_url) or _domain(url),
                provider="Google News RSS",
                published_at=_parse_published_at(item.findtext("pubDate")),
                event_entity=event_entity,
            )
            if article:
                articles.append(article)
        return {"status": "available" if articles else "empty", "articles": articles, "error": None}
    except Exception as exc:
        return {"status": "unavailable", "articles": [], "error": type(exc).__name__}


def fetch_company_news(
    ticker: str,
    company_name: str | None = None,
    *,
    timespan: str = "7d",
    limit: int = 25,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    market: str = "US",
    session: Any = requests,
    rss_session: Any = requests,
    include_gdelt: bool = True,
    include_google_news: bool = True,
) -> dict[str, Any]:
    """Fetch bounded multi-source company news with partial results and source times."""
    symbol = ticker.strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9.\-]{0,14}", symbol):
        raise ValueError("ticker must be a valid uppercase market symbol")
    if timespan not in {"1d", "3d", "7d", "14d", "30d"}:
        raise ValueError("timespan must be one of 1d, 3d, 7d, 14d, 30d")
    if market not in {"US", "INDIA"}:
        raise ValueError("market must be US or INDIA")
    if type(include_gdelt) is not bool or type(include_google_news) is not bool:
        raise ValueError("provider selection flags must be booleans")
    if not include_gdelt and not include_google_news:
        raise ValueError("at least one news provider must be enabled")
    bounded_limit = max(1, min(int(limit), 50))
    bounded_timeout = max(0.5, min(float(timeout), 8.0))
    company = " ".join((company_name or "").split())[:100]
    query = f'"{company}" OR "{symbol}"' if company else f'"{symbol}"'
    retrieved_at = datetime.now(timezone.utc).isoformat()

    with ThreadPoolExecutor(max_workers=int(include_gdelt) + int(include_google_news)) as pool:
        futures = {}
        if include_gdelt:
            futures["GDELT"] = pool.submit(
                _fetch_gdelt, query, timespan, bounded_limit, bounded_timeout, session, symbol,
            )
        if include_google_news:
            futures["Google News RSS"] = pool.submit(
                _fetch_google_news, query, market, bounded_limit, bounded_timeout, rss_session, symbol,
            )
        provider_results = {name: future.result() for name, future in futures.items()}

    grouped: dict[str, dict[str, Any]] = {}
    for result in provider_results.values():
        for article in result["articles"]:
            _merge_story(grouped, article)
    articles = sorted(
        grouped.values(),
        key=lambda item: (item.get("seen_at") or item.get("publish_time") or "", item.get("story_id") or ""),
        reverse=True,
    )[:bounded_limit]
    for article in articles:
        article["publisher_count"] = len(article["publisher_domains"])
        article["retrieved_at"] = retrieved_at

    statuses = [result["status"] for result in provider_results.values()]
    failed_count = statuses.count("unavailable")
    if failed_count == len(statuses):
        status = "unavailable"
    elif failed_count:
        status = "partial"
    elif articles:
        status = "available"
    else:
        status = "empty"

    event_groups: dict[str, list[dict[str, Any]]] = {}
    for article in articles:
        event_groups.setdefault(str(article.get("event_id") or article["story_id"]), []).append(article)
    grouped_events = [
        {
            "event_id": event_id,
            "event_entity": rows[0].get("event_entity"),
            "event_type": rows[0].get("event_type"),
            "severity": rows[0].get("severity"),
            "story_count": len(rows),
            "story_ids": sorted({str(row.get("story_id")) for row in rows}),
            "publisher_domains": sorted({domain for row in rows for domain in row.get("publisher_domains", [])}),
            "affected_metrics": sorted({metric for row in rows for metric in row.get("affected_metrics", [])}),
            "thesis_impacts": sorted({impact for row in rows for impact in row.get("thesis_impacts", [])}),
        }
        for event_id, rows in sorted(event_groups.items())
    ]

    return {
        "status": status,
        "event_groups": grouped_events,
        "providers": [
            {"name": name, "status": result["status"], "error_type": result["error"]}
            for name, result in provider_results.items()
        ],
        "ticker": symbol,
        "market": market,
        "query": query,
        "retrieved_at": retrieved_at,
        "timespan": timespan,
        "article_count": len(articles),
        "articles": articles,
        "sentiment": _sentiment(articles),
        "advisory_only": True,
    }
