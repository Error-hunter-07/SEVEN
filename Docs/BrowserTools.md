# Chromium page reader

Use `browse_page(url)` to read a public JavaScript-rendered page and collect a short list of links. SEVEN runs the browser on demand in a separate worker. It does not attach to your usual browser or reuse its sign-ins.

## Setup

Use the same Python environment that starts SEVEN. The browser installation is optional.

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-browser.txt
.\.venv\Scripts\python.exe -m playwright install --only-shell chromium
```

Repeat the install command after changing Playwright versions. See [Playwright browser installation](https://playwright.dev/python/docs/browsers) for other environments. The reader requires Chromium sandbox support. If it cannot launch, check the browser installation and operating system sandbox support.

Open **Permissions → Browser** in the desktop app. Enable **Internet** separately if you want SEVEN to search for pages first. Each rendered page requires its own decision. Check the entire address before choosing **Allow once**. Avoid URLs containing account tokens, private document links or other sensitive values.

## Choosing a tool

| Request | Tool | Permission group |
| --- | --- | --- |
| Find public sources by topic | `web_search` | Internet |
| Read a static article | `read_webpage` | Internet |
| Render a page and list links | `browse_page` | Browser |

Try “Use Chromium to read https://example.com/ and show me the links.” For a JavaScript page, supply its final HTTPS address because redirects are disabled. A successful search or static read can make the browser tool available on the next decision. It never grants consent to open a result.

## Request lifecycle

1. [Discovery](ToolOrchestration.md) filters disabled groups. [Validation](../Tools/browser_worker.py) checks the address before approval without querying DNS.
2. [Grants](../ToolCalling/approval.py) checks shared site blocks and asks for the exact target. **Block site** applies to both static and rendered reads for that hostname.
3. [The handler](../Tools/browser.py) sends the address through stdin to a separate Python process. [The worker](../Tools/browser_worker.py) resolves the host once and opens a sandboxed Chromium context with direct networking disabled.
4. Playwright intercepts requests. [The HTTPS transport](../Tools/public_http.py) connects to the approved public IPv4 address and verifies TLS against the original hostname. Only the initial HTML document and same-origin GETs for scripts, styles and fetch/XHR data are eligible. Cookies and request headers from the page are not forwarded.
5. After DOM readiness the worker allows 900 ms for page updates. It extracts article or main text, falling back to body text. The result carries a title, up to 1,000 text characters, up to four complete public HTTPS link candidates and a count of blocked or failed requests. Links are unverified and never opened automatically. The receipt may shorten the excerpt or drop links to fit. A source card identifies the approved page.
6. Closing the browser ends the context. The parent monitors cancellation and an 18-second worker deadline. On interruption it targets only that worker and its descendants. Page content is untrusted evidence and may appear in answers and local memory.

## Limits and failure behavior

- One public HTTPS DNS name, default port 443, maximum URL length 512. Each invocation permits up to 12 fetches, 1.5 MB per resource and a 4 MB response budget.
- No automatic redirects, popups, additional frame documents, form submissions, downloads, WebSockets, service workers, personal profiles or model-provided JavaScript. A site can still observe the approved requests. GET requests can have side effects on poorly designed sites.
- Cross-origin CDNs and APIs are blocked. Pages needing authentication, images, long-running scripts, compressed-only responses or third-party scripts may be incomplete. A successful read does not certify accuracy or completeness.
- Missing dependencies, empty pages, unavailable sites, timeouts and cancellations return structured failures. No automatic installation or silent fallback to a different provider occurs.

## Verification

Run the ordinary suite without a browser. For the optional live renderer test, set `$env:SEVEN_TEST_CHROMIUM='1'` and run `python -m pytest tests/tools/test_browser_render.py -q`. The fixture uses real Chromium with synthetic HTML, JavaScript and a mocked HTTPS transport. [Policy tests](../tests/tools/test_browser.py) cover consent, revocation, blocked hosts, private DNS answers, deadlines, size limits and error receipts.

See the [delivery roadmap](BrowserRoadmap.md) for future work.
