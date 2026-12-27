from contextlib import contextmanager
from dataclasses import dataclass, field
from threading import Lock

from GlobalHelpers.logger import get_session_id, set_session_id
from MemoryManagement.shortterm_memory.scratchpad import Scratchpad, active_pad


@dataclass
class SessionContext:
    session_id: str
    messages: list = field(default_factory=list)
    pad: Scratchpad = field(default_factory=Scratchpad)
    turn_lock: Lock = field(default_factory=Lock)

    def append_message(self, message):
        self.messages.append(message)

    @contextmanager
    def bind(self):
        previous = get_session_id()
        token = active_pad.set(self.pad)
        set_session_id(self.session_id)
        try:
            yield self
        finally:
            active_pad.reset(token)
            set_session_id(previous)
