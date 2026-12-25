"""Journal persistent writes. Never repeat a mutation with an uncertain outcome."""
import json
from Database import local_db, turn_journal as journal
from ToolCalling.results import ToolResult, failure
from MemoryManagement.semantic_memory import promotion

WORKING = "add_scratchpad_memory_update"
SEMANTIC = "store_semantic_memory"


def execute(turn_id, call, invoke):
    name = call["tool"]
    key, previous = journal.claim(turn_id, name, call["arguments"])
    if previous:
        return previous["result"] or ToolResult("unknown", "Check interrupted write before retrying.").encode()

    if name == SEMANTIC and not promotion.explicit_request(journal.query_for(turn_id)):
        result = failure("SCOPE", "Direct semantic saves require an explicit long-term memory request.")
    elif name == WORKING:
        try:
            with local_db.atomic_transaction() as conn:
                result = invoke(call)
                if result.status != "succeeded":
                    raise Rejected(result)
                journal.record(conn, key, result.status, result.encode())
                return result.encode()
        except Rejected as exc:
            result = exc.result
    else:
        from MemoryManagement.semantic_memory.write_identity import execution_id
        token = execution_id.set(key)
        try:
            result = invoke(call)
        finally:
            execution_id.reset(token)
        if result.error_code == "EXECUTION_ERROR":
            result = ToolResult("unknown", "Semantic write needs verification.")
    with local_db.atomic_transaction() as conn:
        journal.record(conn, key, result.status, result.encode())
    return result.encode()


class Rejected(Exception):
    def __init__(self, result):
        self.result = result


def reconcile(turn_id):
    """SQLite writes and receipts commit together. Check external writes by ID."""
    from Database import chroma_db
    outcomes = []
    for action in journal.actions(turn_id):
        status = action["status"]
        if status in {"running", "pending", "unknown"}:
            result = ToolResult("failed", "Write was not committed.")
            if action["name"] == SEMANTIC and status != "pending":
                db = chroma_db.semantic_memory_db
                row = db.get(action["id"]) if db is not None else None
                result = (ToolResult("succeeded", "Memory verified.", record_id=action["id"])
                          if row else ToolResult("unknown", "Could not verify semantic write."))
            with local_db.atomic_transaction() as conn:
                journal.record(conn, action["id"], result.status, result.encode())
        else:
            result = ToolResult(**json.loads(action["result"]))
        outcomes.append(f"{action['name']}: {result.status} {result.record_id or ''}".strip())
    return "\n".join(outcomes)
