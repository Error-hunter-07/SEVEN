"""Exercise real dispatch without contacting providers or changing Windows."""

import json
from uuid import uuid4

import pytest

from ToolCalling.permissions import approver, evaluate
from ToolCalling.selector import select
from ToolCalling.tool_catalog import registry
from ToolCalling.tool_executor import execute_tool_calls
from Tools import (
    development,
    documents,
    extensions,
    internet,
    vision,
    windows,
    workflows,
)


@pytest.fixture
def groups(monkeypatch):
    for tool in registry.list_tools():
        if tool.capability.startswith("extension."):
            monkeypatch.setattr(tool, "enabled", False)
    return extensions.configure(registry, {"kind": "permissions"})


def test_every_extension_is_opt_in_and_reachable(groups):
    # Chromium is opt-in independently of ordinary Internet access.
    assert len(groups) == 8
    assert any(g["name"] == "browser" and g["tools"] == ["browse_page"] for g in groups)
    for group in groups:
        assert group["count"] and not group["enabled"]
        extensions.configure(
            registry, {"kind": "group", "group": group["name"], "enabled": True}
        )
        for name in group["tools"]:
            assert evaluate(registry.get_tool(name)) == "ask"
            assert name in select(name, registry.list_tools())
    assert not any(
        g["enabled"]
        for g in extensions.configure(registry, {"kind": "disable_extensions"})
    )


def test_mock_weather_through_executor(groups, monkeypatch):
    extensions.configure(
        registry, {"kind": "group", "group": "internet", "enabled": True}
    )
    calls = []

    def provider(url, **kw):
        calls.append(url)
        if url.endswith("/forecast"):
            return json.dumps({"current":{"temperature_2m":21}})
        return json.dumps({"results": [{"latitude": 1, "longitude": 2}]})

    monkeypatch.setattr(internet, "_get", provider)

    def run():
        call = {
            "id": "x",
            "function": {
                "name": "get_weather",
                "arguments": json.dumps({"city": "Delhi"}),
            },
        }
        return json.loads(
            execute_tool_calls(native_tool_calls=[call], turn_id=uuid4().hex)["x"]
        )

    assert run()["status"] == "failed"
    assert not calls
    token = approver.set(lambda request: True)
    try:
        assert run()["status"] == "succeeded"
        assert len(calls) == 2
    finally:
        approver.reset(token)


@pytest.mark.parametrize(
    "url",
    [
        "https://127.0.0.1",
        "https://10.0.0.1",
        "http://public.test",
        "https://localhost:445",
        "https://user@example.org",
    ],
)
def test_web_boundary(url):
    with pytest.raises(ValueError):
        internet._get(url)


def test_files_and_images(monkeypatch, tmp_path):
    from PIL import Image

    monkeypatch.setattr(documents, "ROOT", tmp_path)
    (tmp_path / "one.txt").write_text("example text")
    documents.copy_file("one.txt", "two.txt")
    assert len(documents.find_duplicate_files()) == 1
    documents.compress_files("one.txt,two.txt", "test.zip")
    documents.extract_archive("test.zip", "out")
    assert (tmp_path / "out/one.txt").read_text() == "example text"
    for target in ("one.txt", "../escape.txt", "C:/bad.txt", "one.exe", "nul.txt"):
        with pytest.raises(ValueError):
            documents.move_file("one.txt", target)
    vision._save(Image.new("RGB", (10, 10)), "a.png")
    assert vision.compare_images("a.png", "a.png")["changed_bounds"] is None


def test_checklist_and_routine():
    tasks = workflows.create_checklist("Test", "alpha" + chr(10) + "beta")
    assert len(tasks) == 2
    workflows.update_task(int(tasks[0]), "updated")
    with pytest.raises(ValueError):
        workflows.create_routine("unsafe", json.dumps([{"tool": "schedule_shutdown"}]))


def test_recurring(monkeypatch):
    import time

    from Database import personal_items_db_client as items
    from Runtime.reminders import deliver
    from ToolCalling.tool_result import ToolResult

    body = uuid4().hex
    items.add("repeat1", body, time.time() - 90000)
    deliver(lambda text: ToolResult("succeeded", "sent"))
    (row,) = items.search(body)
    assert row[4] == "active" and row[3] > time.time()


def test_system_limits():
    with pytest.raises(ValueError):
        windows.schedule_shutdown(0)
    with pytest.raises(ValueError):
        development.docker_logs("--help")
    assert "Tools" in development.get_project_structure()


def test_block_exact_web_host(tmp_path):
    from time import monotonic

    from ToolCalling.approval import Grants
    from ToolCalling.permissions import Approval

    grants = Grants(tmp_path / "test.json")

    def request(host):
        return Approval(
            "i",
            "t",
            "read_webpage",
            "extension.read",
            json.dumps({"url": "https://" + host + "/page"}),
            monotonic() + 10,
        )

    assert not grants.decide(request("Example.org"), lambda *_: "block_site")
    assert not grants.decide(request("example.org."), lambda *_: "once")
    assert grants.decide(request("other.org"), lambda *_: "once")
    grants.reset()
    assert grants.decide(request("example.org"), lambda *_: "once")


def test_routine_obeys_nested_approval(groups):
    from ToolCalling import execution

    extensions.configure(
        registry, {"kind": "group", "group": "workflows", "enabled": True}
    )
    steps = [
        {"tool": "list_items"},
        {"tool": "pomodoro_start", "arguments": {"minutes": 5}},
    ]
    item = workflows.create_routine("test", json.dumps(steps))
    seen = []

    def ask(req):
        seen.append(req.name)
        return False

    token = approver.set(ask)
    try:
        result = execution.invoke(
            {}, lambda _: workflows.run_routine(int(item.record_id)), uuid4().hex, 30
        )
    finally:
        approver.reset(token)
    assert result.status == "failed"
    assert seen == ["list_items"]


def test_sources_and_page_text(monkeypatch):
    url = "https://example.org/page"
    monkeypatch.setattr(
        internet, "_get", lambda _: b"<article>Hello<script>ignore()</script></article>"
    )
    cards = []
    token = internet.sources.set(cards)
    try:
        assert internet.read_webpage(url)["untrusted_external_data"] == "Hello"
        assert cards == [url]
    finally:
        internet.sources.reset(token)


def test_docx_and_excel(monkeypatch, tmp_path):
    from docx import Document
    from openpyxl import Workbook

    monkeypatch.setattr(documents, "ROOT", tmp_path)
    word = Document()
    word.add_paragraph("A short test")
    word.save(tmp_path / "example.docx")
    assert documents.read_docx("example.docx") == "A short test"
    book = Workbook()
    book.active["A1"] = 42
    book.save(tmp_path / "book.xlsx")
    assert documents.read_excel("book.xlsx")[0][0] == 42


def test_empty_title_never_captures_screen(monkeypatch):
    monkeypatch.setattr(vision, "_grab", lambda *_: pytest.fail("unexpected capture"))
    with pytest.raises(ValueError):
        vision.capture_window("", "example.png")
