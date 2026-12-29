"""Per-call timing and cooperative cancellation for handlers that opt in."""
from contextvars import ContextVar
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


def invoke(call, handler, turn_id, timeout):
    started = monotonic()
    ctx = Context(str(turn_id), uuid4().hex, started + timeout, Event())
    token = current.set(ctx)
    try:
        result = handler(call)
        return replace(result, execution_id=ctx.execution_id,
                       duration_ms=round(1000 * (monotonic() - started)))
    finally:
        current.reset(token)
