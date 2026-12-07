"""Cooperative cancellation and bounded lifecycle state for one synchronous turn."""

from contextlib import contextmanager
from contextvars import ContextVar
from math import isfinite
from threading import Event, RLock
from time import monotonic

from lab_v4_dev.core.contracts import TurnLifecycle


class TurnControl:
    """Thread-safe cancellation, deadline, and lifecycle control for one request."""

    _TERMINAL_PHASES = frozenset({"completed", "aborted", "error", "budget_exhausted"})

    def __init__(
        self,
        request_id: str,
        *,
        lifecycle: TurnLifecycle | None = None,
        max_iterations: int = 8,
        timeout_sec: float = 120,
    ):
        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("request_id must be a non-empty string")
        if isinstance(timeout_sec, bool) or not isinstance(timeout_sec, (int, float)):
            raise ValueError("timeout_sec must be a positive finite number")
        if not isfinite(float(timeout_sec)) or float(timeout_sec) <= 0:
            raise ValueError("timeout_sec must be a positive finite number")

        self.request_id = request_id
        self._cancel_event = Event()
        self._lock = RLock()
        self._deadline = monotonic() + float(timeout_sec)

        if lifecycle is None:
            lifecycle = TurnLifecycle(
                request_id=request_id,
                max_iterations=max_iterations,
            ).transition("running")
        elif not isinstance(lifecycle, TurnLifecycle):
            raise TypeError("lifecycle must be a TurnLifecycle")
        elif lifecycle.request_id != request_id:
            raise ValueError("lifecycle request_id does not match TurnControl")
        self._lifecycle = lifecycle

    @property
    def lifecycle(self) -> TurnLifecycle:
        with self._lock:
            return self._lifecycle

    @property
    def budget_exhausted(self) -> bool:
        return self.lifecycle.phase == "budget_exhausted"

    def _mark_budget_exhausted(self) -> None:
        if self._lifecycle.phase not in self._TERMINAL_PHASES:
            self._lifecycle = self._lifecycle.transition("budget_exhausted")
        self._cancel_event.set()

    def _check_deadline(self) -> bool:
        if (self._deadline - monotonic()) < 0.001:
            self._mark_budget_exhausted()
            return False
        return True

    def remaining_ms(self) -> int:
        with self._lock:
            if not self._check_deadline():
                return 0
            return max(0, int((self._deadline - monotonic()) * 1000))

    def remaining_seconds(self, default: float | None = None) -> float:
        remaining = self.remaining_ms() / 1000.0
        if default is None:
            return remaining
        return min(float(default), remaining)

    def begin_wait(self, phase: str) -> bool:
        """Enter a model/tool wait if cancellation and budgets still permit it."""
        if phase not in {"waiting_for_model", "tool_pending"}:
            raise ValueError("wait phase must be waiting_for_model or tool_pending")
        with self._lock:
            if self._cancel_event.is_set() or not self._check_deadline():
                return False
            if self._lifecycle.iteration >= self._lifecycle.max_iterations:
                self._mark_budget_exhausted()
                return False
            if self._lifecycle.phase != "running":
                raise RuntimeError(
                    f"cannot begin {phase} while turn is {self._lifecycle.phase}"
                )
            self._lifecycle = self._lifecycle.transition(phase)
            return True

    def resume(self) -> bool:
        """Return to running and consume one bounded model/tool iteration."""
        with self._lock:
            if self._cancel_event.is_set() or not self._check_deadline():
                return False
            try:
                self._lifecycle = self._lifecycle.transition("running")
            except RuntimeError:
                self._mark_budget_exhausted()
                return False
            return True

    def finish(self, phase: str) -> TurnLifecycle:
        """Record one explicit terminal outcome; terminal states never reopen."""
        if phase not in self._TERMINAL_PHASES:
            raise ValueError(f"invalid terminal turn phase: {phase}")
        with self._lock:
            if self._lifecycle.phase in self._TERMINAL_PHASES:
                return self._lifecycle
            self._lifecycle = self._lifecycle.transition(phase)
            if phase in {"aborted", "budget_exhausted"}:
                self._cancel_event.set()
            return self._lifecycle

    def cancel(self) -> bool:
        """Request cancellation; safe to call from another thread."""
        with self._lock:
            if self._cancel_event.is_set():
                return False
            self._cancel_event.set()
            return True

    @property
    def cancelled(self) -> bool:
        return self._cancel_event.is_set()

    @property
    def cancel_event(self) -> Event:
        return self._cancel_event


_CURRENT_TURN_CONTROL = ContextVar("cyberlab_current_turn_control", default=None)


@contextmanager
def activate_turn_control(control: TurnControl):
    token = _CURRENT_TURN_CONTROL.set(control)
    try:
        yield control
    finally:
        _CURRENT_TURN_CONTROL.reset(token)


def current_turn_control() -> TurnControl | None:
    return _CURRENT_TURN_CONTROL.get()
