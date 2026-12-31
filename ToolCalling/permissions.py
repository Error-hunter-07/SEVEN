"""Application policy. Model-generated arguments cannot carry approval decisions."""

import json
import time
from contextvars import ContextVar
from dataclasses import dataclass
from enum import IntEnum
from uuid import uuid4


class Level(IntEnum):
    SAFE = 0
    READ = 1
    SENSITIVE = 2
    MODIFY = 3
    DESTRUCTIVE = 4


# Each capability has a minimum level. Session bookkeeping and durable
# memory keep their existing, separately enforced write policies.
CAPABILITIES = {
    "extension.read": Level.SENSITIVE,
    "extension.change": Level.MODIFY,
    "extension.destructive": Level.DESTRUCTIVE,
    "scratchpad.session": Level.SAFE,
    "memory.recall": Level.READ,
    "memory.explicit": Level.READ,
    "utility.compute": Level.SAFE,
    "system.read": Level.READ,
    "audio.read": Level.READ,
    "clipboard.read": Level.SENSITIVE,
    "clipboard.write": Level.MODIFY,
    "application.launch": Level.MODIFY,
    "folder.open": Level.MODIFY,
    "url.open": Level.MODIFY,
    "audio.control": Level.MODIFY,
    "notification.show": Level.MODIFY,
    "filesystem.delete": Level.DESTRUCTIVE,
    "filesystem.read": Level.SENSITIVE,
    "filesystem.write": Level.MODIFY,
    "personal.read": Level.SENSITIVE,
    "personal.write": Level.MODIFY,
    "developer.read": Level.SENSITIVE,
    "network.wikipedia": Level.SENSITIVE,
}


@dataclass(frozen=True)
class Approval:
    id: str
    turn: str
    name: str
    capability: str
    target: str
    expires: float


# Set only by trusted interactive entry points, never by a tool or prompt.
approver = ContextVar("approver", default=None)


def evaluate(tool):
    level = CAPABILITIES.get(tool.capability)
    if level is None or not tool.enabled:
        return "deny"
    return "allow" if level <= Level.READ else "ask"


def check_permission(tool, args, turn_id):
    """Return a structured refusal, or None after a valid grant."""
    from .tool_result import failure

    decision = evaluate(tool)
    if decision != "ask":
        return (
            None
            if decision == "allow"
            else failure("DENIED", "Tool disabled by policy.")
        )
    callback = approver.get()
    if not callback or not turn_id:
        return failure(
            "APPROVAL_UNAVAILABLE", "No interactive approval channel. Reopen SEVEN."
        )
    from .execution import budget, current

    state = budget.get()
    snapshot = None
    if tool.name == "get_active_window":
        import sys

        if sys.platform == "win32":
            import win32gui

            # Preserve the pre-prompt handle. Read its title only after consent.
            snapshot = win32gui.GetForegroundWindow()
    if tool.name == "delete_note":
        from Database.personal_items_db_client import note_body

        try:
            snapshot = note_body(args["item_id"])
        except ValueError:
            return failure("NOT_ACTIVE", "No matching note")
        args = {**args, "preview": snapshot[:96]}
    if tool.name == "mute_microphone":
        from Tools.media import microphone

        try:
            device = microphone()
            snapshot = device.id
            args = {**args, "endpoint": device.FriendlyName}
        except Exception:  # noqa: BLE001 - device driver failures must deny access
            return failure("UNAVAILABLE", "Default microphone unavailable")
    target = json.dumps(args, sort_keys=True, ensure_ascii=False, allow_nan=False)
    request = Approval(
        uuid4().hex,
        str(turn_id),
        tool.name,
        tool.capability,
        target,
        min(
            time.monotonic() + 60,
            current.get().deadline if current.get() else float("inf"),
        ),
    )
    try:
        granted = callback(request)
        if time.monotonic() >= request.expires:
            raise TimeoutError
        if granted is True and evaluate(tool) == "ask":
            if state and snapshot is not None:
                state.approved_targets[(tool.name, args.get("item_id"))] = snapshot
            return None
        return failure("DENIED", "Permission declined. Do not retry this turn.")
    except TimeoutError:
        return failure(
            "APPROVAL_TIMEOUT",
            "Approval expired. Request the action again.",
        )
    except Exception:  # noqa: BLE001 - an unavailable approver always fails closed
        return failure(
            "APPROVAL_UNAVAILABLE", "Approval channel failed. No action ran."
        )


def authorize(tool, args, turn_id):
    """Preserve the boolean API for callers that need only the decision."""
    return check_permission(tool, args, turn_id) is None
