"""Short-lived Playwright renderer. The only input is one approved public URL."""
import json
import re
import sys
from urllib.parse import urlsplit

from . import public_http


def validate_url(url):
    # Require an unambiguous DNS name in the approval UI and in Chromium.
    host = public_http.public_host(url)
    if (not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", host)
            or host.endswith((".localhost", ".local", ".internal"))
            or urlsplit(url).hostname != host or len(url) > 512 or " " in url):
        raise ValueError("Use an encoded public HTTPS URL with a DNS hostname")
    return host


class PageFailure(Exception):
    """Only allow-listed diagnostics cross the worker boundary."""


def failure_code(exc):
    message = str(exc)
    if message.startswith("Provider returned HTTP "):
        return "REDIRECT_BLOCKED" if message.startswith("Provider returned HTTP 3") else "HTTP_ERROR"
    if "Executable doesn't exist" in message:
        return "NOT_INSTALLED"
    if isinstance(exc, TimeoutError) or type(exc).__name__ in {"TimeoutError", "ReadTimeoutError", "ConnectTimeoutError"}:
        return "TIMEOUT"
    return {"Unsupported document": "UNSUPPORTED_DOCUMENT",
            "Unsupported response encoding": "UNSUPPORTED_ENCODING",
            "Response exceeds browser budget": "PAGE_TOO_LARGE",
            "Public hosts only": "BLOCKED_HOST"}.get(message, "UNAVAILABLE")


class PageBudget:
    """One DNS resolution, one document and a small same-origin resource budget."""

    def __init__(self, url):
        self.host = validate_url(url)
        try:
            self.ip = public_http.resolve(self.host)
        except OSError as exc:
            raise PageFailure("DNS_ERROR") from exc
        self.url = url
        self.remaining = 4_000_000
        self.requests = 0
        self.blocked = 0

    def read(self, url, method, kind):
        if (method != "GET" or kind not in {"document", "script", "stylesheet", "fetch", "xhr"}
                or (kind == "document") != (self.requests == 0)
                or public_http.public_host(url) != self.host
                or self.requests >= 12 or self.remaining <= 0):
            raise ValueError("Outside approved page budget")
        # Serve the exact approved URL for the first navigation. Page code
        # cannot redirect the worker or supply headers, cookies or request bodies.
        if self.requests == 0:
            url = self.url
        self.requests += 1
        # Reserve capacity before I/O. A partial or oversized response must
        # not leave the entire byte budget available to the next request.
        allowance = min(self.remaining, 1_500_000)
        self.remaining -= allowance
        body, headers = public_http.get(url, self.host, self.ip, limit=allowance, strict=True)
        self.remaining += allowance - len(body)
        content_type = headers.get("Content-Type", "")
        if ("attachment" in headers.get("Content-Disposition", "").lower()
                or (kind == "document" and content_type.split(";")[0].strip().lower() != "text/html")):
            raise ValueError("Unsupported document")
        # Preserve provider restrictions without accepting Set-Cookie, Refresh
        # or Link headers that could start new browser activity.
        safe = {k: headers[k] for k in ("Content-Type", "Content-Security-Policy",
                "X-Content-Type-Options") if k in headers}
        return body, safe


def extract(page):
    # Fixed application code only. Clip inside Chromium before transferring DOM data.
    data = page.evaluate("""() => {
        const main = document.querySelector('article,main') || document.body;
        return {
            title: document.title.slice(0, 96),
            text: main.innerText.trim().slice(0, 1000),
            links: Array.from(main.querySelectorAll('a[href]')).slice(0, 30)
                .map(a => [a.innerText.trim().slice(0, 48), a.href.slice(0, 513)])
        };
    }""")
    # Keep complete destinations within the existing 2,000-character receipt.
    links = data.pop("links")
    data["links"] = []
    for label, href in links:
        try:
            validate_url(href)
        except ValueError:
            continue
        if label and len(href) <= 240 and href not in data["links"]:
            data["links"].append(href)
        if len(data["links"]) == 4:
            break
    return data


def render(engine, url):
    budget = PageBudget(url)
    # Offline context plus a dead proxy confines network traffic to our
    # intercepted, pinned fetches. No user profile, extensions or GPU required.
    browser = engine.chromium.launch(
        headless=True, chromium_sandbox=True, timeout=7000,
        proxy={"server": "http://127.0.0.1:1", "bypass": "<-loopback>"},
        args=["--disable-gpu", "--disable-background-networking",
              "--force-webrtc-ip-handling-policy=disable_non_proxied_udp",
              "--host-resolver-rules=MAP * ~NOTFOUND"],
    )
    try:
        context = browser.new_context(offline=True, accept_downloads=False, service_workers="block")
        context.route_web_socket("**/*", lambda ws: ws.close())
        page = context.new_page()
        page.set_default_timeout(8000)
        context.on("page", lambda popup: popup.close())

        document_error = None

        def intercept(route):
            nonlocal document_error
            request = route.request
            try:
                if request.frame != page.main_frame:
                    raise ValueError("Unexpected frame")
                body, headers = budget.read(request.url, request.method, request.resource_type)
            except Exception as exc:
                if request.resource_type == "document" and request.frame == page.main_frame:
                    document_error = failure_code(exc)
                budget.blocked += 1
                route.abort()
                return
            route.fulfill(status=200, headers=headers, body=body)

        context.route("**/*", intercept)
        try:
            page.goto(url, wait_until="domcontentloaded")
        except Exception as exc:
            if document_error:
                raise PageFailure(document_error) from exc
            raise
        # Allow a short interval for asynchronous DOM updates. The parent
        # enforces the total deadline even for stalled DNS or hostile scripts.
        page.wait_for_timeout(900)
        data = extract(page)
        data["blocked_requests"] = budget.blocked
        return data
    finally:
        browser.close()


def main():
    # stdout is a single JSON response. Never return browser logs, exception
    # strings or URLs from failed subrequests to the model.
    try:
        from playwright.sync_api import sync_playwright
        url = json.load(sys.stdin)["url"]
        with sync_playwright() as engine:
            result = {"data": render(engine, url)}
    except ImportError:
        result = {"error": "NOT_INSTALLED"}
    except PageFailure as exc:
        result = {"error": exc.args[0]}
    except Exception as exc:
        result = {"error": failure_code(exc)}
    print(json.dumps(result))


if __name__ == "__main__":
    main()
