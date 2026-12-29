"""Transport-independent model completion contract."""
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class CompletionResult:
    content: str
    tool_calls: list[dict] = field(default_factory=list)
    finish_reason: str | None = None
    usage: dict = field(default_factory=dict)


class CompletionError(Exception):
    def __init__(self, message: str, *, retryable: bool = False):
        super().__init__(message)
        self.retryable = retryable


class CompletionTimeout(CompletionError):
    def __init__(self):
        super().__init__("Model request timed out", retryable=True)


class CompletionClient(Protocol):
    def complete(self, payload: dict, *, role: str = "main",
                 timeout: float = 120.0, on_preview=None) -> CompletionResult: ...
