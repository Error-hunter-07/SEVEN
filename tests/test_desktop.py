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
