# Ardisa compiler/runtime acceptance test bed

This isolated TradingDYOR experiment checks the real Ardisa compiler, native runtime, and browser WebAssembly runtime against deterministic application-domain fixtures. It is not a production dependency and does not alter TradingDYOR research, market-data, portfolio, or recommendation behavior.

## Immutable target

- Ardisa tested revision: `57a3321f8afa44a218f506812990368042a4940e` (merge commit for Ardisa PR #418).
- TradingDYOR change is isolated to `experiments/ardisa_compiler/` and its dedicated workflow.
- The workflow checks out Ardisa by immutable SHA and verifies the observed checkout before testing. It never follows a moving branch.

## What it verifies

- A real `.ardisa` source file executes through the Ardisa native CLI.
- Repeated bootstrap compilation emits byte-identical ARDISA-EXEC-V1 artifacts.
- The emitted artifact verifies and executes with the expected deterministic result.
- Malformed artifacts are rejected.
- Proof/Trace declarations without supported native source operations remain fail-closed and do not emit an artifact.
- Console and native HTTP hosts return the same result from a shared synthetic source fixture.
- HTTP query/body forwarding, unknown-route rejection, and the localhost mutation boundary are tested against a bounded loopback server.
- The pinned WASM runtime executes the shared synthetic application handler in a real headless browser.
- Browser negative tests reject malformed and oversized artifacts, invalid entry names, non-array arguments, oversized strings, unsafe/non-finite numbers, and argument-count overflow.
- The native desktop host runs under Xvfb on Linux; the desktop library tests cover the active-node state helper and tree-replacement pruning.
- Evidence records the exact immutable Ardisa and TradingDYOR revisions and reproducible commands.

## Run locally

From the TradingDYOR repository root, with a separate Ardisa checkout at the pinned revision:

```bash
git -C /path/to/Ardisa checkout --detach 57a3321f8afa44a218f506812990368042a4940e
ARDISA_ROOT=/path/to/Ardisa \
ARDISA_REVISION=57a3321f8afa44a218f506812990368042a4940e \
python -m unittest discover -s experiments/ardisa_compiler -p 'runtime_*_contract.py' -v
```

For the browser-runtime contract, from the Ardisa checkout:

```bash
rustup target add wasm32-unknown-unknown
cargo install wasm-pack --version 0.13.1 --locked
wasm-pack test --headless --chrome crates/ardisa-wasm
```

The dedicated GitHub Actions workflow checks out Ardisa at the immutable merge revision above, verifies the exact SHA, runs workspace checks/tests, browser WebAssembly parity, and the isolated cross-repository contracts. The three-platform shared-host matrix runs the WASM application parity and desktop library tests on Ubuntu, Windows and macOS. It uploads seven-day evidence artifacts containing both repository SHAs and exact commands.

## Boundaries and known limitations

Fixtures are synthetic and deterministic. No live market data, provider API, broker, credentials, database, or TradingDYOR production module is used. The committed fixtures are not secret or independently held-out corpora.

A pass proves only the listed compiler/runtime and host contracts on the pinned revision. It does not prove complete language support, cryptographic trust, OS isolation, formal verification, native accessibility, or complete physical-window lifecycle parity across all operating systems. The Xvfb native-window smoke test is Linux-only. Windows/macOS jobs exercise shared host parity and platform-independent desktop library tests, not a native window.

The desktop state-boundary change in Ardisa #418 rejects text updates for inactive/non-text-input nodes and enabled-state updates for inactive nodes, prunes stale entries on tree replacement, and clears focus when its input disappears. Its current tests cover deterministic pruning helpers. They do not yet inject a native presentation failure or prove transactional preservation of the previously presented tree; that remains an explicit acceptance gap, not a passed claim.

Proof/Trace remain fail-closed where source-level native operations are unsupported. The bootstrap compilation check is not evidence of independent self-hosting; self-hosting is not claimed. Never use this experiment as a trading recommendation or decision signal.
