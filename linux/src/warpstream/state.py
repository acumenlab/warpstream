"""Snapshot and restore the user's window state around a Spotify restart."""

from __future__ import annotations

import asyncio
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
    spotify_was_focused = bool(focused is not None and focused.id == detailed.id)

    log.info(
        "Window snapshot: focused=%s (workspace %s), Spotify=%s "
        "(workspace %s, focused=%s)",
        focused.id if focused is not None else None,
        current_workspace,
        detailed.id,
        detailed.workspace,
        spotify_was_focused,
    )

    return Snapshot(
        current_workspace=current_workspace,
        focused_window=focused,
        spotify_window=detailed,
        spotify_was_focused=spotify_was_focused,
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


async def apply_window_state(
    wm: WindowManager,
    snapshot: Snapshot,
    new_window: Window,
    *,
    restore_workspace: bool = True,
    restore_sticky: bool = True,
) -> None:
    """Move and resize Spotify without touching the user's focus."""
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


async def _focus_with_retry(
    wm: WindowManager,
    window_id: int,
    *,
    attempts: int = 4,
    delay: float = 0.25,
) -> bool:
    """Activate ``window_id`` and confirm it actually received focus.

    Spotify's window can grab focus a moment after it maps, so a single Activate
    right after launch is racy. We re-activate a few times and stop as soon as the
    window manager reports the target as focused.
    """
    for _ in range(attempts):
        await _safe(wm.activate(window_id), "restore focus")
        try:
            windows = await wm.list_windows()
        except Exception as exc:  # noqa: BLE001 - restoration is best-effort
            log.warning("Could not list windows to confirm focus: %s", exc)
            return False
        target = next((window for window in windows if window.id == window_id), None)
        if target is None:
            log.info("The window to focus is gone; leaving focus alone")
            return False
        if target.focused:
            return True
        await asyncio.sleep(delay)
    log.info("Could not confirm focus on window %s", window_id)
    return False


async def restore_focus(
    wm: WindowManager,
    snapshot: Snapshot,
    new_window: Window,
    *,
    focus: bool = True,
    only_if_spotify_focused: bool = False,
) -> None:
    if not focus:
        return

    try:
        windows = await wm.list_windows()
    except Exception as exc:  # noqa: BLE001 - restoration is best-effort
        log.warning("Could not list windows to restore focus: %s", exc)
        return

    spotify_focused = any(
        window.id == new_window.id and window.focused for window in windows
    )
    if only_if_spotify_focused and not spotify_focused:
        return

    if snapshot.spotify_was_focused:
        await _focus_with_retry(wm, new_window.id)
        return

    # Ignore the new Spotify window here. It can steal focus on launch and then be
    # moved back to its original workspace; treating that as a user workspace change
    # would leave Spotify focused instead of restoring the previous window.
    focused_now = next(
        (
            window
            for window in windows
            if window.focused and window.id != new_window.id
        ),
        None,
    )

    # If the user changed workspace while Spotify was restarting, do not yank them back.
    if focused_now is not None and focused_now.workspace != snapshot.current_workspace:
        log.info(
            "Workspace changed during restart (%s -> %s); leaving focus alone",
            snapshot.current_workspace,
            focused_now.workspace,
        )
        return

    if snapshot.focused_window is None:
        log.info("No previous focused window; leaving focus alone")
        return

    still_open = any(window.id == snapshot.focused_window.id for window in windows)
    if not still_open:
        log.info("The previously focused window is gone; leaving focus alone")
        return

    await _focus_with_retry(wm, snapshot.focused_window.id)


async def restore(
    wm: WindowManager,
    snapshot: Snapshot,
    new_window: Window,
    *,
    focus: bool = True,
    restore_workspace: bool = True,
    restore_sticky: bool = True,
) -> None:
    """Apply the full snapshot in one call (used by tests and simple callers)."""
    await apply_window_state(
        wm,
        snapshot,
        new_window,
        restore_workspace=restore_workspace,
        restore_sticky=restore_sticky,
    )
    await restore_focus(
        wm,
        snapshot,
        new_window,
        focus=focus,
    )
