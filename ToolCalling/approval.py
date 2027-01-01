"""Only low-impact exact targets can be remembered across turns."""
import json
from pathlib import Path
from contextlib import contextmanager
import time
from .permissions import approver


def describe(req):
    if req.capability == "turn.extend":
        return req.target
    if req.capability.startswith("extension."):
        from .tool_catalog import registry
        tool = registry.get_tool(req.name)
        return f"{tool.description} · {req.target}"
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
        self.handles = {}
        self.blocked_sites = set()

    def _saved(self):
        if not self.path.exists():
            return set()
        return set(json.loads(self.path.read_text(encoding="utf8")))

    def _save(self, keys):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(sorted(keys)), encoding="utf8")
        tmp.replace(self.path)

    def entries(self):
        # Opaque IDs bind a revoke click to the exact displayed grant.
        from uuid import uuid4
        saved = self._saved()
        self.handles = {uuid4().hex: key for key in sorted(saved | self.session)}
        rows = []
        for handle, key in self.handles.items():
            _, _, name, target = json.loads(key)
            rows.append(dict(id=handle, tool=name, target=target,
                             scope="Always" if key in saved else "Session"))
        return rows

    def revoke(self, handle):
        key = self.handles.pop(handle)
        saved = self._saved()
        if key in saved:
            self._save(saved - {key})
        self.session.discard(key)

    def reset(self):
        self.handles.clear()
        self.session.clear()
        self.blocked_sites.clear()
        self.path.unlink(missing_ok=True)

    def decide(self, req, prompt):
        key = json.dumps([1, req.capability, req.name, req.target])
        reusable = req.capability in {"application.launch", "audio.control", "folder.open"}
        saved = set()
        if reusable:
            saved = self._saved()
            if key in self.session or key in saved:
                return True
        site = None
        # Switching between static and rendered reads must not bypass a site block.
        if req.name in {"read_webpage", "browse_page"}:
            from urllib.parse import urlsplit
            site = urlsplit(json.loads(req.target)["url"]).hostname
            if not site:
                return False
            site = site.encode("idna").decode().rstrip(".").lower()
            if site in self.blocked_sites:
                return False
        choice = prompt(req, reusable)
        if time.monotonic() >= req.expires:
            return False
        if site and choice == "block_site":
            self.blocked_sites.add(site)
            return False
        if choice == "timeout":
            raise TimeoutError
        if choice == "disconnected":
            raise ConnectionError("Approval window disconnected")
        if reusable and choice == "session":
            self.session.add(key)
        elif reusable and choice == "always":
            self._save(saved | {key})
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
    import sys
    print(f"Type {choices} to allow, Enter to deny: ",end="",flush=True)
    if sys.platform=="win32":
        import msvcrt
        if not sys.stdin.isatty():
            return "disconnected"
        chars=[]
        while time.monotonic()<req.expires:
            if not msvcrt.kbhit():
                time.sleep(0.04)
                continue
            key=msvcrt.getwch()
            if key in ("\r","\n"):
                print()
                return "".join(chars).strip()
            if key in ("\x03","\x1a"):
                return "disconnected"
            if key=="\b" and chars:
                chars.pop()
                print("\b \b",end="",flush=True)
            elif key.isprintable():
                chars.append(key)
                print(key,end="",flush=True)
        print()
        return "timeout"
    import select
    if not select.select([sys.stdin],[],[],max(0,req.expires-time.monotonic()))[0]:
        if sys.stdin.isatty():
            import termios
            termios.tcflush(sys.stdin,termios.TCIFLUSH)
        return "timeout"
    line=sys.stdin.readline()
    return line.strip() if line else "disconnected"
