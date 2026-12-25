# Research Product Workflows

## Separate outputs

TradingDYOR exposes two independent products:

- Investment assessment (POST /product/investment-assessment) uses a current price, explicit evidence coverage, a sourced bear/base/bull valuation, assumptions and a user-selected horizon. It does not read strategy scores, model confidence, hit rates or backtest returns. Missing valuation sources, stale prices or insufficient evidence force HOLD / insufficient evidence.
- Model performance (GET /product/performance) reports resolved episode count, directional accuracy, excess return, adverse movement, risk breaches and calibration. It never emits an investment recommendation.

Scenario values are supplied with explicit assumptions and at least two distinct HTTPS source domains with accessible article content and distinct content hashes. An actionable BUY/SELL assessment also requires a price no older than seven days, evidence coverage of at least 65%, and documented risks, catalysts and thesis-invalidation conditions. The current transparent rules are BUY when base-case upside is at least 20% and bear-case downside is better than -35%; SELL when base-case downside is at least 15%; otherwise HOLD. These are initial product rules, not calibrated investment thresholds. Incomplete inputs return HOLD / insufficient evidence. Scenario values are not generated from analyst consensus; TradingDYOR does not invent earnings estimates or target prices. A URL is provenance, not proof that a source is correct. The caller remains responsible for validating the source and its assumptions.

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

The current product store is single-process SQLite suitable for a single-user deployment volume. It is not a multi-tenant service or a distributed notification system. Watchlists, saved screeners and alerts are included in each autonomous cycle; alert triggers are emitted in the report, not sent as email/SMS/push notifications. Comparisons preserve the per-company evidence and do not create a composite ranking. Model performance is descriptive and is not evidence of investment suitability or future returns.

News provenance includes a SHA-256 digest of the headline text, not the full publisher article body, because the adapter does not fetch full article content. Sentiment disagreement is calculated across publisher-level GDELT tone aggregates; thin samples remain unscored. Source outcome statistics are historical associations with observed returns, not causal source-reliability claims.

Outcome calibration is segmented by strategy, source, capability, market, sector, native-currency market-cap bucket and evaluation horizon. Segments with small samples remain low-confidence. These metrics do not alter the independent scenario-based investment assessment.


## Autonomous deployment and durable state

For a single-user local deployment, Docker Compose keeps the API, point-in-time evidence, watchlists, screeners, alerts, snapshots, outcomes and learning policy on one named persistent volume:

- Start the application with docker compose up -d --build.
- Open http://127.0.0.1:8000.
- Run a research cycle with docker compose --profile scheduled run --rm research.
- Schedule that command with the host scheduler (cron or Windows Task Scheduler) to keep the same named volume across runs. The JSON cycle report is written to the host ./artifacts directory.

The GitHub Actions schedule is an execution and evidence-artifact path. GitHub-hosted runners are ephemeral; uploaded artifacts are retained for 30 days and are not automatically restored into the next scheduled run. Do not treat that workflow alone as durable stateful learning. Use the persistent-volume deployment or connect a durable state service before relying on autonomous watchlist/alert continuity.

The Compose port is bound to localhost. The API has no multi-user authentication layer; do not expose it to the public internet or an untrusted network. No brokerage credentials or order execution are supported.


## Evidence, reliability and reproducibility additions
- Each one-page brief now returns a content-addressed research data manifest. The immutable manifest includes the market metrics, provider states, dated source claims and news identities/content digests used for that run. Retrieve the saved input payload with GET /research/manifests/{manifest_sha256}. Repeated inputs produce the same digest; retrieval timestamps are not substituted for source availability.
- Research graph claims with source URLs and explicit availability/publication/observation timestamps are written to the point-in-time evidence store. Claims with retrieval time only remain ineligible.
- Same-tier unresolved conflicts are surfaced in claim reconciliation and force the research-model signal to HOLD.
- Source reliability uses explicit human adjudications of claim outcomes. It exposes sample size and Wilson confidence intervals, remains provisional below 30 resolved claims and is not automatically fed into investment scoring.
- Walk-forward backtests use a 252-session training window and 21-session non-overlapping test windows by default, a next-session-close entry, benchmark-relative results and round-trip transaction-cost assumptions. The default benchmark is the S&P 500 for US tickers, NIFTY 50 for NSE tickers and SENSEX for BSE tickers. A sample below 30 windows remains insufficient and never claims predictive skill.
- Provider latency and evidence counts are reported per capability. Provider billing costs are explicitly marked not metered because the current public data adapters do not expose billing usage.

- News stories now have a date-aware story identity and a separate company/event-type/day group identity. Syndicated copies of the same dated headline merge into one story; different headlines remain separate story records even when they belong to the same event group. The content-addressed manifest records both story and event IDs.

- Each research capability runs behind a shared provider guard: per-capability concurrency, configurable minimum request spacing, a rolling failure window and an open/half-open circuit breaker. Defaults are one concurrent call per capability, one-second minimum spacing, three failures in 60 seconds and a 30-second cooldown. These are client-side safety defaults, not claims about vendor-published rate limits; tune them to each provider's current terms and quotas.
