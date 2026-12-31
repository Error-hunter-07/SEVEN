from Tools import internet


def test_lite_skips_ads_and_decodes_destination(monkeypatch):
    page = b"""<table>
    <tr class="result-sponsored"><td><a class="result-link" href="https://ads.example/">Ad</a></td></tr>
    <tr><td><a class="result-link" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.org%2F">Example</a></td></tr>
    <tr><td class="result-snippet">Description</td></tr></table>"""
    monkeypatch.setattr(internet, "_get", lambda url, **kw: page)
    assert internet.web_search("example")["untrusted_external_data"] == [
        {"title": "Example", "url": "https://example.org/", "extract": "Description"}
    ]


def test_youtube_fallback_keeps_search_scope(monkeypatch):
    def fetch(url, q):
        assert q == "site:youtube.com/watch tutorial"
        if "lite.duckduckgo" in url:
            raise ValueError("Provider returned HTTP 202")
        return b'<a class="result__a" href="https://youtube.com/watch?v=test">Test</a>'

    monkeypatch.setattr(internet, "_get", fetch)
    assert internet.search_youtube("tutorial")["untrusted_external_data"][0]["title"] == "Test"


def test_challenge_is_not_an_empty_search(monkeypatch):
    monkeypatch.setattr(internet, "_get", lambda url, **kw: b"<form>Challenge</form>")
    result = internet.web_search("example")
    assert result.error_code == "UNAVAILABLE" and result.retryable
