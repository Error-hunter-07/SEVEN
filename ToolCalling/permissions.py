"""Application policy. Model-generated arguments cannot carry approval decisions."""
from contextvars import ContextVar
from dataclasses import dataclass
from enum import IntEnum
import json
import time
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
    "scratchpad.session": Level.SAFE, "memory.recall": Level.READ,
    "memory.explicit": Level.READ, "utility.compute": Level.SAFE,
    "system.read": Level.READ, "audio.read": Level.READ,
    "clipboard.read": Level.SENSITIVE, "clipboard.write": Level.MODIFY,
    "application.launch": Level.MODIFY, "folder.open": Level.MODIFY,
    "url.open": Level.MODIFY, "audio.control": Level.MODIFY,
    "notification.show": Level.MODIFY, "filesystem.delete": Level.DESTRUCTIVE,
    "filesystem.read": Level.SENSITIVE, "filesystem.write": Level.MODIFY,
    "personal.read": Level.SENSITIVE, "personal.write": Level.MODIFY,
    "developer.read": Level.SENSITIVE, "network.wikipedia": Level.SENSITIVE,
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


def authorize(tool, args, turn_id):
    decision = evaluate(tool)
    if decision != "ask":
        return decision == "allow"
    callback = approver.get()
    if not callback or not turn_id:
        return False
    target = json.dumps(args, sort_keys=True, ensure_ascii=False, allow_nan=False)
    request = Approval(uuid4().hex, str(turn_id), tool.name, tool.capability,
                       target, time.monotonic() + 60)
    try:
        return callback(request) is True and time.monotonic() < request.expires and evaluate(tool) == "ask"
    except Exception:
        return False
