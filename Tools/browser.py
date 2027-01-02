"""Optional, independently approved browser read. No Playwright import at startup."""
import json
from pathlib import Path
import subprocess
import sys
import time

import psutil

from ToolCalling.execution import current
from ToolCalling.tool_result import failure
from .browser_worker import validate_url
from .extensions import expose
from .internet import _result


def _stop(process):
    # Kill only descendants of this call's worker. Never target other
    # Chromium processes or the user's normal browser session.
    try:
        children = psutil.Process(process.pid).children(recursive=True)
    except psutil.NoSuchProcess:
        children = []
    for child in reversed(children):
        try:
            child.kill()
        except psutil.NoSuchProcess:
            pass
    process.kill()
    process.wait(timeout=2)


def _run(url):
    ctx = current.get()
    deadline = min(time.monotonic() + 18, ctx.deadline if ctx else float("inf"))
    if ctx:
        ctx.check()
    # Send the target over stdin so it never appears in process listings.
    process = subprocess.Popen(
        [sys.executable, "-m", "Tools.browser_worker"],
        cwd=Path(__file__).resolve().parents[1], stdin=subprocess.PIPE,
        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        payload = json.dumps({"url": url}).encode()
        while time.monotonic() < deadline:
            if ctx:
                ctx.check()
            try:
                output, _ = process.communicate(payload, timeout=.2)
                if ctx:
                    ctx.check()
                if time.monotonic() >= deadline:
                    raise TimeoutError
                return json.loads(output)
            except subprocess.TimeoutExpired:
                payload = None
        raise TimeoutError
    finally:
        if process.poll() is None:
            _stop(process)


@expose("browser|browse|render|javascript|dynamic page|chromium|website|webpage|ब्राउज़र")
def browse_page(url: str):
    """Read visible text and links from a public JavaScript page in Chromium. Allows same-origin GETs."""
    validate_url(url)
    try:
        result = _run(url)
    except InterruptedError:
        return failure("CANCELLED", "Browser read cancelled.")
    except TimeoutError:
        return failure("TIMEOUT", "Browser read timed out.", retryable=True)
    except (OSError, ValueError, subprocess.SubprocessError):
        return failure("UNAVAILABLE", "Browser worker could not return a page.")
    if result.get("error") == "NOT_INSTALLED":
        return failure("NOT_INSTALLED", "Install requirements-browser.txt and run python -m playwright install --only-shell chromium.")
    messages = {
        "REDIRECT_BLOCKED": "The page redirected. Please provide the destination HTTPS URL.",
        "HTTP_ERROR": "The site returned an unsuccessful HTTP status.",
        "UNSUPPORTED_DOCUMENT": "Chromium reads HTML pages only. Downloads are blocked.",
        "UNSUPPORTED_ENCODING": "The server returned an unsupported content encoding.",
        "PAGE_TOO_LARGE": "The page exceeded the document size limit.",
        "BLOCKED_HOST": "The address did not resolve to a public host.",
        "DNS_ERROR": "The browser could not resolve the hostname.",
        "TIMEOUT": "Browser navigation timed out.",
    }
    code = result.get("error")
    if code in messages:
        return failure(code, messages[code], retryable=code in {"TIMEOUT", "DNS_ERROR"})
    if "data" not in result:
        return failure("UNAVAILABLE", "Could not render this public HTTPS page. Redirects and downloads are blocked.")
    data = result["data"]
    if not data["text"] and not data["links"]:
        return failure("NO_RESULTS", "The rendered page had no readable text or links.")
    # Never clip URLs in the middle. Budget for JSON escaping and receipt metadata.
    def size():
        return len(json.dumps([url, data], ensure_ascii=False))

    # Preserve room for at least one complete link alongside the excerpt.
    while len(data["links"]) > 1 and size() > 1570:
        data["links"].pop()
    while data["text"] and size() > 1570:
        data["text"] = data["text"][:-64]
    if not data["text"] and not data["links"]:
        return failure("NO_RESULTS", "No readable excerpt fit the response budget.")
    return _result(url, data)
