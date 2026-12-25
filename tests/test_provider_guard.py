import threading
import time

import pytest

from tradingdyor.provider_guard import ProviderCircuitOpen, ProviderGuard


def test_provider_guard_opens_circuit_after_repeated_failures_and_recovers():
    guard = ProviderGuard(
        max_concurrency=1, min_interval_seconds=0,
        failure_threshold=2, failure_window_seconds=60, cooldown_seconds=0.05,
    )
    def unavailable():
        return {"status": "unavailable"}
    guard.call("news", unavailable)
    guard.call("news", unavailable)
    with pytest.raises(ProviderCircuitOpen):
        guard.call("news", lambda: {"status": "available"})
    time.sleep(0.06)
    assert guard.call("news", lambda: {"status": "available"})["status"] == "available"
    assert guard.snapshot()["news"]["circuit_state"] == "closed"


def test_provider_guard_applies_capability_rate_pacing():
    guard = ProviderGuard(max_concurrency=1, min_interval_seconds=0.03)
    started = time.monotonic()
    guard.call("filings", lambda: "one")
    guard.call("filings", lambda: "two")
    assert time.monotonic() - started >= 0.025


def test_provider_guard_bounds_wait_by_shared_deadline():
    guard = ProviderGuard(max_concurrency=1, min_interval_seconds=0)
    entered = threading.Event()
    release = threading.Event()

    def blocked():
        entered.set()
        release.wait(1)
        return {"status": "available"}

    thread = threading.Thread(target=lambda: guard.call("macro", blocked))
    thread.start()
    assert entered.wait(0.2)
    with pytest.raises(TimeoutError):
        guard.call("macro", lambda: None, wait_timeout=0.02)
    release.set()
    thread.join(1)
    assert not thread.is_alive()


def test_provider_wait_timeout_does_not_trip_circuit_breaker():
    guard = ProviderGuard(
        max_concurrency=1, min_interval_seconds=0,
        failure_threshold=1, failure_window_seconds=60, cooldown_seconds=10,
    )
    entered = threading.Event()
    release = threading.Event()

    def blocked():
        entered.set()
        release.wait(1)
        return {"status": "available"}

    thread = threading.Thread(target=lambda: guard.call("macro", blocked))
    thread.start()
    assert entered.wait(0.2)
    with pytest.raises(TimeoutError):
        guard.call("macro", lambda: None, wait_timeout=0.02)
    release.set()
    thread.join(1)
    assert guard.snapshot()["macro"]["circuit_state"] == "closed"
