"""Exercise policy, transport and bounded execution without a browser install."""
import json
import time
from threading import Event
from unittest.mock import Mock
from uuid import uuid4

import pytest

from ToolCalling import execution
from ToolCalling.approval import Grants
from ToolCalling.permissions import Approval, approver
from ToolCalling.selector import select
from ToolCalling.tool_catalog import registry
from ToolCalling.tool_executor import execute_tool_calls
from Tools import browser, browser_worker, internet, public_http

URL = "https://example.org/story"


def call(url=URL):
    request = {"id": "test", "function": {
        "name": "browse_page", "arguments": json.dumps({"url": url})}}
    return json.loads(execute_tool_calls(
        native_tool_calls=[request], turn_id=uuid4().hex
    )["test"])


@pytest.fixture
def gate(monkeypatch):
    # Observe both the consent and worker boundaries, including invalid input.
    monkeypatch.setattr(registry.get_tool("browse_page"), "enabled", True)
    run = Mock(return_value={"data": {"title": "Example", "text": "Rendered", "links": []}})
    monkeypatch.setattr(browser, "_run", run)
    ask = Mock(return_value=True)
    token = approver.set(ask)
    try:
        yield ask, run
    finally:
        approver.reset(token)


@pytest.mark.parametrize("url", [
    "file:///etc/hosts", "http://example.org", "https://user@example.org",
    "https://localhost", "https://127.0.0.1", "https://[::1]",
    "https://example.org:8443/", "https://example.org\\@other.org",
    "https://example.org/" + "a" * 512,
])
def test_invalid_target_never_prompts(gate, url):
    ask, run = gate
    assert call(url)["status"] == "failed"
    ask.assert_not_called()
    run.assert_not_called()


def test_independent_approval_and_card(gate, monkeypatch):
    ask, run = gate
    tools = registry.list_tools()
    assert "browse_page" in select("render this JavaScript website", tools)
    assert "browse_page" in select("results", tools, completed={"web_search"})
    ask.return_value = False
    assert call()["error_code"] == "DENIED"
    run.assert_not_called()
    ask.return_value = True
    cards = []
    token = internet.sources.set(cards)
    try:
        result = call()
        assert result["data"]["untrusted_external_data"]["text"] == "Rendered"
        assert cards == [URL]
    finally:
        internet.sources.reset(token)
    monkeypatch.setattr(registry.get_tool("browse_page"), "enabled", False)
    assert "browse_page" not in select("browse_page", tools, completed={"web_search"})
    assert call()["status"] == "failed"
    run.assert_called_once_with(URL)
    assert ask.call_count == 2


def test_site_block_is_shared_in_both_directions(tmp_path):
    for first, second in [("browse_page", "read_webpage"), ("read_webpage", "browse_page")]:
        grants = Grants(tmp_path / "grants.json")

        def request(name):
            return Approval("id", "turn", name, "extension.read",
                            json.dumps({"url": URL}), time.monotonic() + 60)

        assert not grants.decide(request(first), lambda *_: "block_site")
        assert not grants.decide(request(second), Mock(side_effect=AssertionError))


def test_private_address_after_dns_is_rejected(monkeypatch):
    monkeypatch.setattr(public_http.socket, "getaddrinfo",
                        lambda *_: [(None, None, None, None, ("10.0.0.2", 443))])
    with pytest.raises(ValueError):
        browser_worker.PageBudget(URL)


def test_pinned_resource_limits(monkeypatch):
    resolve = Mock(return_value="1.1.1.1")
    get = Mock(return_value=(b"html", {"Content-Type": "text/html", "Set-Cookie": "secret"}))
    monkeypatch.setattr(public_http, "resolve", resolve)
    monkeypatch.setattr(public_http, "get", get)
    budget = browser_worker.PageBudget(URL)
    _, headers = budget.read(URL, "GET", "document")
    assert "Set-Cookie" not in headers
    for args in [(URL, "POST", "fetch"), (URL, "GET", "document"),
                 ("https://other.example/", "GET", "script"), (URL, "GET", "image")]:
        with pytest.raises(ValueError):
            budget.read(*args)
    for _ in range(11):
        budget.read(URL, "GET", "script")
    with pytest.raises(ValueError):
        budget.read(URL, "GET", "script")
    resolve.assert_called_once()
    assert get.call_count == 12


@pytest.mark.parametrize("error", ["NOT_INSTALLED", "UNAVAILABLE"])
def test_worker_error_has_no_false_receipt(gate, error):
    _, run = gate
    run.return_value = {"error": error}
    assert call()["error_code"] == error


def test_cancellation_stops_worker(monkeypatch):
    event = Event()
    process = Mock()
    process.poll.return_value = None

    def wait(*args, **kwargs):
        event.set()
        raise browser.subprocess.TimeoutExpired("worker", .2)

    process.communicate.side_effect = wait
    stop = Mock()
    monkeypatch.setattr(browser.subprocess, "Popen", Mock(return_value=process))
    monkeypatch.setattr(browser, "_stop", stop)
    token = execution.current.set(execution.Context("t", "i", time.monotonic() + 5, event))
    try:
        assert browser.browse_page(URL).error_code == "CANCELLED"
        stop.assert_called_once_with(process)
    finally:
        execution.current.reset(token)
