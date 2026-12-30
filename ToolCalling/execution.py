"""Per-call timing and cooperative cancellation for handlers that opt in."""

from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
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


@dataclass
class Turn:
    remaining: int = 12
    refused: set = field(default_factory=set)
    cancelled: Event = field(default_factory=Event)
    receipt: object = None
    approved_targets: dict = field(default_factory=dict)


budget = ContextVar("turn_budget", default=None)
step_id = ContextVar("routine_step", default=None)


@contextmanager
def turn_scope(receipt=None):
    token = budget.set(Turn(receipt=receipt))
    try:
        yield
    finally:
        budget.reset(token)


current = ContextVar("tool_execution", default=None)

# Process-local UI telemetry never retains arguments, messages or results.
_recent = deque(maxlen=30)


def record(name, status, duration=None):
    _recent.appendleft({"name": name, "status": status, "ms": duration})


def recent():
    return list(_recent)


def invoke(call, handler, turn_id, timeout):
    started = monotonic()
    parent = current.get()
    state = budget.get()
    deadline = min(started + timeout, parent.deadline) if parent else started + timeout
    signal = parent.cancelled if parent else (state.cancelled if state else Event())
    ctx = Context(str(turn_id), uuid4().hex, deadline, signal)
    token = current.set(ctx)
    try:
        result = handler(call)
        duration = round(1000 * (monotonic() - started))
        return replace(result, execution_id=ctx.execution_id, duration_ms=duration)
    finally:
        current.reset(token)
