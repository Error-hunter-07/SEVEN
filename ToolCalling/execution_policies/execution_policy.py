"""Contract for persistent actions with different recovery guarantees."""
from typing import Callable, Protocol
from ToolCalling.tool_result import ToolResult

Invoke = Callable[[], ToolResult]
SaveReceipt = Callable[[ToolResult], None]


class ExecutionPolicy(Protocol):
    def execute(self, key: str, turn_id: str, invoke: Invoke, save: SaveReceipt) -> ToolResult:
        """Run a claimed action and persist its outcome."""
        ...

    def reconcile(self, key: str) -> ToolResult:
        """Verify an interrupted action without reissuing it."""
        ...
