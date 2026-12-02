"""Spotify process lifecycle helpers."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import signal
import subprocess
import time
from collections.abc import Iterator

log = logging.getLogger(__name__)


def _iter_processes() -> Iterator[tuple[int, list[str]]]:
    """Yield ``(pid, argv)`` for readable processes in ``/proc``."""
    try:
        entries = os.listdir("/proc")
    except OSError:
        return
    for entry in entries:
        if not entry.isdigit():
            continue
        pid = int(entry)
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as handle:
                raw = handle.read()
        except (FileNotFoundError, ProcessLookupError, PermissionError):
            continue
        argv = [part.decode(errors="replace") for part in raw.split(b"\0") if part]
        if argv:
            yield pid, argv


def find_main_pid() -> int | None:
    """Return the PID of the Spotify main process, not a crashpad/zygote child."""
    candidates: list[int] = []
    for pid, argv in _iter_processes():
        joined = " ".join(argv).lower()
        if "spotify" not in joined:
            continue
        if any(arg.startswith("--type=") for arg in argv):
            continue
        if "warpstream" in joined or "spotify-ad-monitor" in joined:
            continue
        executable = argv[0].rstrip()
        if executable.endswith("/spotify") or executable == "spotify":
            candidates.append(pid)
    if candidates:
        return min(candidates)
    return None


def is_running() -> bool:
    return find_main_pid() is not None


def _pid_exists(pid: int) -> bool:
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as handle:
            data = handle.read()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    try:
        state = data.rsplit(") ", 1)[1].split()[0]
    except (IndexError, ValueError):
        return True
    return state != "Z"


async def wait_for_exit(pid: int, timeout: float) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not _pid_exists(pid):
            return True
        await asyncio.sleep(0.05)
    return not _pid_exists(pid)


async def quit_spotify(mpris, timeout: float = 4.0) -> bool:
    """Quit Spotify gracefully, then escalate to SIGTERM and SIGKILL."""
    pid = find_main_pid()
    if pid is None:
        log.info("Spotify is not running")
        return True

    log.info("Asking Spotify to quit (pid %s)", pid)
    with contextlib.suppress(Exception):
        await mpris.quit()

    if await wait_for_exit(pid, timeout / 2):
        return True

    log.warning("Spotify did not quit gracefully; sending SIGTERM")
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return True
    if await wait_for_exit(pid, timeout / 2):
        return True

    log.warning("Spotify ignored SIGTERM; sending SIGKILL")
    try:
        os.kill(pid, signal.SIGKILL)
    except ProcessLookupError:
        return True
    return await wait_for_exit(pid, 2.0)


async def launch_spotify(command: list[str]) -> subprocess.Popen | None:
    log.info("Launching Spotify: %s", " ".join(command))
    try:
        return subprocess.Popen(  # noqa: S603 - command comes from user config
            command,
            start_new_session=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except FileNotFoundError as exc:
        log.error("Launch command not found: %s", exc)
        return None
    except OSError as exc:
        log.error("Could not launch Spotify: %s", exc)
        return None
