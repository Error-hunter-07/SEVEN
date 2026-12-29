"""Route replies during a paused turn while keeping agent work serial."""
from collections import deque
import json
from queue import Queue, Empty
from threading import Thread
import time


class Commands:
    def __init__(self, source, emit):
        self.emit = emit
        self.pending = deque()
        self.lines = Queue(maxsize=64)

        def read():
            try:
                for line in source:
                    self.lines.put(line)
            finally:
                self.lines.put(None)

        Thread(target=read, daemon=True).start()

    def __iter__(self):
        while True:
            line = self.pending.popleft() if self.pending else self.lines.get()
            if line is None:
                return
            yield line

    def prompt(self, req, reusable):
        from ToolCalling.approval import describe
        self.emit(kind="approval", id=req.id, tool=req.name, target=describe(req), reusable=reusable)
        while time.monotonic() < req.expires:
            try:
                line = self.lines.get(timeout=max(0, req.expires - time.monotonic()))
            except Empty:
                break
            if line is None:
                self.lines.put(None)
                break
            try:
                response = json.loads(line)
            except ValueError:
                continue
            if not isinstance(response, dict):
                continue
            if response.get("kind") == "approval":
                if response.get("id") == req.id:
                    return response.get("decision")
            elif len(self.pending) < 64:
                self.pending.append(line)
            else:
                break
        return "deny"
