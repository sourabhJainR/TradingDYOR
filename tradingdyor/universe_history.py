from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
from typing import Any


def _timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


class UniverseHistoryStore:
    """Append-only exchange membership snapshots; never invents pre-capture history."""

    def __init__(self, path: str | Path = ".tradingdyor/universe_history.sqlite"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, timeout=10)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA busy_timeout=5000")
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("""
            CREATE TABLE IF NOT EXISTS universe_snapshots(
                snapshot_id TEXT PRIMARY KEY, market TEXT NOT NULL,
                source_as_of TEXT, captured_at TEXT NOT NULL, status TEXT NOT NULL,
                source_urls_json TEXT NOT NULL, symbol_count INTEGER NOT NULL,
                symbols_json TEXT NOT NULL, manifest_sha256 TEXT NOT NULL,
                UNIQUE(market, manifest_sha256)
            )
        """)
        self.connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_universe_market_time ON universe_snapshots(market, source_as_of)"
        )
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    def record(self, market: str, universe: dict[str, Any], *, captured_at: datetime | None = None) -> dict[str, Any]:
        selected_market = str(market).strip().upper()
        if selected_market not in {"US", "INDIA"}:
            raise ValueError("market must be US or INDIA")
        if not isinstance(universe, dict) or not isinstance(universe.get("symbols"), list):
            raise ValueError("universe must contain a symbols list")
        symbols = []
        seen = set()
        for row in universe["symbols"]:
            if not isinstance(row, dict) or not isinstance(row.get("ticker"), str):
                continue
            ticker = row["ticker"].strip().upper()
            if ticker and ticker not in seen:
                seen.add(ticker)
                symbols.append({
                    "ticker": ticker,
                    "name": str(row.get("name") or ticker),
                    "exchange": str(row.get("exchange") or "UNKNOWN"),
                })
        if not symbols:
            raise ValueError("cannot archive an empty universe")
        symbols.sort(key=lambda item: item["ticker"])
        captured = captured_at or datetime.now(timezone.utc)
        captured = (captured.replace(tzinfo=timezone.utc) if captured.tzinfo is None
                    else captured.astimezone(timezone.utc))
        source_as_of = _timestamp(universe.get("fetched_at"))
        source_urls = sorted(set(
            url for url in universe.get("source_urls", [])
            if isinstance(url, str) and url.startswith("https://")
        ))
        status = str(universe.get("status") or "unknown")
        manifest = json.dumps({
            "market": selected_market, "source_as_of": source_as_of.isoformat() if source_as_of else None,
            "status": status, "source_urls": source_urls, "symbols": symbols,
        }, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        digest = hashlib.sha256(manifest.encode("utf-8")).hexdigest()
        snapshot_id = hashlib.sha256(f"{selected_market}|{digest}".encode()).hexdigest()
        self.connection.execute("""
            INSERT OR IGNORE INTO universe_snapshots(
                snapshot_id,market,source_as_of,captured_at,status,source_urls_json,
                symbol_count,symbols_json,manifest_sha256
            ) VALUES(?,?,?,?,?,?,?,?,?)
        """, (
            snapshot_id, selected_market, source_as_of.isoformat() if source_as_of else None,
            captured.isoformat(), status, json.dumps(source_urls), len(symbols),
            json.dumps(symbols, separators=(",", ":"), ensure_ascii=False), digest,
        ))
        self.connection.commit()
        return {
            "snapshot_id": snapshot_id, "market": selected_market,
            "source_as_of": source_as_of.isoformat() if source_as_of else None,
            "captured_at": captured.isoformat(), "status": status,
            "symbol_count": len(symbols), "manifest_sha256": digest,
        }

    def history(self, market: str, limit: int = 100) -> list[dict[str, Any]]:
        selected = str(market).strip().upper()
        if selected not in {"US", "INDIA"}:
            raise ValueError("market must be US or INDIA")
        bounded = max(1, min(int(limit), 500))
        rows = self.connection.execute(
            "SELECT * FROM universe_snapshots WHERE market=? ORDER BY captured_at DESC LIMIT ?",
            (selected, bounded),
        ).fetchall()
        return [{
            "snapshot_id": row["snapshot_id"], "market": row["market"],
            "source_as_of": row["source_as_of"], "captured_at": row["captured_at"],
            "status": row["status"], "source_urls": json.loads(row["source_urls_json"]),
            "symbol_count": row["symbol_count"], "manifest_sha256": row["manifest_sha256"],
        } for row in rows]

    def membership(self, market: str, as_of: datetime) -> dict[str, Any]:
        selected = str(market).strip().upper()
        if selected not in {"US", "INDIA"}:
            raise ValueError("market must be US or INDIA")
        cutoff = (as_of.replace(tzinfo=timezone.utc) if as_of.tzinfo is None
                   else as_of.astimezone(timezone.utc))
        row = self.connection.execute("""
            SELECT * FROM universe_snapshots
            WHERE market=? AND status='available' AND source_as_of IS NOT NULL AND source_as_of<=?
            ORDER BY source_as_of DESC, captured_at DESC LIMIT 1
        """, (selected, cutoff.isoformat())).fetchone()
        if row is None:
            return {"status": "unavailable", "reason": "no verified snapshot at or before requested time",
                    "market": selected, "as_of": cutoff.isoformat(), "tickers": []}
        return {
            "status": "available", "market": selected, "as_of": cutoff.isoformat(),
            "snapshot_id": row["snapshot_id"], "source_as_of": row["source_as_of"],
            "manifest_sha256": row["manifest_sha256"],
            "tickers": json.loads(row["symbols_json"]),
            "historical_coverage_starts_at": row["source_as_of"],
        }
