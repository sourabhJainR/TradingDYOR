from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

from tradingdyor.autonomous import run_cycle


def _json_default(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return str(value)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run a bounded autonomous TradingDYOR research cycle.")
    parser.add_argument("--markets", default="US,INDIA", help="Comma-separated supported markets.")
    parser.add_argument("--max-candidates", type=int, default=24)
    parser.add_argument("--brief-limit", type=int, default=4)
    parser.add_argument("--output", default="artifacts/autonomous-research.json")
    args = parser.parse_args(argv)

    markets = [item.strip().upper() for item in args.markets.split(",") if item.strip()]
    report = run_cycle(markets, max_candidates=args.max_candidates, brief_limit=args.brief_limit)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2, sort_keys=True, default=_json_default) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "markets": {row["market"]: row["status"] for row in report["markets"]},
        "output": str(output),
        "revision": report["revision"],
    }, sort_keys=True))
    return 1 if report["status"] == "unavailable" else 0


if __name__ == "__main__":
    raise SystemExit(main())
