"""Use stable Chroma identities to verify interrupted semantic writes."""
from Database import local_db
from Database.agent import agent_turns_db_client as turns
from MemoryManagement.semantic_memory.memory_promotion_policy import is_explicit_request
from MemoryManagement.semantic_memory.memory_write_context import execution_id
from ToolCalling.tool_result import ToolResult, failure
from .execution_policy import Invoke, SaveReceipt


class VectorWritePolicy:
    def execute(self, key: str, turn_id: str, invoke: Invoke, save: SaveReceipt) -> ToolResult:
        if not is_explicit_request(turns.get_turn_query(turn_id)):
            result = failure("SCOPE", "Direct semantic saves require an explicit long-term memory request.")
        else:
            token = execution_id.set(key)
            try:
                result = invoke()
            finally:
                execution_id.reset(token)
            if result.error_code == "EXECUTION_ERROR":
                result = ToolResult("unknown", "Semantic write needs verification.")
        with local_db.atomic_transaction():
            save(result)
        return result

    def reconcile(self, key: str) -> ToolResult:
        from Database import chroma_db
        from Database.memory import semantic_write_operations_db_client as journal
        operation = journal.get(key)
        if operation:
            if operation["status"] == "done":
                return ToolResult("succeeded", "Memory verified.", record_id=operation["memory_id"])
            return ToolResult("unknown", "Semantic operation incomplete.")
        db = chroma_db.semantic_memory_db
        if db is not None and db.get(key):
            return ToolResult("succeeded", "Memory verified.", record_id=key)
        return ToolResult("unknown", "Could not verify semantic write.")
