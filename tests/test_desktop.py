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
    def runtime(*, require_chroma):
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

    def ask_result(query):
        queries.append(query)
        if query == "fail":
            raise RuntimeError("private detail")
        return SimpleNamespace(text=query, status="completed")

    @contextmanager
    def runtime(**kwargs):
        yield SimpleNamespace(ask_result=ask_result)

    messages = ["Hello 🌙\nSEVEN_READY", "fail", "Follow-up"]
    commands = StringIO("".join(json.dumps(q) + "\n" for q in messages))
    events = StringIO()
    serve(runtime, commands, events)
    first, error, last = map(json.loads, events.getvalue().splitlines()[1:])
    assert queries == messages
    assert first == messages[0] and last == messages[-1]
    assert "could not complete" in error and "private detail" not in error
