"""Route replies during a paused turn while keeping agent work serial."""
from collections import deque
import json
from queue import Queue, Empty
from threading import Thread
import time
import logging

log = logging.getLogger(__name__)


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
        log.info("Prompting for %s", req.name)
        self.emit(kind="approval", id=req.id, tool=req.name, target=describe(req), reusable=reusable, risk=req.capability)
        try:
            decision = self._wait(req)
            log.info("Approval %s: %s", req.name, decision)
            if decision == "once" and req.name in {
                "capture_screen","capture_window","extract_screen_text","analyze_screen","describe_error"
            }:
                import sys
                if sys.platform=="win32":
                    import win32gui
                    # The client removes its floating popup after a decision.
                    # Fail closed if Windows still reports it as visible.
                    until=min(req.expires,time.monotonic()+2)
                    while win32gui.FindWindow(None,"SEVEN · Permission required"):
                        if time.monotonic()>=until:
                            return "timeout"
                        time.sleep(0.03)
            return decision
        finally:
            self.emit(kind="approval_closed", id=req.id)

    def _wait(self, req):
        while time.monotonic() < req.expires:
            try:
                line = self.lines.get(timeout=max(0, req.expires - time.monotonic()))
            except Empty:
                return "timeout"
            if line is None:
                self.lines.put(None)
                return "disconnected"
            try:
                response = json.loads(line)
            except ValueError:
                continue
            if not isinstance(response, dict):
                continue
            if response.get("kind") == "approval":
                if response.get("id") == req.id:
                    choice = response.get("decision")
                    return choice if choice in ("once", "session", "always", "block_site") else "deny"
            elif len(self.pending) < 64:
                self.pending.append(line)
            else:
                return "deny"
        return "timeout"
