"""Per-call timing and cooperative cancellation for handlers that opt in."""
from contextvars import ContextVar
from collections import deque
from dataclasses import dataclass, replace
from threading import Event
from time import monotonic
from uuid import uuid4


@dataclass(frozen=True)
class Context:
    turn_id: str
    execution_id: str
    deadline: float
    cancelled: Event

    def check(self):
        if self.cancelled.is_set():
            raise InterruptedError
        if monotonic() >= self.deadline:
            raise TimeoutError


current = ContextVar("tool_execution", default=None)

# Process-local UI telemetry never retains arguments, messages or results.
_recent = deque(maxlen=30)


def record(name, status, duration=None):
    _recent.appendleft({"name": name, "status": status, "ms": duration})


def recent():
    return list(_recent)


def invoke(call, handler, turn_id, timeout):
    started = monotonic()
    ctx = Context(str(turn_id), uuid4().hex, started + timeout, Event())
    token = current.set(ctx)
    try:
        result = handler(call)
        duration = round(1000 * (monotonic() - started))
        return replace(result, execution_id=ctx.execution_id, duration_ms=duration)
    finally:
        current.reset(token)
