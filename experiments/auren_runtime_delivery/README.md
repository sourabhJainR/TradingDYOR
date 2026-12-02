# AUREN runtime delivery test bed

This experiment runs the real AUREN response-delivery primitives and host adapters against a deterministic one-page stock-research workload. It is not a copied implementation and does not use live market data.

## Contract under test

- Lossless UTF-8 chunking of large, multi-source research evidence over the dashboard HTTP transport.
- Exact response and per-chunk digest validation.
- Receiver-owned idempotency for a chunk accepted before its acknowledgement is lost.
- Resume from the last journaled acknowledgement after process reconstruction.
- No cursor advancement for missing, malformed, reordered, or corrupted acknowledgements.
- Bounded chunk size, explicit cancellation/deadline behavior, and final completion only after receiver acknowledgement.
- Real CLI subprocess delivery to stdout and files, including Unicode byte preservation, digest receipts, oversize rejection without partial output, and refusal to overwrite without explicit permission.

The test workload represents a multi-ticker research batch with filings, news, event classifications, sentiment samples, financial metrics, and source provenance. Values are deterministic fixtures, not market facts or recommendations.

## Pinned AUREN sources

Regular TradingDYOR CI continues to pin the immutable merged-main revision `f021e794ae700a4b8294f257eeed97e3bb50887c` for the delivery and dashboard contracts.

The dedicated runtime delivery acceptance workflow now pins AUREN PR #1474 at `46dd287fd4ca40abc719ba4e819f58e3c9fdef07` (based on main after #1463 merged). It verifies that exact SHA and adds the candidate's network-recovery and persistent-supervisor tests:

- Network-waiting tasks resume with the same durable task identity.
- Mid-operation checkpoints survive controller reconstruction.
- Ambiguous remote outcomes remain blocked for reconciliation rather than replaying.
- Connectivity monitoring records state and avoids probes when there is no waiting work.
- The persistent supervisor automatically requeues network-waiting tasks without an external trigger.
- Secure application goals select the security/privacy crew; this candidate also fixes the `secure` versus `security` routing gap caught by the acceptance run.

The dedicated workflow also runs the existing supervisor/crew, approval, preflight, MCP schema and sink-delivery suites. It emits a seven-day evidence artifact with both repository SHAs and the exact commands. The regular CI pin and the dedicated recovery candidate pin remain separate; neither is a TradingDYOR runtime dependency.

The same workflow checks out AUREN PR #1473 separately at immutable SHA `97ea77299e3abd7ff4f2151df4e7963e4502f420` and runs:

```bash
python -m unittest -v tests.test_canonical_execution_plan tests.test_sandboxed_repository tests.test_impact_policy tests.test_graph_workspace_adoption
```

This verifies that the copy-based `SandboxedRepository` command adapter rejects canonical-plan execution before copying a worktree, applying a proposed patch, or launching a child process. The adapter is not an OS sandbox; this is a fail-closed denial test, not evidence of filesystem or network isolation. The manifest records the separate immutable AUREN pin and observed SHA. The same acceptance command verifies that the graph-workspace Git adapter blocks canonical-plan worktree creation before launching Git or creating its workspace root.

PR #37 was closed without merging; its obsolete overlapping pin is no longer part of the acceptance plan. The AUREN validation-gate experiment remains isolated and unchanged.

## Run

From the AUREN candidate checkout, the recovery contracts are:

```bash
python -m pytest -q tests/test_network_resilience.py tests/test_persistent_supervisor_daemon.py
```

The response-delivery acceptance commands remain reproducible from TradingDYOR:

```bash
AUREN_ROOT=/path/to/AUREN \
AUREN_REVISION=<40-character-commit-sha> \
python -m unittest discover -s experiments/auren_runtime_delivery -p 'runtime_*_contract.py' -v
```

The HTTP host test persists receiver chunks before acknowledgement, simulates a lost ack response and dashboard process restart, verifies the resumed research brief digest, and requires a separate final completion receipt. The CLI subprocess tests verify exact stdout bytes and SHA-256 receipts, reject oversized output before writing, and preserve existing files when overwrite is not explicitly enabled.

## Current coverage boundary

The dashboard HTTP route is the current resumable chunked transport. CLI stdout/file delivery remains atomic by design; it does not claim resumable chunking. MCP stdio retains bounded, fail-closed protocol frames and must not split a protocol frame into response chunks. This suite does not prove every provider/tool host path, an independent production isolation audit, or an operator staging rehearsal. Remaining cross-host integration work is tracked under AUREN issue #1140.

The pinned AUREN revision is a test target, not a runtime dependency of TradingDYOR.

## MCP inventory pagination candidate

The same acceptance workflow checks out AUREN PR #1475 independently at immutable SHA `6ec4907002d6fcf859feb78e429f46f687772f6b` and runs the expanded MCP inventory suite:

```bash
python -m unittest -v tests.test_mcp_tool_schema_preflight
```

This candidate adds bounded full-pagination inventory validation before MCP dispatch. The acceptance cases cover duplicate tool names across pages, repeated cursors, schema drift and exact argument binding; each rejection is checked before the fixture records a `tools/call`. The evidence manifest records the expected and observed SHA separately from the merged-main recovery pin and the write-boundary pin. This proves the tested stdio adapter's inventory contract only; it does not establish remote MCP authentication, every external write adapter, or OS-level isolation.
