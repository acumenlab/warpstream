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
        if desktop_id is None:
            log.info(
                "Could not read Spotify's virtual desktop; desktop restoration "
                "will be skipped"
            )
    spotify_was_foreground = bool(
        foreground is not None
        and any(window.hwnd == foreground.hwnd for window in windows)
    )
    log.info(
        "Window snapshot: foreground=%s (%r), Spotify=%s, Spotify foreground=%s, "
        "desktop=%s",
        foreground.hwnd if foreground is not None else None,
        foreground.title if foreground is not None else "",
        spotify.hwnd if spotify is not None else None,
        spotify_was_foreground,
        "known" if desktop_id is not None else "unknown",
    )
    return Snapshot(
        foreground=foreground,
        spotify=spotify,
        spotify_was_foreground=spotify_was_foreground,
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
            current = window_ops.get_foreground_window()
            if (
                not snapshot.spotify_was_foreground
                and current is not None
                and current.hwnd == new_window.hwnd
            ):
                log.warning(
                    "Spotify still has focus; skipping virtual desktop restoration "
                    "so the user is not moved to another desktop"
                )
            else:
                moved = window_ops.move_window_to_desktop(
                    new_window.hwnd, snapshot.spotify_desktop_id
                )
                if not moved:
                    log.warning("Could not move Spotify to its original virtual desktop")
        elif restore_virtual_desktop:
            log.info("Spotify's virtual desktop is unknown; skipping desktop restoration")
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
    only_if_spotify_focused: bool = False,
) -> bool:
    if not focus:
        return False

    current = window_ops.get_foreground_window()
    spotify_focused = bool(
        current is not None
        and (current.hwnd == new_window.hwnd or current.pid == new_window.pid)
    )
    if only_if_spotify_focused and not spotify_focused:
        return False

    if snapshot.spotify_was_foreground:
        return bool(window_ops.focus_window(new_window.hwnd, attempts=attempts))

    target = snapshot.foreground
    if target is None:
        log.info("No previous focused window; leaving focus alone")
        return False

    # Ignore Spotify's own auxiliary windows; they are not a user focus change.
    if (
        current is not None
        and current.hwnd not in {new_window.hwnd, target.hwnd}
        and current.pid != new_window.pid
    ):
        log.info("Another app took focus during the restart; leaving it alone")
        return False

    still_open = any(window.hwnd == target.hwnd for window in window_ops.list_windows())
    if not still_open:
        log.info("The previously focused window is gone; leaving focus alone")
        return False

    focused = bool(window_ops.focus_window(target.hwnd, attempts=attempts))
    if not focused:
        log.warning("Could not restore focus to the previously focused window")
    return focused
