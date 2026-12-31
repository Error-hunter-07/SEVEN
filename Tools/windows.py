"""Target visible windows by exact unique title. Never force-kill a process."""

import ctypes
import os
import subprocess

import psutil

from .extensions import expose


def _windows():
    import win32gui as gui

    rows = {}

    def collect(hwnd, _):
        title = gui.GetWindowText(hwnd)
        if title and gui.IsWindowVisible(hwnd):
            rows[hwnd] = title

    gui.EnumWindows(collect, None)
    return rows


@expose("apps|running|windows")
def list_running_apps():
    """List visible application window titles."""
    return list(_windows().values())[:40]


@expose("active|foreground|window")
def get_active_window():
    """Read the foreground window title."""
    import win32gui as gui

    from ToolCalling.execution import budget

    state = budget.get()
    hwnd = state.approved_targets.get(("get_active_window", None)) if state else None
    return gui.GetWindowText(hwnd or gui.GetForegroundWindow())


def _handle(title):
    (hwnd,) = [h for h, t in _windows().items() if t == title]
    return hwnd


@expose("focus|switch|window", "change")
def focus_window(title: str):
    """Activate a window by exact title."""
    import win32gui as gui

    h = _handle(title)
    if gui.IsIconic(h):
        gui.ShowWindow(h, 9)
    gui.SetForegroundWindow(h)
    return gui.GetForegroundWindow() == h


@expose("minimize|minimise", "change")
def minimize_window(title: str):
    """Minimize a window by exact title."""
    import win32gui as gui

    gui.ShowWindow(_handle(title), 6)
    return "Requested"


@expose("maximize|maximise", "change")
def maximize_window(title: str):
    """Maximize a window by exact title."""
    import win32gui as gui

    gui.ShowWindow(_handle(title), 3)
    return "Requested"


@expose("close|quit", "destructive")
def close_application(title: str):
    """Request normal window close. Unsaved work may be lost."""
    import win32gui as gui

    gui.PostMessage(_handle(title), 16, 0, 0)
    return "Close requested"


@expose("brightness|dim", "change")
def set_brightness(percent: int):
    """Set supported monitor brightness from 5 to 100 percent."""
    import screen_brightness_control as sbc

    if not 5 <= percent <= 100:
        raise ValueError("Use 5–100")
    sbc.set_brightness(percent)
    return sbc.get_brightness()


@expose("wifi|wi-fi|network")
def get_network_status():
    """Read network adapter link states, not internet reachability."""
    return {name: info.isup for name, info in psutil.net_if_stats().items()}


@expose("resolution|display|monitor")
def get_display_info():
    """Read primary display dimensions and monitor count."""
    metric = ctypes.windll.user32.GetSystemMetrics
    return {"width": metric(0), "height": metric(1), "monitors": metric(80)}


@expose("lock", "change")
def lock_computer():
    """Lock this Windows session."""
    if not ctypes.windll.user32.LockWorkStation():
        raise ctypes.WinError()
    return "Lock requested"


@expose("recycle|trash", "destructive")
def empty_recycle_bin():
    """Permanently empty all recycle bins after Windows confirmation."""
    if ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0):
        raise OSError("Cancelled or unavailable")
    return "Empty request completed"


def _shutdown(*args):
    subprocess.run(
        [os.path.join(os.environ["SystemRoot"], "System32", "shutdown.exe"), *args],
        check=True,
        timeout=5,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    return "Request accepted"


@expose("shutdown|shut down", "destructive")
def schedule_shutdown(minutes: int):
    """Schedule forced Windows shutdown in 1–1440 minutes. Unsaved work will be lost."""
    if not 1 <= minutes <= 1440:
        raise ValueError("Invalid delay")
    return _shutdown("/s", "/t", str(minutes * 60))


@expose("shutdown|shut down|cancel shutdown", "change")
def cancel_shutdown():
    """Abort pending system shutdown."""
    return _shutdown("/a")
