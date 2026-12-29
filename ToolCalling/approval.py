"""Only low-impact exact targets can be remembered across turns."""
import json
from pathlib import Path
from contextlib import contextmanager
import time
from .permissions import approver


def describe(req):
    if req.name == "set_volume":
        return f"Set system volume to {json.loads(req.target)['percent']}%? Mute stays unchanged."
    # A read with no arguments still has a real privacy impact.
    if req.capability == "clipboard.read":
        return "Share up to 1,200 clipboard characters with SEVEN. Text may enter chat history and memory."
    if req.capability == "url.open":
        return "Launch your browser and contact this address? " + req.target
    if req.capability.startswith("filesystem."):
        return "SEVEN workspace (~/.seven/workspace) · " + req.target
    if req.capability == "network.wikipedia":
        return "Send these public search terms to Wikipedia? " + req.target
    if req.capability == "developer.read":
        return "Share SEVEN repository metadata with the local chat and its history?"
    return req.target


class Grants:
    def __init__(self, path=None):
        self.path = path or Path.home() / ".seven" / "tool-grants.json"
        self.session = set()

    def reset(self):
        self.session.clear()
        self.path.unlink(missing_ok=True)

    def decide(self, req, prompt):
        key = json.dumps([1, req.capability, req.name, req.target])
        reusable = req.capability in {"application.launch", "audio.control", "folder.open"}
        saved = set()
        if reusable:
            if self.path.exists():
                saved = set(json.loads(self.path.read_text(encoding="utf8")))
            if key in self.session or key in saved:
                return True
        choice = prompt(req, reusable)
        if time.monotonic() >= req.expires:
            return False
        if choice == "timeout":
            raise TimeoutError
        if choice == "disconnected":
            raise ConnectionError("Approval window disconnected")
        if reusable and choice == "session":
            self.session.add(key)
        elif reusable and choice == "always":
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(sorted(saved | {key})), encoding="utf8")
            tmp.replace(self.path)
        else:
            return choice == "once"
        return True

    @contextmanager
    def bind(self, prompt):
        token = approver.set(lambda req: self.decide(req, prompt))
        try:
            yield
        finally:
            approver.reset(token)


def cli_prompt(req, reusable):
    choices = "once/session/always" if reusable else "once"
    print(f"Allow {req.name} {ascii(describe(req))}? Expires in 60 seconds.")
    return input(f"Type {choices} to allow, Enter to deny: ").strip()
