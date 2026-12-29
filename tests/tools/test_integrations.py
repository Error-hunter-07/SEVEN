"""No Git or network activity is required to exercise the allowlists."""
from Tools import integrations as api
import pytest


def test_network_defaults_off(monkeypatch):
    monkeypatch.delenv("SEVEN_ONLINE_TOOLS", raising=False)
    with pytest.raises(ValueError):
        api.search_wikipedia("example")
    monkeypatch.setenv("SEVEN_ONLINE_TOOLS", "1")
    with pytest.raises(ValueError):
        api.search_wikipedia("example", "other")

    class Response:
        status_code = 200
        def __enter__(self):
            return self
        def __exit__(self, *_):
            pass
        def iter_content(self, _):
            yield b'{"query":{"pages":{"42":{"title":"Example"}}}}'

    def get(url, **kwargs):
        assert url == "https://hi.wikipedia.org/w/api.php"
        assert kwargs["allow_redirects"] is False
        return Response()
    monkeypatch.setattr(api.requests, "get", get)
    assert api.search_wikipedia("example","hi").data[0]["title"] == "Example"


def test_fixed_git_arguments(monkeypatch):
    monkeypatch.setattr(api, "_git", lambda *args: args)
    assert api.git_status()[0] == "status"
    assert api.git_log()[-1] == "-8"
