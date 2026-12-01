# Ardisa compiler/runtime acceptance test bed

This isolated TradingDYOR experiment checks the real Ardisa compiler, native runtime, and browser WebAssembly runtime against deterministic application-domain fixtures. It is not a production dependency and does not alter TradingDYOR research, market-data, portfolio, or recommendation behavior.

## What it verifies

- A real `.ardisa` source file executes through the Ardisa native CLI.
- Repeated bootstrap compilation emits byte-identical ARDISA-EXEC-V1 artifacts.
- The emitted artifact verifies and executes with the expected deterministic result.
- Malformed artifacts are rejected.
- Proof/Trace declarations that do not have supported native source operations remain fail-closed and do not emit an artifact.
- Console and native HTTP hosts return the same result from a shared synthetic source fixture.
- HTTP query/body forwarding, unknown-route rejection, and the localhost mutation boundary are tested against a bounded loopback server.
- The pinned WASM runtime executes the shared synthetic application handler in a real headless browser.
- The native desktop host runs under Xvfb on Linux; tests verify one-shot window-close delivery, UI node bounds, and oversized text-action rejection.
- Evidence records the exact immutable Ardisa and TradingDYOR revisions and reproducible commands.

## Run locally

From the TradingDYOR repository root, with a separate Ardisa checkout:

```bash
ARDISA_ROOT=/path/to/Ardisa \
ARDISA_REVISION=4f55a31be1fb3aaf231ed55a60f4f8ed44c87bbd \
python -m unittest discover -s experiments/ardisa_compiler -p 'runtime_*_contract.py' -v
```

For the browser-runtime contract, from the Ardisa checkout:

```bash
rustup target add wasm32-unknown-unknown
cargo install wasm-pack --version 0.13.1 --locked
wasm-pack test --headless --chrome crates/ardisa-wasm
```

The dedicated GitHub Actions workflow checks out Ardisa at the immutable candidate revision `4f55a31be1fb3aaf231ed55a60f4f8ed44c87bbd` from Ardisa PR #417, verifies the checkout SHA, runs the full workspace checks/tests, runs the browser WebAssembly parity test, and then runs the isolated cross-repository contracts. It uploads a seven-day evidence artifact with both repository SHAs and the commands executed. The candidate revision is a test target, not a runtime dependency. Refresh the pin after the candidate changes or merges before accepting a subsequent test-bed change.

## Boundaries

Fixtures are synthetic and deterministic. No live market data, provider API, broker, credentials, database, or TradingDYOR production module is used. The committed fixtures are not secret or independently held-out corpora. A pass proves only these compiler/runtime and host contracts on the pinned revision; it does not prove complete language support, cryptographic trust, OS isolation, formal verification, desktop lifecycle parity, or self-hosting. The Xvfb desktop smoke test is Linux-only and does not replace native accessibility or physical input testing on each operating system. Proof/Trace remain fail-closed where source-level native operations are unsupported. Never use this experiment as a trading recommendation or decision signal.
