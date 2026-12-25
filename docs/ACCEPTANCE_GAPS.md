# Research product acceptance closure

## Source verification and article integrity
- `/research/sources/verify` verifies HTTPS publisher URLs without following redirects or permitting private-network destinations.
- Accessible article text is extracted transiently, bounded to 1 MB, SHA-256 hashed and discarded. The response stores only the digest, title and extracted character count.
- The investment-assessment endpoint performs this check on the supplied valuation sources. BUY is held back unless at least two independent publisher hosts return accessible article text; this verifies accessibility and content integrity, not whether a claim is true.
- Paywalled, non-HTML, redirecting, short or inaccessible pages remain explicitly unverified. A publisher homepage or Google News redirect is not treated as verified article content.
- Investment assessment source verification can be required before a BUY is returned; source URLs alone are provenance, not proof.

## Point-in-time universe membership
- `POST /research/universe/archive/{market}` records the current official exchange universe as an immutable manifest.
- `GET /research/universe/history/{market}` lists captured manifests.
- `GET /research/universe/membership/{market}?as_of=...` returns the latest available snapshot whose first-observed timestamp is no later than the requested cutoff. The exchange directory does not provide a reliable publication timestamp; fetched_at is treated as the earliest TradingDYOR observation, not as the exchange's effective date.
- No historical membership is backfilled. Coverage starts on the first successful archive capture.

## Alert delivery
- Configure `TRADINGDYOR_ALERT_WEBHOOK_URL` and `TRADINGDYOR_ALERT_WEBHOOK_SECRET` server-side to enable signed HTTPS webhooks. The autonomous research cycle queues and attempts delivery for triggered alerts.
- Delivery is idempotent, persisted, bounded to 20 events per attempt, uses HMAC-SHA256 signatures and retries transient failures with capped exponential backoff.
- Redirects and non-public destinations are rejected. No email, SMS, push, brokerage credentials or trade execution are added.

## Predictive-skill evidence
- The product must not claim predictive skill until a sufficiently large, independently held-out, point-in-time sample exists. Current model metrics remain descriptive and are not investment conclusions.
- Walk-forward results must use only data available at each decision timestamp, next-session entry by default, explicit costs and a benchmark. A small or incomplete sample remains inconclusive.
- Historical performance is not retroactively inferred from today's universe; survivorship-free membership begins only when archive capture starts.

## Operational acceptance
- State lives in persistent SQLite files on the deployment volume. Backups must include product, point-in-time, universe-history and webhook-outbox databases.
- The archive and webhook services are opt-in. A missing source timestamp, inaccessible article or unconfigured webhook is visible as unavailable rather than silently treated as success.
