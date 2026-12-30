"""Local notes, tasks and one-shot reminders. Writes join the receipt transaction."""
from datetime import datetime
import time
from Database import personal_items_db_client as items
from ToolCalling.tool_result import ToolResult, failure


def validate(name, args):
    if "text" in args and not 1 <= len(args["text"].strip()) <= 500:
        raise ValueError("Use 1 to 500 characters")
    if "minutes" in args and not 1 <= args["minutes"] <= 525600:
        raise ValueError("Use 1 to 525600 minutes")
    if "item_id" in args and not 1 <= args["item_id"] < 2**63:
        raise ValueError("Invalid item ID")
    if "at" in args:
        instant = datetime.fromisoformat(args["at"])
        if instant.tzinfo is None or instant.timestamp() <= time.time():
            raise ValueError("Use a future ISO time with UTC offset")


def _add(kind, text, due=None):
    item_id = items.add(kind, text, due)
    return ToolResult("succeeded", f"Created {kind}.", record_id=str(item_id),
                      data={"id":item_id, "due":_display(due)})


def _display(timestamp):
    return datetime.fromtimestamp(timestamp).astimezone().isoformat(timespec="seconds") if timestamp else None


def create_note(text: str):
    return _add("note", text)


def create_task(text: str):
    return _add("task", text)


def create_reminder(text: str, at: str):
    validate("create_reminder", {"at":at})
    return _add("reminder", text, datetime.fromisoformat(at).timestamp())


def start_timer(minutes: int, text: str = "Timer finished"):
    return _add("timer", text, time.time() + minutes * 60)


def list_items(query: str = "", before_id: int = 0):
    rows = items.search(query,before_id)
    return [dict(id=i,kind=k,text=t,due=_display(d),state=s) for i,k,t,d,s in rows]


def _finish(item_id, kind, state):
    if items.finish(item_id, kind, state) != 1:
        return failure("NOT_ACTIVE", "No matching active item.")
    return ToolResult("succeeded", state, record_id=str(item_id))


def complete_task(item_id: int):
    return _finish(item_id,"task","completed")


def cancel_reminder(item_id: int):
    return _finish(item_id,"reminder","cancelled")
