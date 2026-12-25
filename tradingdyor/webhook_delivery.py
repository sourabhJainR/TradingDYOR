from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import ipaddress
import json
import os
from pathlib import Path
import socket
import sqlite3
from typing import Any
from urllib.parse import urlparse

import requests


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _validate_endpoint(url: str) -> bool:
    try:
        parsed = urlparse(url)
    except ValueError:
        return False
    if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
        return False
    host = parsed.hostname
    try:
        address = ipaddress.ip_address(host)
        return address.is_global
    except ValueError:
        if host.lower() in {"localhost", "localhost.localdomain"}:
            return False
    try:
        records = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        addresses = {record[4][0].split("%", 1)[0] for record in records}
        return bool(addresses) and all(ipaddress.ip_address(value).is_global for value in addresses)
    except OSError:
        return False


class WebhookOutbox:
    """Durable, idempotent alert webhook delivery with bounded retries and HMAC signatures."""

    def __init__(self, path: str | Path = ".tradingdyor/alert_outbox.sqlite"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA busy_timeout=5000")
        self.db.execute("""
            CREATE TABLE IF NOT EXISTS deliveries(
                event_id TEXT PRIMARY KEY, payload_json TEXT NOT NULL,
                status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0,
                next_attempt_at TEXT NOT NULL, last_error TEXT,
                created_at TEXT NOT NULL, delivered_at TEXT
            )
        """)
        self.db.commit()

    def close(self) -> None:
        self.db.close()

    def enqueue(self, alerts: list[dict[str, Any]]) -> int:
        inserted = 0
        now = _utc_now().isoformat()
        for alert in alerts:
            if not isinstance(alert, dict):
                continue
            canonical = json.dumps(alert, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
            event_id = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
            cur = self.db.execute("""
                INSERT OR IGNORE INTO deliveries(
                    event_id,payload_json,status,attempts,next_attempt_at,created_at
                ) VALUES(?,?,'pending',0,?,?)
            """, (event_id, canonical, now, now))
            inserted += int(cur.rowcount == 1)
        self.db.commit()
        return inserted

    def deliver_due(
        self, *, endpoint: str | None = None, secret: str | None = None,
        session: Any = requests, now: datetime | None = None, limit: int = 20,
    ) -> dict[str, Any]:
        url = endpoint if endpoint is not None else os.environ.get("TRADINGDYOR_ALERT_WEBHOOK_URL", "")
        key = secret if secret is not None else os.environ.get("TRADINGDYOR_ALERT_WEBHOOK_SECRET", "")
        if not url or not key:
            return {"status": "disabled", "reason": "webhook URL and signing secret are required",
                    "delivered": 0, "pending": self.pending_count()}
        if not _validate_endpoint(url):
            return {"status": "rejected", "reason": "webhook endpoint must resolve to a public HTTPS host",
                    "delivered": 0, "pending": self.pending_count()}
        current = (now or _utc_now()).astimezone(timezone.utc)
        rows = self.db.execute("""
            SELECT * FROM deliveries WHERE status='pending' AND next_attempt_at<=?
            ORDER BY created_at LIMIT ?
        """, (current.isoformat(), max(1, min(int(limit), 20)))).fetchall()
        delivered = failed = 0
        for row in rows:
            body = row["payload_json"].encode("utf-8")
            signature = hmac.new(key.encode("utf-8"), body, hashlib.sha256).hexdigest()
            try:
                response = session.post(
                    url, data=body, timeout=(2.0, 5.0), allow_redirects=False,
                    headers={"Content-Type": "application/json", "X-TradingDYOR-Event-ID": row["event_id"],
                             "X-TradingDYOR-Signature": f"sha256={signature}"},
                )
                status_code = int(getattr(response, "status_code", 200))
                if not 200 <= status_code < 300:
                    raise ValueError(f"webhook returned HTTP {status_code}")
                response.raise_for_status()
                self.db.execute("""
                    UPDATE deliveries SET status='delivered', attempts=attempts+1,
                    delivered_at=?, last_error=NULL WHERE event_id=?
                """, (current.isoformat(), row["event_id"]))
                delivered += 1
            except Exception as exc:
                attempts = int(row["attempts"]) + 1
                status = "failed" if attempts >= 5 else "pending"
                delay = min(3600, 30 * (2 ** min(attempts - 1, 7)))
                self.db.execute("""
                    UPDATE deliveries SET status=?, attempts=?, next_attempt_at=?, last_error=?
                    WHERE event_id=?
                """, (status, attempts, (current + timedelta(seconds=delay)).isoformat(),
                      type(exc).__name__, row["event_id"]))
                failed += 1
        self.db.commit()
        return {"status": "available" if failed == 0 else "partial",
                "delivered": delivered, "failed_this_attempt": failed,
                "pending": self.pending_count(), "automated_trading": False}

    def pending_count(self) -> int:
        row = self.db.execute("SELECT COUNT(*) AS n FROM deliveries WHERE status='pending'").fetchone()
        return int(row["n"])
