"""Real Chromium with a fake transport. No live site, DNS or personal profile."""
import os

import pytest

from Tools import browser_worker as worker


@pytest.mark.skipif(os.getenv("SEVEN_TEST_CHROMIUM") != "1", reason="optional browser install")
def test_render_isolated_javascript(monkeypatch):
    from playwright.sync_api import sync_playwright

    origin = "https://fixture.example"
    requests = []

    def get(url, host, ip, **kwargs):
        requests.append(url)
        assert host == "fixture.example" and ip == "1.1.1.1"
        if url == origin + "/app.js":
            return b"""
                document.querySelector('p').textContent='Rendered by JS';
                fetch('/api').then(r=>r.text()).then(t=>document.querySelector('b').textContent=t);
                fetch('/write',{method:'POST'}).catch(()=>{});
                fetch('https://outside.example/data').catch(()=>{});
            """, {"Content-Type": "application/javascript"}
        if url == origin + "/api":
            return b"Loaded", {"Content-Type": "text/plain"}
        return b"""<title>Fixture</title><main><p>Pending</p><b></b>
            <a href="/next">Next</a><a href="file:///private">Forbidden</a>
            <script src="/app.js"></script></main>""", {"Content-Type": "text/html"}

    # The real browser must load the script and GET data only via interception.
    monkeypatch.setattr(worker.public_http, "resolve", lambda _: "1.1.1.1")
    monkeypatch.setattr(worker.public_http, "get", get)
    with sync_playwright() as engine:
        result = worker.render(engine, origin + "/")
    assert requests == [origin + "/", origin + "/app.js", origin + "/api"]
    assert result["title"] == "Fixture"
    assert "Rendered by JS" in result["text"] and "Loaded" in result["text"]
    assert result["links"] == [origin + "/next"]
    assert result["blocked_requests"] >= 2
