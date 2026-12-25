from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from urllib.parse import urlparse


_MULTI_SUFFIXES = {"co.uk", "org.uk", "gov.uk", "ac.uk", "com.au", "net.au",
                   "co.in", "firm.in", "net.in", "org.in", "com.sg", "co.jp",
                   "co.nz", "com.br"}


def registrable_domain(url: str) -> str:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().removeprefix("www.")
    labels = host.split(".")
    if len(labels) <= 2:
        return host
    suffix = ".".join(labels[-2:])
    return ".".join(labels[-3:]) if suffix in _MULTI_SUFFIXES else suffix


def _wilson(successes: int, total: int) -> tuple[float | None, float | None]:
    if total <= 0:
        return None, None
    z = 1.96
    p = successes / total
    denominator = 1 + z * z / total
    center = (p + z * z / (2 * total)) / denominator
    margin = z * ((p * (1 - p) / total + z * z / (4 * total * total)) ** 0.5) / denominator
    return max(0.0, center - margin), min(1.0, center + margin)


class SourceReliabilityStore:
    """Human-adjudicated source claim outcomes; never infers truth from market returns."""

    def __init__(self, path: str | Path = ".tradingdyor/source_reliability.sqlite"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(self.path, timeout=10)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA busy_timeout=5000")
        self.connection.execute("""
            CREATE TABLE IF NOT EXISTS adjudications(
                source_domain TEXT NOT NULL,
                claim_id TEXT NOT NULL,
                outcome TEXT NOT NULL,
                source_url TEXT NOT NULL,
                reviewer TEXT NOT NULL,
                note TEXT NOT NULL,
                adjudicated_at TEXT NOT NULL,
                PRIMARY KEY(source_domain, claim_id)
            )
        """)
        self.connection.commit()

    def close(self) -> None:
        self.connection.close()

    def record(self, *, claim_id: str, source_url: str, outcome: str,
               reviewer: str, note: str = "", adjudicated_at: datetime | None = None) -> dict:
        claim = str(claim_id).strip()
        reviewer_name = str(reviewer).strip()
        result = str(outcome).strip().lower()
        if not claim or len(claim) > 160:
            raise ValueError("claim_id must contain 1 to 160 characters")
        if result not in {"supported", "contradicted", "unresolved"}:
            raise ValueError("outcome must be supported, contradicted or unresolved")
        if not reviewer_name or len(reviewer_name) > 120:
            raise ValueError("reviewer must contain 1 to 120 characters")
        if not isinstance(note, str) or len(note) > 1000:
            raise ValueError("note must be a string of at most 1000 characters")
        parsed = urlparse(str(source_url))
        if parsed.scheme != "https" or not parsed.hostname or not parsed.path:
            raise ValueError("source_url must be an HTTPS article or filing URL")
        domain = registrable_domain(str(source_url))
        if not domain:
            raise ValueError("source_url must contain a valid publisher domain")
        timestamp = adjudicated_at or datetime.now(timezone.utc)
        if timestamp.tzinfo is None:
            raise ValueError("adjudicated_at must include a timezone")
        timestamp = timestamp.astimezone(timezone.utc).isoformat()
        cursor = self.connection.execute("""
            INSERT OR IGNORE INTO adjudications(
                source_domain,claim_id,outcome,source_url,reviewer,note,adjudicated_at
            ) VALUES(?,?,?,?,?,?,?)
        """, (domain, claim, result, str(source_url), reviewer_name, note, timestamp))
        self.connection.commit()
        return {"recorded": cursor.rowcount == 1, "source_domain": domain,
                "claim_id": claim, "outcome": result, "adjudicated_at": timestamp}

    def summary(self, *, limit: int = 100) -> dict:
        bounded = max(1, min(int(limit), 500))
        rows = self.connection.execute("""
            SELECT source_domain,
                   SUM(CASE WHEN outcome='supported' THEN 1 ELSE 0 END) AS supported,
                   SUM(CASE WHEN outcome='contradicted' THEN 1 ELSE 0 END) AS contradicted,
                   SUM(CASE WHEN outcome='unresolved' THEN 1 ELSE 0 END) AS unresolved,
                   COUNT(*) AS total
            FROM adjudications GROUP BY source_domain ORDER BY total DESC, source_domain LIMIT ?
        """, (bounded,)).fetchall()
        sources = []
        for row in rows:
            supported = int(row["supported"] or 0)
            contradicted = int(row["contradicted"] or 0)
            unresolved = int(row["unresolved"] or 0)
            resolved = supported + contradicted
            lower, upper = _wilson(supported, resolved)
            sources.append({
                "source_domain": row["source_domain"],
                "supported_claims": supported,
                "contradicted_claims": contradicted,
                "unresolved_claims": unresolved,
                "resolved_claims": resolved,
                "adjudications": int(row["total"]),
                "observed_support_rate": supported / resolved if resolved else None,
                "wilson_95_interval": [lower, upper],
                "status": "calibrated" if resolved >= 30 else "provisional",
                "uses_for_automatic_scoring": False,
            })
        return {
            "status": "available" if sources else "insufficient_evidence",
            "sources": sources,
            "total_adjudications": sum(row["adjudications"] for row in sources),
            "method": "human-adjudicated claim outcomes; unresolved claims excluded from support rate",
            "automatic_scoring": False,
        }
