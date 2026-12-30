"""Local item mutations use the same SQLite receipt transaction as existing tasks."""

import json

from Database import personal_items_db_client as items

from . import productivity as p
from .extensions import expose


def _update(kind, item_id, text):
    p.validate(kind, {"item_id": item_id, "text": text})
    return items.update(kind, item_id, text)


@expose("update task|edit task|task", "change")
def update_task(item_id: int, text: str):
    """Change active task text by ID."""
    return _update("task", item_id, text)


@expose("note|edit note", "change")
def update_note(item_id: int, text: str):
    """Change note text by ID."""
    return _update("note", item_id, text)


@expose("delete note|remove note", "destructive")
def delete_note(item_id: int):
    """Delete a note by ID. Copies may remain in history."""
    from ToolCalling.execution import budget

    state = budget.get()
    return items.delete(
        item_id, state.approved_targets[("delete_note", item_id)] if state else None
    )


@expose("recurring|daily|weekly|every", "change")
def create_recurring_reminder(text: str, at: str, days: int = 1):
    """Repeat every 1 or 7 days from a future ISO timestamp with UTC offset."""
    if days not in (1, 7):
        raise ValueError("Daily or weekly")
    p.validate("reminder", {"at": at, "text": text})
    return p._add("repeat" + str(days), text, p.datetime.fromisoformat(at).timestamp())


@expose("snooze|postpone", "change")
def snooze_reminder(item_id: int, minutes: int):
    """Reschedule a pending or submitted notification from now."""
    p.validate("timer", {"minutes": minutes})
    return items.snooze(item_id, minutes)


@expose("checklist|check list", "change")
def create_checklist(title: str, lines: str):
    """Create up to ten tasks from newline-separated checklist entries."""
    entries = [title + ": " + s.strip() for s in lines.splitlines() if s.strip()]
    if not 1 <= len(entries) <= 10 or max(map(len, entries)) > 500:
        raise ValueError("Invalid checklist")
    return [p.create_task(text).record_id for text in entries]


@expose("pomodoro|focus timer", "change")
def pomodoro_start(minutes: int = 25):
    """Start a focus timer with a break notification."""
    p.validate("timer", {"minutes": minutes})
    return p.start_timer(minutes, "Focus interval complete. Take a break.")


def _step(name, args):
    from ToolCalling.execution import current
    from ToolCalling.tool_executor import execute_tool_calls

    call = {
        "id": "step",
        "type": "function",
        "function": {"name": name, "arguments": json.dumps(args)},
    }
    result = json.loads(
        execute_tool_calls(
            native_tool_calls=[call],
            allowed_tool_names={name},
            turn_id=current.get().turn_id,
        )["step"]
    )

    from ToolCalling.execution import budget

    state = budget.get()
    if state and state.receipt:
        state.receipt(name, result["status"])
    return result


@expose("briefing|daily overview")
def get_daily_briefing(city: str = ""):
    """Read pending tasks and reminders. Optionally request weather separately."""
    rows = items.briefing()
    data = {
        "items": [(k, t, p._display(d)) for k, t, d in rows],
        "weather": _step("get_weather", {"city": city}) if city else None,
    }

    weather = data["weather"]
    if weather and weather["status"] != "succeeded":
        from ToolCalling.tool_result import ToolResult

        return ToolResult(
            weather["status"],
            "Weather unavailable",
            data=data,
            error_code=weather.get("error_code"),
        )
    return data


def _steps(steps):
    from ToolCalling.argument_validator import normalize
    from ToolCalling.tool_catalog import registry

    calls = json.loads(steps)
    if not isinstance(calls, list) or not 1 <= len(calls) <= 5:
        raise ValueError("Use 1–5 steps")
    for call in calls:
        name = call["tool"]
        if name not in {
            "open_application",
            "open_folder",
            "list_items",
            "start_timer",
            "set_volume",
            "media_play_pause",
            "pomodoro_start",
        }:
            raise ValueError("Unsupported routine step")
        yield name, normalize(registry.get_tool(name), call.get("arguments", {}))


@expose("routine|workflow", "change")
def create_routine(title: str, steps: str):
    """Save JSON array of tool/arguments objects for apps, folders, list_items, timers, volume or playback."""
    list(_steps(steps))
    if not 1 <= len(title) <= 80 or len(steps) > 1000:
        raise ValueError("Routine too long")
    return p._add("routine", json.dumps([title, steps]))


@expose("routine|workflow", "change")
def run_routine(item_id: int):
    """Run saved steps with individual policy checks. Stop at first refusal."""
    from ToolCalling.tool_result import ToolResult

    row = items.routine(item_id)
    if not row:
        raise ValueError("Unknown routine ID")
    _title, steps = json.loads(row[0])
    results = []
    from ToolCalling.execution import current, step_id

    for index, (name, args) in enumerate(list(_steps(steps))):
        if current.get():
            current.get().check()
        token = step_id.set((item_id, index))
        try:
            result = _step(name, args)
        finally:
            step_id.reset(token)
        results.append((name, result["status"], result.get("data")))
        if result["status"] != "succeeded":
            return ToolResult(
                result["status"],
                "Stopped at " + name,
                data=results,
                error_code=result.get("error_code"),
                record_id=result.get("record_id"),
            )
    return results
