"""Commit SQLite mutations together with their receipts."""
from Database import local_db
from ToolCalling.tool_result import ToolResult
from .execution_policy import Invoke, SaveReceipt


class _Rejected(Exception):
    def __init__(self, result: ToolResult):
        self.result = result


class SQLiteWritePolicy:
    def execute(self, key: str, turn_id: str, invoke: Invoke, save: SaveReceipt) -> ToolResult:
        try:
            with local_db.atomic_transaction():
                result = invoke()
                if result.status != "succeeded":
                    raise _Rejected(result)
                save(result)
        except _Rejected as error:
            result = error.result
            with local_db.atomic_transaction():
                save(result)
        return result

    def reconcile(self, key: str) -> ToolResult:
        return ToolResult("failed", "Write was not committed.")
