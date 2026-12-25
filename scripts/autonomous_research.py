from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from tradingdyor.autonomous import run_cycle
from tradingdyor.api import outcomes, policy
from tradingdyor.outcome_learning import evaluate_episode
from tradingdyor.investment_view import summarize_model_performance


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
    evaluated, evaluation_errors = [], []
    pending_before = outcomes.pending()
    for episode in pending_before[:12]:
        try:
            outcome = evaluate_episode(episode)
            outcomes.record_outcome(outcome)
            policy.learn_outcome(outcome, episode)
            evaluated.append(episode.id)
        except Exception as exc:
            evaluation_errors.append({"episode_id": episode.id, "error_type": type(exc).__name__})
    if evaluated:
        policy.save()
    pending_remaining = len(outcomes.pending())
    if (evaluation_errors or pending_remaining) and report["status"] == "available":
        report["status"] = "partial"
    report["outcome_evaluation"] = {
        "pending_before": len(pending_before),
        "pending_remaining": pending_remaining,
        "evaluated_count": len(evaluated),
        "evaluated_episode_ids": evaluated,
        "failed_count": len(evaluation_errors),
        "failures": evaluation_errors,
        "status": "partial" if evaluation_errors else "complete",
    }
    report["model_performance"] = summarize_model_performance(outcomes.outcomes)
    report["calibration"] = outcomes.calibration_stats()
    report["investment_assessment"] = None
    report["separation"] = {
        "investment_assessment_is_separate": True,
        "model_performance_is_not_an_investment_recommendation": True,
    }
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
