"""Desktop effects cannot participate in the SQLite transaction."""
from Database import local_db
from ToolCalling.tool_result import ToolResult


class ExternalAction:
    def execute(self, key, turn_id, invoke, save):
        result = invoke()
        with local_db.atomic_transaction():
            save(result)
        return result

    def reconcile(self, key):
        # A crash can occur after OS dispatch but before receipt persistence.
        return ToolResult("unknown", "Verify the desktop action before retrying.")
