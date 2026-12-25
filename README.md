# TradingDYOR

Evidence-first, continuously evaluated equity research and decision-support platform.

It combines:
- 50 public research sources and filings
- browser collection through Experts.js + Playwright
- structured evidence with source URL, timestamp, excerpt and confidence
- market, financial, macro, ownership, insider, catalyst and risk features
- multi-strategy backtesting
- an adaptive Decision Fabric that learns routing, verification depth, retry policy and research-branch selection
- an interactive Streamlit dashboard
- monthly reassessment rather than static recommendations

Python owns data, scoring, backtesting and APIs. Node.js + Experts.js + Playwright owns browser research and specialist-agent orchestration.

Pipeline:
`sources -> browser/API collection -> evidence ledger -> features -> strategy ensemble -> backtest -> Decision Fabric -> evidence report -> UI`

The system separates observed facts from model interpretation. A recommendation is gated by evidence freshness and coverage.

## Run

```bash
python -m venv .venv
# Windows: .venv\\Scripts\\activate
# Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
uvicorn tradingdyor.api:app --reload
```

```bash
cd agents
npm install
npx playwright install chromium
node src/runner.js --url https://www.berkshirehathaway.com/letters/letters.html
```

```bash
streamlit run tradingdyor/dashboard.py
```

See `docs/architecture.md` for the data model and learning loop.

This is research decision support, not a guarantee of returns or personalized investment advice.


## 30-day time-bound trade planning

The API endpoint `/research/monthly-recommendations?market=US` or `market=INDIA` evaluates a selected universe for a maximum 30-day trade horizon. It selects stop-loss, take-profit and holding-period parameters from historical training data, holds out the most recent 63 trading days for validation, and returns explicit entry, target, stop and time-stop levels.

This is an optimization and research framework, not a guarantee of maximum future return. The engine rejects a BUY when its current momentum gate and recent out-of-sample evidence do not support a positive one-month trade case.


## One-page stock brief

The interactive screener discovers listed US equities from Nasdaq Trader symbol directories and India EQ-series listings from NSE, caches the universe for 24 hours, and screens a maximum of 12 tickers per page under a shared deadline and bounded provider concurrency. Filters cover market cap, P/E, P/S, EV/EBITDA, revenue/earnings growth, profit/operating margins, ROE, debt/equity, free cash flow, momentum, volatility, dividend yield, average volume, sector and industry. Available metrics expose provider, retrieval time, source as-of time when known, currency and unit; fundamental provider retrieval time is not misrepresented as an economic as-of date. Each selected ticker links to `/brief/{ticker}`. The brief combines company fundamentals, a research-model signal (not an independent investment assessment), filing/earnings/insider/corporate-action observations, GDELT and Google News RSS, market-specific macro regime context and tracked event forecasts. News stories include source links, publisher, published/observed/available/retrieved timestamps, headline digest, extraction version, event severity, affected metrics, cross-source duplicate grouping, distinct story identities by source date, event groups that retain separate developments, and per-provider status. GDELT tone is shown only when the article sample and publisher diversity meet minimum thresholds; Google News headlines are not converted into sentiment. Otherwise sentiment is explicitly unscored.

API:
- `GET /research/brief/{ticker}` — one-page JSON research contract.
- `GET /research/news/{ticker}?timespan=7d&limit=25&market=US` — multi-source news and cautious sentiment observations.
- `GET /research/screener?market=US|INDIA&limit=12` — bounded exchange-universe screener with explicit partial/timeout/missing-metric states.
- `GET /brief/{ticker}` — responsive one-page UI.

The news adapter does not infer publication time from GDELT's seen time. Missing publication timestamps remain null. The one-page brief runs its company collectors through the research graph: successful providers remain visible when another provider fails, the synthesis is marked partial, and evidence coverage/confidence are capped by completed selected tasks. Exchange directories provide candidate symbols, not a complete security master; ETFs, test issues and non-equity series are excluded. The screener never treats missing metrics as passing filters. Provider timeouts and stale universes are shown as partial results. The scheduled Docker research cycle now archives immutable exchange-universe manifests from the first successful capture onward; it does not backfill earlier membership. Source verification hashes accessible publisher article text without retaining article bodies. Paywalled, redirected and inaccessible pages remain unverified. The product does not claim proven predictive skill until a sufficiently large, independent, point-in-time out-of-sample sample exists. The research backtest uses non-overlapping next-session entries, training-only strategy selection, benchmark comparison and configurable round-trip costs; fewer than 30 test periods remain insufficient. Human-adjudicated source reliability is exposed separately and never changes recommendations automatically. Same-tier unresolved claim conflicts force HOLD. No trade execution is supported.


## Point-in-time evidence

The SQLite-backed `PointInTimeStore` preserves available, published, observed and retrieved times independently, excludes retrieval-only and future evidence from historical queries, and deduplicates repeated observations. Forward-return measurement defaults to the next trading session after a signal to avoid same-day look-ahead. See `docs/POINT_IN_TIME_EVIDENCE.md`. The one-page brief now persists price/fundamental metrics, SEC filing observations and news stories into the store. Price, momentum and volatility use the last market-data observation timestamp; retrieval time is stored separately. Fundamentals without a verified public-availability timestamp are not promoted into historical point-in-time queries. `GET /research/history/{ticker}?as_of=...` returns the latest eligible observation per metric. Other research collectors are not yet fully wired to it.

