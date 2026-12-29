"""Bounded system summaries, with no host name, process list or arbitrary paths."""
import platform
from pathlib import Path
import psutil
from ToolCalling.tool_result import failure


def get_system_info():
    return {"os": platform.system(), "version": platform.release(), "architecture": platform.machine(),
            "processor": platform.processor(), "logical_cpus": psutil.cpu_count(),
            "ram_bytes": psutil.virtual_memory().total}


def get_system_usage():
    ram = psutil.virtual_memory()
    return {"cpu_percent": psutil.cpu_percent(interval=.15), "ram_percent": ram.percent,
            "available_bytes": ram.available}


def get_battery_status():
    status = psutil.sensors_battery()
    if status is None:
        return failure("UNAVAILABLE", "No battery sensor available.")
    return {"percent": status.percent, "plugged_in": status.power_plugged}


def get_disk_usage():
    # Avoid probing mapped drives or accepting network paths.
    usage = psutil.disk_usage(Path.home().anchor)
    return {"total_bytes": usage.total, "free_bytes": usage.free, "used_percent": usage.percent}
