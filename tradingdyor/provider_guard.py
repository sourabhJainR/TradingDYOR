from __future__ import annotations

from collections import deque
from dataclasses import dataclass
import os
import threading
import time
from typing import Any, Callable


class ProviderCircuitOpen(RuntimeError):
    pass


class ProviderWaitTimeout(TimeoutError):
    pass


@dataclass
class _CapabilityState:
    semaphore: threading.BoundedSemaphore
    next_allowed: float = 0.0
    failures: deque[float] | None = None
    open_until: float = 0.0
    probe_in_flight: bool = False


class ProviderGuard:
    """Capability-scoped pacing, concurrency limits and a small circuit breaker."""

    def __init__(
        self,
        *,
        max_concurrency: int = 1,
        min_interval_seconds: float = 1.0,
        failure_threshold: int = 3,
        failure_window_seconds: float = 60.0,
        cooldown_seconds: float = 30.0,
        limits: dict[str, dict[str, float | int]] | None = None,
    ):
        if type(max_concurrency) is not int or max_concurrency < 1:
            raise ValueError("max_concurrency must be a positive integer")
        for name, value in (
            ("min_interval_seconds", min_interval_seconds),
            ("failure_window_seconds", failure_window_seconds),
            ("cooldown_seconds", cooldown_seconds),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
                raise ValueError(f"{name} must be non-negative")
        if type(failure_threshold) is not int or failure_threshold < 1:
            raise ValueError("failure_threshold must be a positive integer")
        self.max_concurrency = max_concurrency
        self.min_interval_seconds = float(min_interval_seconds)
        self.failure_threshold = failure_threshold
        self.failure_window_seconds = float(failure_window_seconds)
        self.cooldown_seconds = float(cooldown_seconds)
        self.limits = limits or {}
        self._states: dict[str, _CapabilityState] = {}
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls) -> "ProviderGuard":
        def number(name: str, default: str) -> float:
            try:
                value = float(os.environ.get(name, default))
            except (TypeError, ValueError):
                return float(default)
            return value if value >= 0 else float(default)

        def integer(name: str, default: str) -> int:
            try:
                value = int(os.environ.get(name, default))
            except (TypeError, ValueError):
                return int(default)
            return value if value >= 1 else int(default)

        return cls(
            max_concurrency=integer("TRADINGDYOR_PROVIDER_MAX_CONCURRENCY", "1"),
            min_interval_seconds=number("TRADINGDYOR_PROVIDER_MIN_INTERVAL_SECONDS", "1.0"),
            failure_threshold=integer("TRADINGDYOR_PROVIDER_CIRCUIT_FAILURES", "3"),
            failure_window_seconds=number("TRADINGDYOR_PROVIDER_CIRCUIT_WINDOW_SECONDS", "60"),
            cooldown_seconds=number("TRADINGDYOR_PROVIDER_CIRCUIT_COOLDOWN_SECONDS", "30"),
        )

    def _state(self, capability: str) -> tuple[_CapabilityState, float, int]:
        config = self.limits.get(capability, {})
        concurrency = int(config.get("max_concurrency", self.max_concurrency))
        interval = float(config.get("min_interval_seconds", self.min_interval_seconds))
        if concurrency < 1 or interval < 0:
            raise ValueError("invalid provider capability limits")
        with self._lock:
            state = self._states.get(capability)
            if state is None:
                state = _CapabilityState(
                    semaphore=threading.BoundedSemaphore(concurrency),
                    failures=deque(),
                )
                self._states[capability] = state
        return state, interval, concurrency

    def _check_circuit(self, capability: str, state: _CapabilityState, now: float) -> bool:
        if state.open_until > now:
            raise ProviderCircuitOpen(f"provider circuit open for {capability}")
        if state.open_until and state.open_until <= now:
            if state.probe_in_flight:
                raise ProviderCircuitOpen(f"provider half-open probe in progress for {capability}")
            state.probe_in_flight = True
            return True
        return False

    def _record(self, state: _CapabilityState, *, failed: bool, probe: bool) -> None:
        now = time.monotonic()
        if not failed:
            state.failures.clear()
            state.open_until = 0.0
            state.probe_in_flight = False
            return
        if state.failures is None:
            state.failures = deque()
        state.failures.append(now)
        cutoff = now - self.failure_window_seconds
        while state.failures and state.failures[0] < cutoff:
            state.failures.popleft()
        if probe or len(state.failures) >= self.failure_threshold:
            state.open_until = now + self.cooldown_seconds
            state.probe_in_flight = False

    def call(
        self,
        capability: str,
        function: Callable[..., Any],
        *args: Any,
        wait_timeout: float | None = None,
        **kwargs: Any,
    ) -> Any:
        state, interval, _ = self._state(str(capability))
        started = time.monotonic()
        deadline = None if wait_timeout is None else started + max(0.0, float(wait_timeout))
        with self._lock:
            probe = self._check_circuit(str(capability), state, time.monotonic())
        remaining = None if deadline is None else max(0.0, deadline - time.monotonic())
        acquired = state.semaphore.acquire() if remaining is None else state.semaphore.acquire(timeout=remaining)
        if not acquired:
            with self._lock:
                if probe:
                    state.probe_in_flight = False
            raise ProviderWaitTimeout(f"provider capacity wait timed out for {capability}")
        try:
            with self._lock:
                if not probe:
                    probe = self._check_circuit(str(capability), state, time.monotonic())
                now = time.monotonic()
                scheduled = max(now, state.next_allowed)
                wait = scheduled - now
                if deadline is not None and scheduled > deadline:
                    if probe:
                        state.probe_in_flight = False
                    raise ProviderWaitTimeout(f"provider rate-limit wait timed out for {capability}")
                state.next_allowed = scheduled + interval
            if wait > 0:
                time.sleep(wait)
            result = function(*args, **kwargs)
            failed = isinstance(result, dict) and (
                result.get("status") in {"unavailable", "failed", "timeout"}
                or bool(result.get("error_type"))
            )
            with self._lock:
                self._record(state, failed=failed, probe=probe)
            return result
        except ProviderWaitTimeout:
            with self._lock:
                if probe:
                    state.probe_in_flight = False
            raise
        except Exception:
            with self._lock:
                self._record(state, failed=True, probe=probe)
            raise
        finally:
            state.semaphore.release()

    def snapshot(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            now = time.monotonic()
            return {
                name: {
                    "in_flight": self.max_concurrency - state.semaphore._value,
                    "recent_failures": len(state.failures or ()),
                    "circuit_state": "open" if state.open_until > now else "half_open" if state.probe_in_flight else "closed",
                }
                for name, state in self._states.items()
            }
