# Research Product Workflows

## Separate outputs

TradingDYOR exposes two independent products:

- Investment assessment (POST /product/investment-assessment) uses a current price, explicit evidence coverage, a sourced bear/base/bull valuation, assumptions and a user-selected horizon. It does not read strategy scores, model confidence, hit rates or backtest returns. Missing valuation sources, stale prices or insufficient evidence force HOLD / insufficient evidence.
- Model performance (GET /product/performance) reports resolved episode count, directional accuracy, excess return, adverse movement, risk breaches and calibration. It never emits an investment recommendation.

Scenario values are assumptions supplied with source URLs; TradingDYOR does not invent analyst consensus, earnings estimates or target prices. A URL is provenance, not proof that a source is correct. The caller remains responsible for validating the source and its assumptions.

## Persistent workflows

The SQLite product store supports saved watchlists, saved screener filters, alert rules, dated brief snapshots, comparisons and JSON report export. Configure TRADINGDYOR_PRODUCT_DB to point at a persistent deployment volume. Alert evaluation reports missing metrics separately and does not place trades or send orders.

Endpoints:
- GET/POST/DELETE /product/watchlists
- GET/POST/DELETE /product/screeners
- GET/POST /product/alerts; POST /product/alerts/evaluate
- POST /product/compare; GET /product/compare/saved?tickers=...
- GET /product/performance
- POST /product/investment-assessment
- GET /product/export/{ticker}

## Limits

The current product store is single-process SQLite suitable for a single-user deployment volume. It is not a multi-tenant service or a distributed notification system. Alerts are evaluated when requested; scheduled delivery and multi-user identity/authorization are not included. Comparisons preserve the per-company evidence and do not create a composite ranking. Model performance is descriptive and is not evidence of investment suitability or future returns.
