"""Best-effort per-application muting for the mute fallback."""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

try:  # pragma: no cover - Windows runtime
    from pycaw.pycaw import AudioUtilities
except Exception:  # pragma: no cover - allows import without pycaw
    AudioUtilities = None  # type: ignore[assignment]


class AudioUnavailable(RuntimeError):
    """Raised when pycaw is not available."""


def _spotify_sessions():
    if AudioUtilities is None:
        return []
    sessions = []
    try:
        for session in AudioUtilities.GetAllSessions():
            process = getattr(session, "Process", None)
            if process is None:
                continue
            try:
                name = (process.name() or "").lower()
            except Exception:  # noqa: BLE001 - process can exit mid-enumeration
                continue
            if name == "spotify.exe" or "spotify" in name:
                sessions.append(session)
    except Exception as exc:  # noqa: BLE001
        log.debug("Could not enumerate audio sessions: %s", exc)
    return sessions


def is_muted() -> bool | None:
    sessions = _spotify_sessions()
    if not sessions:
        return None
    try:
        return bool(sessions[0].SimpleAudioVolume.GetMute())
    except Exception:  # noqa: BLE001
        return None


def set_muted(muted: bool) -> bool:
    """Mute or unmute every Spotify audio session. Returns false if none matched."""
    sessions = _spotify_sessions()
    if not sessions:
        log.debug("No Spotify audio session found")
        return False
    changed = False
    for session in sessions:
        try:
            session.SimpleAudioVolume.SetMute(1 if muted else 0, None)
            changed = True
        except Exception as exc:  # noqa: BLE001
            log.debug("Could not set Spotify mute state: %s", exc)
    return changed
