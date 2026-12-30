"""Scoped extensions share one registration path for external effects."""
from .tool_definition import Tool
from .execution_policies.external import ExternalAction
import sys
from .execution_policies.sqlite_write_policy import SQLiteWritePolicy
from Tools import workspace, productivity as p, integrations as api


def register(registry):
    from Tools.extensions import install
    install(registry)

    def add(module, fn, capability, description, tags, *, write=False, enabled=True, **params):
        registry.register(Tool(fn.__name__, description, params, fn,
                               (SQLiteWritePolicy() if module is p else ExternalAction()) if write else None,
                               domain=capability.split(".")[0], capability=capability,
                               tags=tuple(tags.split("|")), enabled=enabled, validate=module.validate))

    add(workspace, workspace.list_directory, "filesystem.read", "List SEVEN workspace text files.",
        "files|workspace|directory|फाइलें")
    add(workspace, workspace.read_file, "filesystem.read", "Read one SEVEN workspace text file.",
        "file|txt|md|फाइल", filename="Plain .txt or .md filename")
    add(workspace, workspace.create_file, "filesystem.write", "Create a new SEVEN workspace file without overwrite.",
        "file|txt|md|फाइल", write=True, filename="Plain .txt or .md filename", text="Up to 2000 characters")

    # Local item mutations share a transaction with their execution receipts.
    add(p, p.create_note, "personal.write", "Save a user note.", "note|नोट", write=True, text="Note")
    add(p, p.create_task, "personal.write", "Create a to-do item.", "task|todo|to-do|कार्य", write=True, text="Task")
    add(p, p.complete_task, "personal.write", "Complete an active task.", "complete|done|completed",
        write=True, item_id="Verified task ID")
    add(p, p.list_items, "personal.read", "Search newest ten notes, tasks, reminders and timers.",
        "tasks|notes|timers|reminders|complete|cancel|todo|to-do|नोट|कार्य", query="Optional substring", before_id="Use smallest previous ID for older results, zero for newest")
    add(p, p.start_timer, "personal.write", "Show a Windows toast after a delay.",
        "timer|minutes|remind|मिनट", enabled=sys.platform=="win32", write=True, minutes="Whole minutes", text="Notification")
    add(p, p.create_reminder, "personal.write", "Schedule a one-time Windows notification.",
        "remind|reminder|याद दिलाना", enabled=sys.platform=="win32", write=True, text="Message", at="Future ISO timestamp with offset")
    add(p, p.cancel_reminder, "personal.write", "Cancel an active reminder or timer.",
        "cancel|stop timer", write=True, item_id="Verified item ID")

    # External data is always one-time consent. No arbitrary endpoints or commands.
    add(api, api.git_log, "developer.read", "Latest eight SEVEN commit subjects.",
        "git|commit|commits|repository")
    add(api, api.git_status, "developer.read", "Current SEVEN branch and modified tracked files.",
        "git|branch|repository|working tree")
    add(api, api.search_wikipedia, "network.wikipedia", "Search English or Hindi Wikipedia.",
        "wikipedia|wiki|विकिपीडिया", enabled=api.online(), query="Public search terms", language="en or hi")
