from __future__ import annotations

from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any


def _json_safe(value: Any) -> Any:
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else None
    if value is None or isinstance(value, (str, int, bool)):
        return value
    return str(value)


def build_research_manifest(ticker: str, snapshot: dict[str, Any],
                            nodes: dict[str, Any], news: dict[str, Any]) -> dict[str, Any]:
    """Create a stable, content-addressed record of the source inputs used by a brief."""
    metric_keys = (
        "price", "currency", "market_cap", "average_volume", "dividend_yield",
        "pe", "ps", "ev_to_ebitda", "revenue_growth", "earnings_growth",
        "roe", "profit_margin", "operating_margin", "debt_to_equity",
        "free_cash_flow", "momentum_12m", "volatility_90d", "sector", "industry",
        "price_as_of", "retrieved_at",
    )
    metrics = {key: _json_safe(snapshot.get(key)) for key in metric_keys if snapshot.get(key) is not None}
    claims = []
    provider_states = []
    for node_name, node in sorted(nodes.items()):
        if not isinstance(node, dict):
            continue
        provider_states.append({
            "node": node_name,
            "status": node.get("status"),
        })
        result = node.get("result")
        raw_claims = result.get("claims", []) if isinstance(result, dict) else []
        for claim in raw_claims if isinstance(raw_claims, list) else []:
            if not isinstance(claim, dict):
                continue
            claims.append({
                "claim": str(claim.get("claim") or ""),
                "value": str(claim.get("value") or ""),
                "source": str(claim.get("source") or ""),
                "url": str(claim.get("url") or ""),
                "available_at": _json_safe(claim.get("available_at")),
                "published_at": _json_safe(claim.get("published_at")),
                "observed_at": _json_safe(claim.get("observed_at")),
                "content_digest": claim.get("content_digest"),
                "extraction_version": claim.get("extraction_version"),
            })
    unique_claims = {json.dumps(row, sort_keys=True, separators=(",", ":"), ensure_ascii=False): row for row in claims}
    claims = list(unique_claims.values())
    claims.sort(key=lambda row: (
        row["claim"], row["value"], row["source"], row["url"],
        str(row["available_at"]), str(row["published_at"]), str(row["observed_at"]),
    ))
    articles_by_story: dict[str, dict[str, Any]] = {}
    for article in news.get("articles", []) if isinstance(news, dict) else []:
        if not isinstance(article, dict):
            continue
        story_id = str(article.get("story_id") or article.get("url") or article.get("title") or "")
        row = {
            "story_id": story_id,
            "event_id": article.get("event_id"),
            "event_type": article.get("event_type"),
            "title": article.get("title"),
            "published_at": _json_safe(article.get("published_at") or article.get("publish_time")),
            "observed_at": _json_safe(article.get("observed_at") or article.get("seen_at")),
            "content_hash": article.get("content_hash"),
            "source_providers": sorted(set(article.get("source_providers") or [])),
            "publisher_domains": sorted(set(article.get("publisher_domains") or [])),
            "source_urls": sorted(set(article.get("source_urls", [article.get("url")]) or [])),
            "retrieved_at": _json_safe(article.get("retrieved_at")),
            "extraction_version": article.get("extraction_version"),
        }
        current = articles_by_story.get(story_id)
        if current is None:
            articles_by_story[story_id] = row
        else:
            for key in ("source_providers", "publisher_domains", "source_urls"):
                current[key] = sorted(set(current.get(key, [])) | set(row.get(key, [])))
            for key in ("title", "event_id", "event_type", "published_at", "observed_at", "content_hash", "retrieved_at", "extraction_version"):
                candidates = [value for value in (current.get(key), row.get(key)) if value is not None]
                current[key] = min(candidates, key=str) if candidates else None
    articles = sorted(articles_by_story.values(), key=lambda row: (str(row["story_id"]), str(row["event_id"])))
    payload = {
        "schema_version": 1,
        "ticker": ticker.strip().upper(),
        "market_data_provider": "Yahoo Finance via yfinance",
        "metrics": metrics,
        "provider_states": provider_states,
        "claims": claims,
        "news_articles": articles,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return {"manifest_sha256": digest, "payload": payload,
            "evidence_count": len(claims) + len(articles),
            "provider_count": len(provider_states)}


class ResearchManifestStore:
    """Persistent immutable store for content-addressed research input manifests."""

    def __init__(self, path: str | Path = ".tradingdyor/research_manifests.sqlite"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, timeout=10)
        self.connection.execute("PRAGMA busy_timeout=5000")
        self.connection.execute("""
            CREATE TABLE IF NOT EXISTS manifests(
                manifest_sha256 TEXT PRIMARY KEY,
                payload_json TEXT NOT NULL,
                recorded_at TEXT NOT NULL
            )
        """)
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    def record(self, manifest: dict[str, Any]) -> dict[str, Any]:
        digest = manifest.get("manifest_sha256")
        payload = manifest.get("payload")
        if not isinstance(digest, str) or len(digest) != 64 or not isinstance(payload, dict):
            raise ValueError("manifest must contain a SHA-256 digest and payload")
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        actual = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        if actual != digest:
            raise ValueError("manifest digest does not match payload")
        recorded_at = datetime.now(timezone.utc).isoformat()
        cursor = self.connection.execute(
            "INSERT OR IGNORE INTO manifests(manifest_sha256,payload_json,recorded_at) VALUES(?,?,?)",
            (digest, canonical, recorded_at),
        )
        self.connection.commit()
        return {"manifest_sha256": digest, "recorded_at": recorded_at,
                "created": cursor.rowcount == 1}

    def get(self, digest: str) -> dict[str, Any] | None:
        if not isinstance(digest, str) or len(digest) != 64 or any(ch not in "0123456789abcdef" for ch in digest.lower()):
            raise ValueError("manifest_sha256 must be a 64-character hexadecimal digest")
        row = self.connection.execute(
            "SELECT payload_json,recorded_at FROM manifests WHERE manifest_sha256=?",
            (digest.lower(),),
        ).fetchone()
        if row is None:
            return None
        payload = json.loads(row[0])
        actual = hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        if actual != digest.lower():
            raise ValueError("stored manifest failed integrity verification")
        return {"manifest_sha256": digest.lower(), "recorded_at": row[1], "payload": payload}
