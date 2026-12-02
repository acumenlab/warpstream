"""Snapshot and restore the user's window state around a Spotify restart."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from .wm.base import Window, WindowManager

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Snapshot:
    current_workspace: int
    focused_window: Window | None
    spotify_window: Window
    spotify_was_focused: bool
    spotify_workspace: int
    spotify_minimized: bool
    spotify_maximized: bool
    spotify_sticky: bool


def _find_spotify(windows: list[Window], pid: int | None = None) -> Window | None:
    if pid is not None:
        by_pid = next((window for window in windows if window.pid == pid), None)
        if by_pid is not None:
            return by_pid
    return next((window for window in windows if window.is_spotify), None)


async def capture(wm: WindowManager, spotify_pid: int | None = None) -> Snapshot | None:
    windows = await wm.list_windows()
    spotify = _find_spotify(windows, spotify_pid)
    if spotify is None:
        log.warning("Could not find the Spotify window")
        return None

    detailed = await wm.details(spotify.id) or spotify
    focused = next((window for window in windows if window.focused), None)
    current_workspace = focused.workspace if focused is not None else detailed.workspace

    return Snapshot(
        current_workspace=current_workspace,
        focused_window=focused,
        spotify_window=detailed,
        spotify_was_focused=bool(focused is not None and focused.id == detailed.id),
        spotify_workspace=detailed.workspace,
        spotify_minimized=detailed.minimized,
        spotify_maximized=detailed.maximized,
        spotify_sticky=detailed.sticky,
    )


async def _safe(awaitable, action: str) -> None:
    try:
        await awaitable
    except Exception as exc:  # noqa: BLE001 - restoration is best-effort
        log.warning("%s failed: %s", action, exc)


async def restore(
    wm: WindowManager,
    snapshot: Snapshot,
    new_window: Window,
    *,
    restore_focus: bool = True,
    restore_workspace: bool = True,
    restore_sticky: bool = True,
) -> None:
    if (
        restore_workspace
        and snapshot.spotify_workspace >= 0
        and new_window.workspace != snapshot.spotify_workspace
    ):
        await _safe(
            wm.move_to_workspace(new_window.id, snapshot.spotify_workspace),
            "move Spotify to its original workspace",
        )

    if restore_sticky and snapshot.spotify_sticky:
        await _safe(wm.set_sticky(new_window.id, True), "restore sticky state")

    if snapshot.spotify_minimized:
        await _safe(wm.minimize(new_window.id), "minimize Spotify")
    elif snapshot.spotify_maximized:
        await _safe(wm.maximize(new_window.id), "maximize Spotify")

    if not restore_focus:
        return

    if snapshot.spotify_was_focused:
        await _safe(wm.activate(new_window.id), "focus Spotify")
        return

    windows = await wm.list_windows()
    focused_now = next((window for window in windows if window.focused), None)

    # If the user changed workspace while Spotify was restarting, do not yank them back.
    if focused_now is not None and focused_now.workspace != snapshot.current_workspace:
        log.info("Workspace changed during restart; leaving focus alone")
        return

    if snapshot.focused_window is None:
        log.info("No previous focused window; leaving focus alone")
        return

    still_open = any(window.id == snapshot.focused_window.id for window in windows)
    if still_open:
        await _safe(
            wm.activate(snapshot.focused_window.id),
            "restore focus to the previous window",
        )
    else:
        log.info("The previously focused window is gone; leaving focus alone")
