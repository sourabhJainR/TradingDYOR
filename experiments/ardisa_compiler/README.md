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
- Browser negative tests reject malformed and oversized artifacts, invalid entry names, non-array arguments, oversized strings, unsafe/non-finite numbers, and argument-count overflow.
- The native desktop host runs under Xvfb on Linux; tests verify one-shot window-close delivery, UI node bounds, and oversized text-action rejection.
- Evidence records the exact immutable Ardisa and TradingDYOR revisions and reproducible commands.

## Run locally

From the TradingDYOR repository root, with a separate Ardisa checkout:

```bash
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

The dedicated GitHub Actions workflow checks out Ardisa at the immutable merge revision `57a3321f8afa44a218f506812990368042a4940e` from Ardisa PR #418, verifies the checkout SHA, runs the full workspace checks/tests, runs the browser WebAssembly parity test, and then runs the isolated cross-repository contracts. It uploads a seven-day evidence artifact with both repository SHAs and the commands executed. The candidate revision is a test target, not a runtime dependency. Refresh the pin after the candidate changes or merges before accepting a subsequent test-bed change.

## Boundaries

Fixtures are synthetic and deterministic. No live market data, provider API, broker, credentials, database, or TradingDYOR production module is used. The committed fixtures are not secret or independently held-out corpora. A pass proves only these compiler/runtime and host contracts on the pinned revision; it does not prove complete language support, cryptographic trust, OS isolation, formal verification, desktop lifecycle parity, or self-hosting. The Xvfb desktop smoke test is Linux-only and does not replace native accessibility or physical input testing on each operating system. Proof/Trace remain fail-closed where source-level native operations are unsupported. Never use this experiment as a trading recommendation or decision signal.

## Cross-platform shared-host acceptance

The workflow also runs the shared compiled-source versus native HTTP host parity test and the platform-independent desktop close-lifecycle unit tests on Ubuntu, Windows and macOS:

```bash
cargo test -p ardisa-core --test application_host_parity
cargo test -p ardisa-desktop --lib
```

Each runner verifies the immutable Ardisa candidate SHA and uploads a seven-day manifest containing the platform, TradingDYOR checkout/PR SHA, Ardisa expected/observed SHA and both exact commands. Fixtures remain synthetic.

This matrix validates shared application dispatch, the loopback HTTP host and the platform-independent desktop close-state helper across operating systems. It does **not** claim native desktop renderer lifecycle coverage on Windows or macOS: the actual `MinifbDesktopHost` window integration test remains Linux-only under Xvfb. Native accessibility and physical UI input parity are also not claimed.

The desktop state-boundary change in Ardisa #418 rejects text updates for inactive/non-text-input nodes and enabled-state updates for inactive nodes, prunes stale entries on tree replacement, and clears focus when its input disappears. Its current tests cover deterministic pruning helpers. They do not yet inject a native presentation failure or prove transactional preservation of the previously presented tree; that remains an explicit acceptance gap, not a passed claim.

 
## Evidence correction (2026-12-18)

The pinned Ardisa revision `57a3321f8afa44a218f506812990368042a4940e` contains desktop node-state pruning, active-node action validation, and focus cleanup. Its desktop close handling is still embedded in `MinifbDesktopHost` as `close_requested` / `close_emitted`; the platform-independent `CloseLifecycle` helper and its unit tests proposed in Ardisa PR #417 are **not** present on this pinned main revision. Therefore the current cross-platform matrix must be read as shared HTTP/application-host parity plus the desktop library's existing unit tests, not as cross-platform close-lifecycle state-machine coverage.

Ardisa PR #417 currently points at `f38a11dcc635a4a89f4f6e5f4d33f00a2a5d06be`, is 12 commits ahead and 3 behind current main, and GitHub reports it as not mergeable. Its useful changes must be reviewed and ported onto current main in a fresh branch before claiming or accepting the close-lifecycle helper. The Linux/Xvfb desktop integration remains distinct from Windows/macOS native renderer coverage.

This correction changes documentation only. It does not change the experiment's pinned source revision, runtime behavior, or TradingDYOR production paths.
