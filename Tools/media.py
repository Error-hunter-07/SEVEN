"""Use the OS-selected media session without simulating keyboard input."""

import asyncio

from .extensions import expose


async def _control(action, seconds=0):
    from winrt.windows.media.control import (
        GlobalSystemMediaTransportControlsSessionManager,
    )

    manager = await GlobalSystemMediaTransportControlsSessionManager.request_async()
    session = manager.get_current_session()
    if not session:
        raise ValueError("No active player")
    if action == "info":
        info = await session.try_get_media_properties_async()
        return [info.artist, info.title, session.source_app_user_model_id]
    if action == "seek":
        timeline = session.get_timeline_properties()
        from datetime import datetime, timezone

        pos = _seek_position(
            timeline, session.get_playback_info(), seconds, datetime.now(timezone.utc)
        )
        ok = await session.try_change_playback_position_async(int(pos * 10000000))
    else:
        ok = await getattr(session, "try_" + action + "_async")()
    if not ok:
        raise ValueError("Player declined request")
    return "Player accepted"


def _run(*args):
    async def timed():
        return await asyncio.wait_for(_control(*args), 6)

    return asyncio.run(timed())


@expose("pause|play|resume|music", "change")
def media_play_pause():
    """Toggle playback in the current player."""
    return _run("toggle_play_pause")


@expose("next|skip|song", "change")
def media_next():
    """Skip to next media item."""
    return _run("skip_next")


@expose("previous|song", "change")
def media_previous():
    """Skip to previous media item."""
    return _run("skip_previous")


@expose("playing|song|track")
def get_current_media():
    """Read current media artist, title and application."""
    return _run("info")


@expose("seek|forward|rewind|skip", "change")
def media_seek(seconds: int):
    """Seek by signed seconds relative to current position."""
    return _run("seek", seconds)


def _audio():
    from pycaw.pycaw import AudioUtilities

    return AudioUtilities


@expose("speakers|headphones|audio|devices")
def list_audio_devices():
    """List active Windows playback devices by name and ID."""
    return {d.id: d.FriendlyName for d in _audio().GetAllDevices(0, 1)}


@expose("speakers|headphones|audio|output", "change")
def switch_audio_device(device_id: str):
    """Change default Windows output by listed device ID."""
    names = list_audio_devices()
    if device_id not in names:
        raise ValueError("Unknown output")
    from pycaw.constants import ERole

    _audio().SetDefaultDevice(device_id, [ERole.eConsole, ERole.eMultimedia])
    return names[device_id]


def microphone():
    audio = _audio()
    return audio.CreateDevice(audio.GetMicrophone())


@expose("mute|unmute|microphone|mic", "change")
def mute_microphone(muted: bool = True):
    """Change mute on the default multimedia input only."""
    from ToolCalling.execution import budget

    device = microphone()
    state = budget.get()
    if state and state.approved_targets[("mute_microphone", None)] != device.id:
        raise ValueError("Default microphone changed")
    mic = device.EndpointVolume
    mic.SetMute(int(muted), None)
    return {"endpoint": device.FriendlyName, "muted": bool(mic.GetMute())}


@expose("app volume|spotify|volume", "change")
def set_app_volume(executable: str, percent: int):
    """Set mixer level for matching executable sessions from 0 to 100."""
    if not 0 <= percent <= 100:
        raise ValueError("Invalid level")
    matches = [
        s
        for s in _audio().GetAllSessions()
        if s.Process and s.Process.name().casefold() == executable.casefold()
    ]
    if not matches:
        raise ValueError("No matching sessions")
    for session in matches:
        session.SimpleAudioVolume.SetMasterVolume(percent / 100, None)
    return {"changed": len(matches)}


def _seek_position(timeline, playback, seconds, now):
    """Project a playing timeline to now before applying a relative seek."""
    pos = timeline.position.total_seconds()
    if playback.playback_status.name.upper() == "PLAYING":
        age = (now - timeline.last_updated_time).total_seconds()
        pos += max(0, age) * (
            1.0 if playback.playback_rate is None else playback.playback_rate
        )
    pos = max(timeline.min_seek_time.total_seconds(), pos + seconds)
    end = timeline.max_seek_time.total_seconds() or timeline.end_time.total_seconds()
    if end > 0:
        pos = min(end, pos)
    return pos
