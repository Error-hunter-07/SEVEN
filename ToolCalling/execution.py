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


TURN_LIMIT = 20


@dataclass
class Turn:
    remaining: int = TURN_LIMIT
    extensions: int = 0
    stopped: bool = False
    turn_id: str = ""
    refused: set = field(default_factory=set)
    cancelled: Event = field(default_factory=Event)
    receipt: object = None
    approved_targets: dict = field(default_factory=dict)

    def extend(self, reason):
        """Only the trusted approval channel can authorize another block."""
        from .permissions import Approval, approver

        callback = approver.get()
        self.stopped = True
        if not callback or not self.turn_id or self.cancelled.is_set():
            return False
        parent = current.get()
        expires = monotonic() + 60
        if parent:
            expires = min(expires, parent.deadline)
        request = Approval(
            uuid4().hex,
            self.turn_id,
            "extend_tool_budget",
            "turn.extend",
            f"{reason} reached. Continue this turn with up to {TURN_LIMIT} more calls and rounds? Individual permissions still apply.",
            expires,
        )
        try:
            accepted = callback(request)
        except Exception:  # noqa: BLE001 - a broken consent channel must stop the turn
            return False
        if accepted is not True or monotonic() >= expires or self.cancelled.is_set():
            return False
        self.stopped = False
        self.extensions += 1
        self.remaining += TURN_LIMIT
        return True


budget = ContextVar("turn_budget", default=None)
step_id = ContextVar("routine_step", default=None)


@contextmanager
def turn_scope(receipt=None, *, turn_id=None):
    token = budget.set(Turn(receipt=receipt, turn_id=turn_id))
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
