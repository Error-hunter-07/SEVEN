"""Temporary database only. A stub receives notices instead of Windows."""
import time
from types import SimpleNamespace
from Tools import productivity as p
from Runtime.reminders import deliver


def test_items(monkeypatch):
    task = p.create_task("check")
    assert p.complete_task(int(task.record_id)).status == "succeeded"
    assert p.complete_task(int(task.record_id)).status == "failed"
    p.create_note("meeting minutes")
    assert p.list_items("minutes")[0]["kind"] == "note"
    timer = p.start_timer(1)
    p.cancel_reminder(int(timer.record_id))
    p.start_timer(1, "due")
    sent = []
    now = time.time()
    monkeypatch.setattr(time, "time", lambda: now+90)
    for _ in range(2):
        deliver(lambda msg: sent.append(msg) or SimpleNamespace(status="succeeded"))
    assert sent == ["due"]
