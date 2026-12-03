"""Snapshot and restore the user's Windows state around a Spotify restart."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from . import windows_api
from .windows_api import WindowInfo

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Snapshot:
    foreground: WindowInfo | None
    spotify: WindowInfo | None
    spotify_was_foreground: bool
    spotify_desktop_id: bytes | None = None


def capture(window_ops=windows_api, spotify_ops=None) -> Snapshot:
    foreground = window_ops.get_foreground_window()
    windows = spotify_ops.find_windows() if spotify_ops is not None else []
    spotify = window_ops.choose_main_window(windows)
    desktop_id = None
    if spotify is not None:
        desktop_id = window_ops.get_window_desktop_id(spotify.hwnd)
    return Snapshot(
        foreground=foreground,
        spotify=spotify,
        spotify_was_foreground=bool(
            foreground is not None and spotify is not None and foreground.hwnd == spotify.hwnd
        ),
        spotify_desktop_id=desktop_id,
    )


def apply_window_state(
    snapshot: Snapshot,
    new_window: WindowInfo,
    *,
    window_ops=windows_api,
    restore_window_state: bool = True,
    restore_virtual_desktop: bool = True,
) -> None:
    if not restore_window_state and not restore_virtual_desktop:
        return
    try:
        if (
            restore_virtual_desktop
            and snapshot.spotify_desktop_id is not None
            and snapshot.spotify is not None
        ):
            window_ops.move_window_to_desktop(
                new_window.hwnd, snapshot.spotify_desktop_id
            )
        if restore_window_state:
            window_ops.apply_window_state(
                new_window,
                rect=snapshot.spotify.rect if snapshot.spotify else None,
                minimized=bool(snapshot.spotify and snapshot.spotify.minimized),
                maximized=bool(snapshot.spotify and snapshot.spotify.maximized),
            )
    except Exception as exc:  # noqa: BLE001 - restoration is best effort
        log.warning("Could not restore Spotify window state: %s", exc)


def restore_focus(
    snapshot: Snapshot,
    new_window: WindowInfo,
    *,
    window_ops=windows_api,
    focus: bool = True,
    attempts: int = 5,
) -> bool:
    if not focus:
        return False

    if snapshot.spotify_was_foreground:
        return bool(window_ops.focus_window(new_window.hwnd, attempts=attempts))

    target = snapshot.foreground
    if target is None:
        log.info("No previous focused window; leaving focus alone")
        return False

    current = window_ops.get_foreground_window()
    if current is not None and current.hwnd not in {new_window.hwnd, target.hwnd}:
        log.info("Another app took focus during the restart; leaving it alone")
        return False

    still_open = any(window.hwnd == target.hwnd for window in window_ops.list_windows())
    if not still_open:
        log.info("The previously focused window is gone; leaving focus alone")
        return False

    return bool(window_ops.focus_window(target.hwnd, attempts=attempts))
