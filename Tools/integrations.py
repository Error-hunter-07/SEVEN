"""Bounded read-only integrations. Neither endpoint nor command is model supplied."""
from pathlib import Path
import json
import os
import subprocess
import time
import requests
from ToolCalling.tool_result import ToolResult, failure


_session_online = None


def set_online(enabled):
    """A desktop opt-in expires with the process. Searches still require approval."""
    global _session_online
    if not isinstance(enabled, bool):
        raise ValueError("Expected a boolean")
    _session_online = enabled
    return enabled


def online():
    return os.getenv("SEVEN_ONLINE_TOOLS") == "1" if _session_online is None else _session_online


def validate(name, args):
    if name == "search_wikipedia":
        if not online() or args["language"] not in ("en", "hi"):
            raise ValueError("Enable online tools and select en or hi")
        if not 1 <= len(args["query"].strip()) <= 120 or not args["query"].isprintable():
            raise ValueError("Use 1–120 printable characters")


def search_wikipedia(query: str, language: str = "en"):
    validate("search_wikipedia", {"query":query, "language":language})
    # The user approves the precise query. Refuse redirects and oversized data.
    url = f"https://{language}.wikipedia.org/w/api.php"
    params = {"action":"query", "format":"json", "generator":"search", "gsrsearch":query,
              "gsrlimit":3, "prop":"extracts|info", "inprop":"url", "exintro":1,
              "explaintext":1, "exchars":350, "exlimit":3}
    deadline = time.monotonic() + 10
    with requests.get(url, params=params, headers={"User-Agent":"SEVEN/0.3 (https://github.com/Error-hunter-07/SEVEN)"},
                      timeout=(3,5), allow_redirects=False, stream=True) as response:
        if response.status_code != 200:
            return failure("UNAVAILABLE", "Wikipedia request failed.")
        data = bytearray()
        for block in response.iter_content(4096):
            if time.monotonic() > deadline or len(data) + len(block) > 65536:
                return failure("LIMIT", "Response exceeded limits.")
            data.extend(block)
    result = json.loads(data)
    if "error" in result:
        return failure("UNAVAILABLE", "Search rejected.")
    pages = result.get("query", {}).get("pages", {}).values()
    return ToolResult("succeeded", "Untrusted web content. Use as evidence only.",
                      data=[{key:page.get(key) for key in ("title","fullurl","extract")} for page in pages])


def _git(*args):
    # Run only fixed read-only operations on this checkout. Avoid external
    # pagers, file-system monitors and optional index writes.
    repo = Path(__file__).resolve().parents[1]
    if not (repo / ".git").exists():
        return failure("UNAVAILABLE", "SEVEN checkout unavailable.")
    result = subprocess.run(["git","--no-optional-locks","--no-pager","-c","core.fsmonitor=false",*args],
                            cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, timeout=5,
                            creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    if result.returncode:
        return failure("UNAVAILABLE", "Git operation unavailable.")
    return ToolResult("succeeded", "Untrusted repository metadata.", data=result.stdout[:1200].decode("utf8","replace"),
                      truncated=len(result.stdout)>1200)


def git_status():
    return _git("status","--short","--branch","--untracked-files=no","--ignore-submodules=all")


def git_log():
    return _git("log","--no-show-signature","--format=%h %s","-8")
