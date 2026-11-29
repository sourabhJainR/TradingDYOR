# AUREN control-center acceptance experiment

This isolated experiment checks the AUREN control-center UI from a pinned
repository revision. It uses only deterministic synthetic JSON and a static
preview. It never imports AUREN runtime code into TradingDYOR production paths
or starts AUREN agents, submits tasks, decides approvals, uses external
credentials, accesses live data, or makes trading decisions.

## Pin

- Repository: `sourabhJainR/AUREN`
- Tested candidate SHA: `7bd7899837f2a77b66ac639ce9ff7759ab06ba47`
- Scope: read-only control-center rendering, snapshot escaping, navigation,
  mobile layout and synthetic API outage behavior.

The workflow checks out the target SHA into this experiment's `target/`
directory and records both the TradingDYOR workflow checkout SHA and the
AUREN target SHA in its evidence artifact.

## Reproducible commands

From TradingDYOR's repository root, install the existing test dependencies,
then checkout the target:

```bash
git clone https://github.com/sourabhJainR/AUREN.git experiments/auren_control_center/target
git -C experiments/auren_control_center/target checkout 7bd7899837f2a77b66ac639ce9ff7759ab06ba47
npm install
npx playwright install --with-deps chromium
npx playwright test --config experiments/auren_control_center/playwright.config.js
```

The suite uses a static server and intercepts all API calls. Mutating requests
are denied. It is independent acceptance evidence for this UI slice, not a
full accessibility audit, security review, runtime integration proof or release
approval. No AUREN delivery or validation-gate experiment is replaced.
