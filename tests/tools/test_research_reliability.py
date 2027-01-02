from unittest.mock import Mock

import pytest

from LLMEngine.task_pipeline import TaskPipeline
from ToolCalling.research import browser_requested, research_tools
from ToolCalling.selector import select
from ToolCalling.tool_catalog import registry
from Tools import browser, browser_worker


def test_browser_scope(monkeypatch):
    query = "I want you to use browser tool and find out all details about GSOC 2027"
    for name in ["browse_page", "web_search"]:
        monkeypatch.setattr(registry.get_tool(name), "enabled", True)
    assert select(query, registry.list_tools()) == {"web_search", "browse_page"}
    assert select(query + " https://example.org/", registry.list_tools()) == {"browse_page"}
    assert not browser_requested("Do not use the browser")
    assert research_tools("search the web and save my notes") is None


def test_browser_needs_receipt():
    writer = Mock()
    pipeline = TaskPipeline(writer, lambda stage: None, [], "")
    pipeline.require_browser = True
    pipeline.evidence = [{"tool": "web_search", "receipt": {"status": "succeeded"}}]
    assert pipeline.finish().status == "partial"
    writer.assert_not_called()


@pytest.mark.parametrize("answer, status", [
    ("Event in 2027 https://example.org/story", "completed"),
    ("Event in 2028", "partial"),
    ("See https://example.org/st", "partial"),
])
def test_source_guard(answer, status):
    writer = Mock(return_value={"text": answer})
    pipeline = TaskPipeline(writer, lambda stage: None, [], "")
    pipeline.require_browser = True
    pipeline.evidence = [{"tool": "browse_page", "receipt": {"status": "succeeded",
        "data": {"source": "https://example.org/story", "untrusted_external_data": {"text": "2027"}}}}]
    assert pipeline.finish().status == status


def test_redirect_reason_survives_worker(monkeypatch):
    code = browser_worker.failure_code(ValueError("Provider returned HTTP 302"))
    monkeypatch.setattr(browser, "_run", lambda url: {"error": code})
    assert browser.browse_page("https://example.org/").error_code == "REDIRECT_BLOCKED"
