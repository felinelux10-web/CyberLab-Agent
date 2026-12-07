"""Cooperative cancellation state for one synchronous agent turn."""

from contextlib import contextmanager
from contextvars import ContextVar
from threading import Event


class TurnControl:
    """Thread-safe cancellation signal shared by one active request."""

    def __init__(self, request_id: str):
        if not isinstance(request_id, str) or not request_id.strip():
            raise ValueError("request_id must be a non-empty string")
        self.request_id = request_id
        self._cancel_event = Event()

    def cancel(self) -> bool:
        """Request cancellation; safe to call from another thread."""
        was_cancelled = self._cancel_event.is_set()
        self._cancel_event.set()
        return not was_cancelled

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
