from __future__ import annotations

from warpstream.state import Snapshot, apply_window_state, capture, restore_focus
from warpstream.windows_api import WindowInfo


def window(hwnd: int, title: str, *, pid: int = 10) -> WindowInfo:
    return WindowInfo(
        hwnd=hwnd,
        pid=pid,
        title=title,
        class_name="Chrome_WidgetWin_1",
        rect=(0, 0, 400, 300),
        visible=True,
        minimized=False,
        maximized=False,
    )


class FakeWindowOps:
    def __init__(self, foreground=None, windows=None) -> None:
        self.foreground = foreground
        self.windows = windows or []
        self.focused = []
        self.applied = []
        self.moved = []

    def get_foreground_window(self):
        return self.foreground

    def choose_main_window(self, windows):
        return windows[0] if windows else None

    def get_window_desktop_id(self, hwnd):
        return b"desktop"

    def move_window_to_desktop(self, hwnd, desktop_id):
        self.moved.append((hwnd, desktop_id))
        return True

    def apply_window_state(self, window, **kwargs):
        self.applied.append((window, kwargs))

    def list_windows(self):
        return self.windows

    def focus_window(self, hwnd, attempts=5):
        self.focused.append(hwnd)
        self.foreground = window(hwnd, "focused")
        return True


class FakeSpotify:
    def __init__(self, windows) -> None:
        self.windows = windows

    def find_windows(self):
        return self.windows


def test_capture_marks_spotify_foreground() -> None:
    spotify = window(1, "Artist - Song", pid=42)
    ops = FakeWindowOps(foreground=spotify, windows=[spotify])
    snapshot = capture(ops, FakeSpotify([spotify]))
    assert snapshot.spotify_was_foreground is True
    assert snapshot.spotify == spotify
    assert snapshot.spotify_desktop_id == b"desktop"


def test_restore_previous_focus() -> None:
    previous = window(2, "Editor")
    spotify = window(1, "Spotify", pid=42)
    new_spotify = window(3, "Spotify", pid=43)
    ops = FakeWindowOps(foreground=new_spotify, windows=[previous, new_spotify])
    snapshot = Snapshot(foreground=previous, spotify=spotify, spotify_was_foreground=False)
    assert restore_focus(snapshot, new_spotify, window_ops=ops)
    assert ops.focused == [2]


def test_do_not_fight_a_new_foreground_app() -> None:
    previous = window(2, "Editor")
    spotify = window(1, "Spotify", pid=42)
    new_spotify = window(3, "Spotify", pid=43)
    other = window(99, "Browser")
    ops = FakeWindowOps(foreground=other, windows=[previous, new_spotify, other])
    snapshot = Snapshot(foreground=previous, spotify=spotify, spotify_was_foreground=False)
    assert not restore_focus(snapshot, new_spotify, window_ops=ops)
    assert ops.focused == []


def test_restore_spotify_if_it_was_foreground() -> None:
    spotify = window(1, "Spotify", pid=42)
    new_spotify = window(3, "Spotify", pid=43)
    ops = FakeWindowOps(foreground=new_spotify, windows=[new_spotify])
    snapshot = Snapshot(foreground=spotify, spotify=spotify, spotify_was_foreground=True)
    assert restore_focus(snapshot, new_spotify, window_ops=ops)
    assert ops.focused == [3]


def test_apply_window_state_restores_geometry_and_desktop() -> None:
    spotify = window(1, "Spotify", pid=42)
    new_spotify = window(3, "Spotify", pid=43)
    ops = FakeWindowOps()
    snapshot = Snapshot(
        foreground=None,
        spotify=spotify,
        spotify_was_foreground=False,
        spotify_desktop_id=b"desktop",
    )

    apply_window_state(snapshot, new_spotify, window_ops=ops)

    assert ops.moved == [(3, b"desktop")]
    assert ops.applied[0][0] == new_spotify
    assert ops.applied[0][1]["rect"] == spotify.rect


def test_apply_window_state_can_skip_geometry_but_keep_desktop() -> None:
    spotify = window(1, "Spotify", pid=42)
    new_spotify = window(3, "Spotify", pid=43)
    ops = FakeWindowOps()
    snapshot = Snapshot(
        foreground=None,
        spotify=spotify,
        spotify_was_foreground=False,
        spotify_desktop_id=b"desktop",
    )

    apply_window_state(
        snapshot,
        new_spotify,
        window_ops=ops,
        restore_window_state=False,
        restore_virtual_desktop=True,
    )

    assert ops.moved == [(3, b"desktop")]
    assert ops.applied == []


def test_apply_window_state_does_nothing_when_both_disabled() -> None:
    spotify = window(1, "Spotify", pid=42)
    new_spotify = window(3, "Spotify", pid=43)
    ops = FakeWindowOps()
    snapshot = Snapshot(
        foreground=None,
        spotify=spotify,
        spotify_was_foreground=False,
        spotify_desktop_id=b"desktop",
    )

    apply_window_state(
        snapshot,
        new_spotify,
        window_ops=ops,
        restore_window_state=False,
        restore_virtual_desktop=False,
    )

    assert ops.moved == []
    assert ops.applied == []
