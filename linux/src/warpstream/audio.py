"""Optional per-application muting while Spotify restarts.

This hides the first fraction of a second of ad audio before the process exits. It is
best-effort and disabled by default; it only touches Spotify's own sink input.
"""

from __future__ import annotations

import logging
import shutil
import subprocess

log = logging.getLogger(__name__)

SPOTIFY_MARKERS = (
    'application.name = "Spotify"',
    'application.process.binary = "spotify"',
    'application.name = "spotify"',
)


def _pactl() -> str | None:
    return shutil.which("pactl")


def find_spotify_sink_input() -> str | None:
    pactl = _pactl()
    if not pactl:
        return None
    try:
        output = subprocess.check_output(
            [pactl, "list", "sink-inputs"], text=True, timeout=5
        )
    except (OSError, subprocess.SubprocessError):
        return None

    for block in output.split("Sink Input #")[1:]:
        if any(marker in block for marker in SPOTIFY_MARKERS):
            return block.split("\n", 1)[0].strip()
    return None


def set_mute(mute: bool) -> bool:
    pactl = _pactl()
    if not pactl:
        return False
    index = find_spotify_sink_input()
    if index is None:
        log.debug("Could not find Spotify's PulseAudio/PipeWire sink input")
        return False
    try:
        subprocess.run(
            [pactl, "set-sink-input-mute", index, "1" if mute else "0"],
            check=False,
            timeout=5,
        )
        return True
    except (OSError, subprocess.SubprocessError) as exc:
        log.debug("Could not set Spotify mute state: %s", exc)
        return False
