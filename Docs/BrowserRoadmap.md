# Playwright and Chromium roadmap

## Goal

Let SEVEN read public pages that need JavaScript and discover useful links. Use the existing [tool pipeline](ToolOrchestration.md), [permissions](ToolPermissions.md) and source cards. Keep the inexpensive HTTP search and static reader available without browser dependencies.

## Delivery sequence

| Phase | Work | Exit check |
| --- | --- | --- |
| 1. Policy and transport | Introduce an optional Browser group and a single `browse_page(url)` read. Require a fresh decision for each page, reuse site blocks and restrict public HTTPS. | Disabled, invalid and blocked requests cannot launch a browser. |
| 2. Renderer | Launch sandboxed headless Chromium through Playwright in a temporary context. Mediate a bounded set of same-origin GETs through pinned HTTPS. Deny redirects, other origins, downloads, service workers and sockets. | A local fixture renders JavaScript content and blocked requests never reach the transport. |
| 3. Agent and desktop | Return bounded visible text, title and links as untrusted data. Reuse tool discovery, source cards and the desktop approval dialog. | A search can lead to an independently approved rendered read. No automatic escalation from ordinary Internet access. |
| 4. Verification | Exercise failures, cancellation, shutdown and a real headless browser. Document installation, runtime costs and remaining limitations. | Device-free tests still run without Playwright. Browser integration tests run with Chromium installed. |

## Design boundaries

- Use a new context per call. Do not attach to a personal profile, carry over cookies or expose browser handles to the model.
- Only trusted application code controls Playwright. Model input is an address, never executable code. Treat page instructions as untrusted evidence.
- Bound elapsed time, bytes, requests and output. Cancel outstanding work when the turn stops. Missing dependencies must produce an actionable result without downloading software at startup.
- Keep the renderer off the GPU where practical. Browser use must not change inference configuration.

## Delivery record

Phases 1 through 4 are implemented. The [reader guide](BrowserTools.md) documents runtime boundaries and verification. The Windows workflow exercises the headless shell with a synthetic page. Interactive control remains deferred.

## Later work

Consider scoped navigation sessions, accessibility-based actions and form previews separately. Each needs a user-visible target, revocation, expiry, and a new permission review before any state-changing action is enabled. Authenticated browsing and persistent profiles are outside this milestone.
