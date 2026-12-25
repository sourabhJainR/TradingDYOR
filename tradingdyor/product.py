from __future__ import annotations

from datetime import datetime, timezone
import json
import math
import os
from contextlib import contextmanager
from pathlib import Path
import sqlite3
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _db_path() -> Path:
    return Path(os.environ.get("TRADINGDYOR_PRODUCT_DB", ".tradingdyor/product.sqlite"))


class ProductStore:
    """Small durable store for user-owned research workflows; never stores broker credentials."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path else _db_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connection() as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS watchlists(
                    name TEXT PRIMARY KEY, tickers_json TEXT NOT NULL,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS screeners(
                    name TEXT PRIMARY KEY, market TEXT NOT NULL,
                    filters_json TEXT NOT NULL, created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS alerts(
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                    ticker TEXT NOT NULL, metric TEXT NOT NULL, operator TEXT NOT NULL,
                    threshold REAL NOT NULL, enabled INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL, last_triggered_at TEXT
                );
                CREATE TABLE IF NOT EXISTS snapshots(
                    ticker TEXT NOT NULL, as_of TEXT NOT NULL, payload_json TEXT NOT NULL,
                    PRIMARY KEY(ticker, as_of)
                );
            """)

    def _connect(self):
        con = sqlite3.connect(self.path, timeout=10)
        con.row_factory = sqlite3.Row
        return con

    @contextmanager
    def _connection(self):
        con = self._connect()
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback()
            raise
        finally:
            con.close()

    @staticmethod
    def _tickers(values: Any) -> list[str]:
        if not isinstance(values, list) or not values:
            raise ValueError("tickers must be a non-empty list")
        result = []
        for item in values:
            if not isinstance(item, str):
                raise ValueError("each ticker must be a string")
            symbol = item.strip().upper()
            if not symbol or len(symbol) > 15 or not symbol[0].isalnum() or any(
                ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789.-" for ch in symbol
            ):
                raise ValueError(f"invalid ticker: {item}")
            if symbol not in result:
                result.append(symbol)
        if len(result) > 200:
            raise ValueError("a watchlist may contain at most 200 tickers")
        return result

    def list_watchlists(self) -> list[dict[str, Any]]:
        with self._connection() as con:
            rows = con.execute("SELECT * FROM watchlists ORDER BY name").fetchall()
        return [{"name": r["name"], "tickers": json.loads(r["tickers_json"]),
                 "created_at": r["created_at"], "updated_at": r["updated_at"]} for r in rows]

    def save_watchlist(self, name: str, tickers: Any) -> dict[str, Any]:
        if not isinstance(name, str):
            raise ValueError("watchlist name must be a string")
        name = name.strip()
        if not name or len(name) > 80:
            raise ValueError("watchlist name must contain 1 to 80 characters")
        symbols = self._tickers(tickers)
        now = _now()
        with self._connection() as con:
            con.execute("""INSERT INTO watchlists VALUES(?,?,?,?)
                ON CONFLICT(name) DO UPDATE SET tickers_json=excluded.tickers_json,
                updated_at=excluded.updated_at""", (name, json.dumps(symbols), now, now))
        return {"name": name, "tickers": symbols, "updated_at": now}

    def delete_watchlist(self, name: str) -> bool:
        with self._connection() as con:
            cur = con.execute("DELETE FROM watchlists WHERE name=?", (name,))
        return cur.rowcount > 0

    def list_screeners(self) -> list[dict[str, Any]]:
        with self._connection() as con:
            rows = con.execute("SELECT * FROM screeners ORDER BY name").fetchall()
        return [{"name": r["name"], "market": r["market"],
                 "filters": json.loads(r["filters_json"]),
                 "created_at": r["created_at"], "updated_at": r["updated_at"]} for r in rows]

    def save_screener(self, name: str, market: str, filters: Any) -> dict[str, Any]:
        if not isinstance(name, str) or not isinstance(market, str):
            raise ValueError("screener name and market must be strings")
        name = name.strip()
        market = market.strip().upper()
        if not name or len(name) > 80:
            raise ValueError("screener name must contain 1 to 80 characters")
        if market not in {"US", "INDIA"}:
            raise ValueError("market must be US or INDIA")
        if not isinstance(filters, dict):
            raise ValueError("filters must be an object")
        allowed = {"sector", "industry", "min_market_cap", "max_pe", "max_ps", "max_ev_to_ebitda",
                   "min_profit_margin", "min_operating_margin", "min_free_cash_flow", "min_revenue_growth",
                   "min_earnings_growth", "min_roe", "max_debt_to_equity",
                   "min_momentum_12m", "max_volatility_90d", "min_dividend_yield",
                   "min_average_volume"}
        unknown = set(filters) - allowed
        if unknown:
            raise ValueError(f"unsupported screener filters: {', '.join(sorted(unknown))}")
        for key, value in filters.items():
            if key in {"sector", "industry"}:
                if not isinstance(value, str) or len(value) > 80:
                    raise ValueError(f"{key} must be a string of at most 80 characters")
            elif (isinstance(value, bool) or not isinstance(value, (int, float))
                  or not math.isfinite(float(value))):
                raise ValueError(f"{key} must be a finite number")
        now = _now()
        with self._connection() as con:
            con.execute("""INSERT INTO screeners VALUES(?,?,?,?,?)
                ON CONFLICT(name) DO UPDATE SET market=excluded.market,
                filters_json=excluded.filters_json, updated_at=excluded.updated_at""",
                (name, market, json.dumps(filters, sort_keys=True), now, now))
        return {"name": name, "market": market, "filters": filters, "updated_at": now}

    def get_screener(self, name: str) -> dict[str, Any] | None:
        with self._connection() as con:
            row = con.execute("SELECT * FROM screeners WHERE name=?", (name,)).fetchone()
        if row is None:
            return None
        return {"name": row["name"], "market": row["market"],
                "filters": json.loads(row["filters_json"]),
                "created_at": row["created_at"], "updated_at": row["updated_at"]}

    def delete_screener(self, name: str) -> bool:
        with self._connection() as con:
            cur = con.execute("DELETE FROM screeners WHERE name=?", (name,))
        return cur.rowcount > 0

    def add_alert(self, name: str, ticker: str, metric: str, operator: str, threshold: float) -> dict[str, Any]:
        symbol = self._tickers([ticker])[0]
        allowed_metrics = {"price", "market_cap", "pe", "revenue_growth", "earnings_growth",
                           "roe", "debt_to_equity", "momentum_12m", "volatility_90d",
                           "dividend_yield", "evidence_coverage"}
        if not isinstance(metric, str) or metric not in allowed_metrics:
            raise ValueError("unsupported alert metric")
        if not isinstance(operator, str) or operator not in {"gt", "gte", "lt", "lte", "eq"}:
            raise ValueError("operator must be gt, gte, lt, lte or eq")
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) or not math.isfinite(float(threshold)):
            raise ValueError("threshold must be a finite number")
        if not isinstance(name, str):
            raise ValueError("alert name must be a string")
        label = name.strip()
        if not label or len(label) > 80:
            raise ValueError("alert name must contain 1 to 80 characters")
        with self._connection() as con:
            cur = con.execute("""INSERT INTO alerts(name,ticker,metric,operator,threshold,created_at)
                VALUES(?,?,?,?,?,?)""", (label, symbol, metric, operator, float(threshold), _now()))
            alert_id = cur.lastrowid
        return {"id": alert_id, "name": label, "ticker": symbol, "metric": metric,
                "operator": operator, "threshold": float(threshold), "enabled": True}

    def list_alerts(self) -> list[dict[str, Any]]:
        with self._connection() as con:
            rows = con.execute("SELECT * FROM alerts ORDER BY id").fetchall()
        return [dict(r) | {"enabled": bool(r["enabled"])} for r in rows]

    def set_alert_enabled(self, alert_id: int, enabled: bool) -> bool:
        with self._connection() as con:
            cur = con.execute("UPDATE alerts SET enabled=? WHERE id=?",
                              (int(bool(enabled)), int(alert_id)))
        return cur.rowcount > 0

    def delete_alert(self, alert_id: int) -> bool:
        with self._connection() as con:
            cur = con.execute("DELETE FROM alerts WHERE id=?", (int(alert_id),))
        return cur.rowcount > 0

    def evaluate_alerts(self, snapshots: dict[str, dict[str, Any]]) -> dict[str, Any]:
        if not isinstance(snapshots, dict):
            raise ValueError("snapshots must be an object keyed by ticker")
        operators = {"gt": lambda a,b:a>b, "gte":lambda a,b:a>=b,
                     "lt":lambda a,b:a<b, "lte":lambda a,b:a<=b,
                     "eq":lambda a,b:a==b}
        triggered, unavailable = [], []
        with self._connection() as con:
            rows = con.execute("SELECT * FROM alerts WHERE enabled=1 ORDER BY id").fetchall()
            for row in rows:
                snapshot = snapshots.get(row["ticker"])
                value = snapshot.get(row["metric"]) if isinstance(snapshot, dict) else None
                if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
                    unavailable.append({"id": row["id"], "ticker": row["ticker"],
                                        "metric": row["metric"], "status": "missing"})
                    continue
                if operators[row["operator"]](float(value), row["threshold"]):
                    triggered.append({"id": row["id"], "name": row["name"],
                        "ticker": row["ticker"], "metric": row["metric"],
                        "observed_value": value, "operator": row["operator"],
                        "threshold": row["threshold"], "status": "triggered"})
                    con.execute("UPDATE alerts SET last_triggered_at=? WHERE id=?",
                                (_now(), row["id"]))
        return {"triggered": triggered, "unavailable": unavailable,
                "evaluated_count": len(rows), "automated_trading": False}

    def save_snapshot(self, ticker: str, payload: dict[str, Any]) -> dict[str, Any]:
        symbol = self._tickers([ticker])[0]
        if not isinstance(payload, dict):
            raise ValueError("snapshot payload must be an object")
        company = payload.get("company")
        company_as_of = company.get("as_of") if isinstance(company, dict) else None
        as_of = payload.get("as_of") or company_as_of or _now()
        if not isinstance(as_of, str):
            if not hasattr(as_of, "isoformat"):
                raise ValueError("snapshot as_of must be an ISO timestamp")
            as_of = as_of.isoformat()
        try:
            parsed_as_of = datetime.fromisoformat(as_of.replace("Z", "+00:00"))
            if parsed_as_of.tzinfo is None:
                raise ValueError("snapshot as_of must include a timezone")
            as_of = parsed_as_of.astimezone(timezone.utc).isoformat()
        except ValueError as exc:
            raise ValueError("snapshot as_of must be a timezone-aware ISO timestamp") from exc
        with self._connection() as con:
            con.execute("INSERT OR IGNORE INTO snapshots VALUES(?,?,?)",
                        (symbol, as_of, json.dumps(payload, sort_keys=True, default=str)))
        return {"ticker": symbol, "as_of": as_of, "stored": True}

    def compare_snapshots(self, tickers: Any) -> dict[str, Any]:
        symbols = self._tickers(tickers)
        with self._connection() as con:
            rows = con.execute(
                "SELECT s.* FROM snapshots s JOIN (SELECT ticker,MAX(as_of) AS latest FROM snapshots GROUP BY ticker) x ON s.ticker=x.ticker AND s.as_of=x.latest WHERE s.ticker IN (" + ",".join("?" for _ in symbols) + ")",
                symbols,
            ).fetchall()
        by_ticker = {r["ticker"]: json.loads(r["payload_json"]) for r in rows}
        return {"tickers": symbols, "snapshots": by_ticker,
                "missing": [x for x in symbols if x not in by_ticker],
                "investment_view_not_inferred": True}
