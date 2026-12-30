"""Exercise real dispatch without contacting providers or changing Windows."""
import json
from uuid import uuid4

import pytest

from ToolCalling.permissions import evaluate, approver
from ToolCalling.tool_catalog import registry
from ToolCalling.tool_executor import execute_tool_calls
from ToolCalling.selector import select
from Tools import extensions, documents, internet, workflows, windows, development, vision


@pytest.fixture
def groups(monkeypatch):
    for tool in registry.list_tools():
        if tool.capability.startswith("extension."):
            monkeypatch.setattr(tool, "enabled", False)
    return extensions.configure(registry, {"kind":"permissions"})


def test_every_extension_is_opt_in_and_reachable(groups):
    assert len(groups) == 7
    for group in groups:
        assert group["count"] and not group["enabled"]
        extensions.configure(registry, {"kind":"group","group":group["name"],"enabled":True})
        for name in group["tools"]:
            assert evaluate(registry.get_tool(name)) == "ask"
            assert name in select(name,registry.list_tools())
    assert not any(g["enabled"] for g in extensions.configure(registry, {"kind":"disable_extensions"}))


def test_mock_weather_through_executor(groups, monkeypatch):
    extensions.configure(registry, {"kind":"group","group":"internet","enabled":True})
    calls = []
    def provider(url, **kw):
        calls.append(url)
        return json.dumps({"results":[{"latitude":1,"longitude":2}]})
    monkeypatch.setattr(internet,"_get", provider)
    def run():
        call = {"id":"x","function":{"name":"get_weather","arguments":json.dumps({"city":"Delhi"})}}
        return json.loads(execute_tool_calls(native_tool_calls=[call],turn_id=uuid4().hex)["x"])
    assert run()["status"] == "failed"
    assert not calls
    token = approver.set(lambda request: True)
    try:
        assert run()["status"] == "succeeded"
        assert len(calls) == 2
    finally:
        approver.reset(token)


@pytest.mark.parametrize("url", ["https://127.0.0.1", "https://10.0.0.1", "http://public.test",
                                "https://localhost:445", "https://user@example.org"])
def test_web_boundary(url):
    with pytest.raises(ValueError):
        internet._get(url)


def test_files_and_images(monkeypatch,tmp_path):
    from PIL import Image
    monkeypatch.setattr(documents, "ROOT",tmp_path)
    (tmp_path/"one.txt").write_text("example text")
    documents.copy_file("one.txt","two.txt")
    assert len(documents.find_duplicate_files()) == 1
    documents.compress_files("one.txt,two.txt","test.zip")
    documents.extract_archive("test.zip","out")
    assert (tmp_path/"out/one.txt").read_text() == "example text"
    for target in ("one.txt","../escape.txt","C:/bad.txt","one.exe","nul.txt"):
        with pytest.raises(ValueError):
            documents.move_file("one.txt", target)
    vision._save(Image.new("RGB",(10,10)),"a.png")
    assert vision.compare_images("a.png","a.png")["changed_bounds"] is None


def test_checklist_and_routine():
    tasks = workflows.create_checklist("Test", "alpha" + chr(10) + "beta")
    assert len(tasks) == 2
    workflows.update_task(int(tasks[0]),"updated")
    with pytest.raises(ValueError):
        workflows.create_routine("unsafe", json.dumps([{"tool":"schedule_shutdown"}]))


def test_recurring(monkeypatch):
    from Database import personal_items_db_client as items
    from Runtime.reminders import deliver
    from ToolCalling.tool_result import ToolResult
    import time
    body = uuid4().hex
    items.add("repeat1",body,time.time()-90000)
    deliver(lambda text: ToolResult("succeeded","sent"))
    row, = items.search(body)
    assert row[4] == "active" and row[3] > time.time()


def test_system_limits():
    with pytest.raises(ValueError):
        windows.schedule_shutdown(0)
    with pytest.raises(ValueError):
        development.docker_logs("--help")
    assert "Tools" in development.get_project_structure()


def test_block_exact_web_host(tmp_path):
    from ToolCalling.approval import Grants
    from ToolCalling.permissions import Approval
    from time import monotonic
    grants = Grants(tmp_path / "test.json")
    def request(host):
        return Approval("i","t","read_webpage","extension.read",
                        json.dumps({"url":"https://"+host+"/page"}), monotonic()+10)
    assert not grants.decide(request("Example.org"), lambda *_: "block_site")
    assert not grants.decide(request("example.org."), lambda *_: "once")
    assert grants.decide(request("other.org"), lambda *_: "once")
    grants.reset()
    assert grants.decide(request("example.org"), lambda *_: "once")
