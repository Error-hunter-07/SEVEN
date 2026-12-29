"""Deliver due items while SEVEN is running, including overdue items on restart."""
from contextlib import contextmanager
from threading import Thread, Event
import logging
import sys
import time
from Database import personal_items_db_client as items
from Tools.desktop import show_notification


def deliver(notify=show_notification):
    for item_id, body in items.due(time.time()):
        # Claim before notifying. Never repeat a potentially delivered toast.
        if not items.transition(item_id, "active", "unknown"):
            continue
        try:
            status = "submitted" if notify(body).status == "succeeded" else "failed"
        except Exception:
            status = "failed"
        items.transition(item_id, "unknown", status)


@contextmanager
def running():
    if sys.platform != "win32":
        yield
        return
    stop = Event()

    def poll():
        while not stop.wait(5):
            try:
                deliver()
            except Exception:
                logging.getLogger(__name__).exception("Reminder poll failed")

    thread = Thread(target=poll, name="seven-reminders", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=5)