## Macro and event intelligence

The research loop now evaluates the market against long-history regimes rather than treating the current tape as normal by default. It tracks volatility, drawdown, trend and VIX, with explicit slowdown/high-stress/crisis states and historical extreme-event anchors.

Macro context includes fiscal deficit, debt, policy rates, long rates, FX, dollar conditions, credit stress, growth and inflation where a verified data series is available. India-specific fiscal/debt fields remain source-controlled rather than silently substituting US data.

Upcoming events are modeled as dated forecasts across geopolitical, government, macro, sector and company categories. Each forecast can link affected financial metrics and thesis assumptions, then be observed with the actual event time, surprise and market reaction. Invalid timezone-less forecasts and unreadable event history fail closed; corrupt history is not silently overwritten. Timing error and directional accuracy are then measured for future calibration.

For India, published advance-tax/direct-tax observations are retained as an early tax-flow signal. They are treated as a leading indicator, not as a direct substitute for company earnings, and the platform does not access confidential taxpayer filings.

Relevant endpoints:
- `/research/macro-intelligence?market=US|INDIA`
- `/research/regime-history`
- `/research/events`
- `/research/events/forecast`
- `/research/events/{event_id}/observe`
- `/research/advance-tax`

A stressed regime does not force a blanket HOLD. It reduces the score/confidence of marginal trades while preserving strong positive expected-return opportunities when the underlying evidence supports them.


## Autonomous research and independent investment assessment

A bounded autonomous cycle screens US and India exchange universes, runs full briefs, executes saved screeners and watchlists, evaluates alert rules, stores dated snapshots and evaluates due outcomes. It emits a revision-stamped JSON report and never places trades.

Investment assessments and model-performance reporting are separate:
- POST /product/investment-assessment requires current price, evidence coverage, bear/base/bull fair values, explicit assumptions, at least two independently verified publisher domains with accessible article text, risks, catalysts and thesis invalidation. Stale, unverified or incomplete inputs force HOLD / insufficient evidence.
- GET /product/performance reports model accuracy, excess return, adverse movement, risk breaches and sample-aware calibration by market, sector, market-cap bucket, source, strategy, capability and horizon. It never emits an investment action.

Saved product workflows:
- GET/POST/DELETE /product/watchlists; POST /product/watchlists/{name}/research
- GET/POST/DELETE /product/screeners; POST /product/screeners/{name}/run
- GET/POST/PATCH/DELETE /product/alerts
- POST /product/compare; GET /product/compare/saved
- GET /product/export/{ticker}

## Persistent local deployment

Start the app with docker compose up -d --build and open http://127.0.0.1:8000. The named Docker volume preserves research history and saved workflows.

Run one autonomous cycle with docker compose --profile scheduled run --rm research. Schedule that command with the host scheduler for durable recurring execution. The GitHub-hosted scheduled workflow uploads 30-day artifacts but does not restore state between runs. The API is single-user and localhost-bound by the Compose configuration; do not expose it to an untrusted network. For signed alert delivery, set TRADINGDYOR_ALERT_WEBHOOK_URL and TRADINGDYOR_ALERT_WEBHOOK_SECRET in the host environment before starting Compose. See docs/ACCEPTANCE_GAPS.md for source verification, archive coverage and operational limits.


## Reproducibility and source review

Each one-page brief returns a content-addressed data manifest containing the exact metric values, provider states, dated claims and news identities/content digests used for that brief. The manifest is stored immutably in SQLite and can be retrieved with `GET /research/manifests/{manifest_sha256}`. The same source inputs produce the same manifest digest.

Source reliability is based only on explicit human review of source-backed claims. Use `POST /research/source-reliability/adjudications` to record a supported, contradicted or unresolved claim, and `GET /research/source-reliability` to inspect sample counts and Wilson intervals. Results stay provisional below 30 resolved claims and are not fed into automatic recommendation scoring.

The one-page screener includes industry, P/S, EV/EBITDA, profit/operating margins and free cash flow filters. Metric metadata distinguishes economic/source as-of time from retrieval time and identifies currency or unit. A missing source as-of timestamp remains unknown.

The walk-forward endpoint `GET /research/backtest/{ticker}` uses training-only strategy selection, non-overlapping 21-session test windows by default, next-session-close entry, benchmark comparison and configurable round-trip transaction costs. US tickers default to the S&P 500 benchmark; NSE tickers default to NIFTY 50 and BSE tickers to the SENSEX. Samples below 30 windows remain inconclusive. Provider latency and evidence counts are measured; billing cost is marked not metered because public data adapters do not expose it.

Provider requests are paced and concurrency-limited per research capability. A rolling failure window opens a circuit after repeated provider failures and permits a single half-open probe after cooldown. Defaults are one concurrent call per capability with one-second spacing, configurable through the `TRADINGDYOR_PROVIDER_*` environment variables; they are conservative client-side limits, not vendor quota guarantees.
