import json
from types import SimpleNamespace
from contextlib import contextmanager
from io import StringIO

import pytest

from Runtime.desktop import serve


def test_ready_only_inside_live_session():
    events = StringIO()
    closed = []

    @contextmanager
    def runtime(*, require_chroma, on_stage):
        assert require_chroma and not events.getvalue()
        yield
        assert events.getvalue() == "SEVEN_READY\n"
        closed.append(True)

    serve(runtime, StringIO(), events)
    assert closed


def test_startup_failure_never_reports_ready():
    events = StringIO()

    def unavailable(**kwargs):
        raise RuntimeError("unavailable")

    with pytest.raises(RuntimeError):
        serve(unavailable, StringIO(), events)
    assert not events.getvalue()


def test_turns_share_session_and_preserve_message_boundaries():
    queries = []

    def ask_result(query, progress_callback):
        queries.append(query)
        if query == "fail":
            raise RuntimeError("private detail")
        return SimpleNamespace(text=query, status="completed", actions=(), warnings=(),
                               persistence_status="saved", turn_id="id")

    @contextmanager
    def runtime(**kwargs):
        yield SimpleNamespace(ask_result=ask_result)

    messages = ["Hello 🌙\nSEVEN_READY", "fail", "Follow-up"]
    commands = StringIO("".join(json.dumps(dict(kind="chat", text=q)) + "\n" for q in messages))
    events = StringIO()
    serve(runtime, commands, events)
    first, error, last = [json.loads(line)["text"] for line in events.getvalue().splitlines()[1:]]
    assert queries == messages
    assert first == messages[0] and last == messages[-1]
    assert "could not complete" in error and "private detail" not in error


def test_only_public_progress_and_verified_receipts(monkeypatch):
    from Runtime import desktop

    def ask(text, progress_callback):
        progress_callback(SimpleNamespace(status="executing", tool_names=("store_semantic_memory",),
                                          result_summaries=("private payload",)))
        return SimpleNamespace(turn_id="t", status="completed", persistence_status="saved",
                               text="Done", actions=(("store_semantic_memory", "succeeded"),), warnings=())

    events = []
    monkeypatch.setattr(desktop, "memory_receipts", lambda _: [])
    desktop.turn(SimpleNamespace(ask_result=ask), "Remember", lambda **event: events.append(event))
    assert events[0] == dict(kind="progress", stage="executing", tools=("store_semantic_memory",))
    assert events[1]["memories"] == []
    assert "private payload" not in json.dumps(events)


def test_memory_receipt_requires_a_current_confirmed_record(monkeypatch):
    from Database.agent import tool_executions_db_client as executions
    from Database.memory import semantic_write_operations_db_client as journal
    from MemoryManagement.semantic_memory.semantic_memory_store import semantic_memory
    from Runtime.desktop import memory_receipts

    receipt = dict(name="store_semantic_memory", id="now", status="succeeded")
    monkeypatch.setattr(executions, "get_tool_executions", lambda _: [receipt])
    monkeypatch.setattr(journal, "get", lambda _: dict(status="done", memory_id="now"))
    current = {"text": "Rust", "metadata": {"supersedes": "old"}}
    old = {"text": "Python", "metadata": {"superseded_by": "now"}}
    monkeypatch.setattr(semantic_memory, "versions", lambda _: [current, old])
    assert list(memory_receipts("turn")) == [dict(current="Rust", previous="Python")]
    old["metadata"]["superseded_by"] = "other"
    assert list(memory_receipts("turn")) == [dict(current="Rust")]
    current["metadata"]["pending_review"] = True
    assert not list(memory_receipts("turn"))
    current["metadata"] = {"superseded_by": "later"}
    assert not list(memory_receipts("turn"))


def test_verified_retry_keeps_blocked_attempt_in_details(monkeypatch):
    from Runtime import desktop

    warning = "Restricted tool: store_semantic_memory"

    def ask(text, progress_callback):
        for status in ("blocked", "succeeded"):
            progress_callback(SimpleNamespace(status="receipt", action=status,
                                              tool_names=("store_semantic_memory",)))
        return SimpleNamespace(turn_id="t", status="partial", persistence_status="saved",
                               text=f"Unconfirmed actions: {warning}\nSaved.",
                               actions=(("store_semantic_memory", "succeeded"),), warnings=(warning,))

    events = []
    monkeypatch.setattr(desktop, "memory_receipts", lambda _: [{"current": "Rust"}])
    desktop.turn(SimpleNamespace(ask_result=ask), "Remember", lambda **event: events.append(event))
    assert events[0]["text"] == "Saved."
    assert events[0]["warnings"] == (warning,)
    assert events[0]["actions"][0][1] == "blocked"
    assert events[0]["status"] == "partial"
