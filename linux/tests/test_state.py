from __future__ import annotations

from dataclasses import replace

import pytest

from warpstream.state import capture, restore, restore_focus
from warpstream.wm.base import Window


class FakeWM:
    name = "fake"

    def __init__(self, windows: list[Window]) -> None:
        self.windows = windows
        self.calls: list[tuple] = []

    async def list_windows(self) -> list[Window]:
        return list(self.windows)

    async def details(self, window_id: int) -> Window | None:
        return next((window for window in self.windows if window.id == window_id), None)

    async def activate(self, window_id: int) -> None:
        self.calls.append(("activate", window_id))
        self.windows = [
            replace(window, focused=(window.id == window_id)) for window in self.windows
        ]

    async def move_to_workspace(self, window_id: int, workspace: int) -> None:
        self.calls.append(("move", window_id, workspace))

    async def set_sticky(self, window_id: int, sticky: bool) -> None:
        self.calls.append(("sticky", window_id, sticky))

    async def minimize(self, window_id: int) -> None:
        self.calls.append(("minimize", window_id))

    async def unminimize(self, window_id: int) -> None:
        self.calls.append(("unminimize", window_id))

    async def maximize(self, window_id: int) -> None:
        self.calls.append(("maximize", window_id))

    async def unmaximize(self, window_id: int) -> None:
        self.calls.append(("unmaximize", window_id))

    async def shutdown(self) -> None:
        pass


SPOTIFY = Window(id=1, wm_class="Spotify", title="Spotify", pid=100, workspace=1)
FIREFOX = Window(
    id=2, wm_class="firefox", title="Firefox", pid=200, workspace=0, focused=True
)


@pytest.mark.asyncio
async def test_capture_records_focus_and_workspace() -> None:
    wm = FakeWM([SPOTIFY, FIREFOX])
    snapshot = await capture(wm)
    assert snapshot is not None
    assert snapshot.spotify_window.id == 1
    assert snapshot.spotify_workspace == 1
    assert snapshot.current_workspace == 0
    assert snapshot.focused_window is not None
    assert snapshot.focused_window.id == 2
    assert snapshot.spotify_was_focused is False


@pytest.mark.asyncio
async def test_capture_marks_spotify_focused() -> None:
    spotify = Window(
        id=1, wm_class="Spotify", title="Spotify", pid=100, workspace=0, focused=True
    )
    wm = FakeWM([spotify])
    snapshot = await capture(wm)
    assert snapshot is not None
    assert snapshot.spotify_was_focused is True


@pytest.mark.asyncio
async def test_restore_moves_window_and_focuses_previous() -> None:
    wm = FakeWM([SPOTIFY, FIREFOX])
    snapshot = await capture(wm)
    assert snapshot is not None

    new = Window(id=3, wm_class="Spotify", title="Spotify", pid=101, workspace=0)
    wm.windows = [new, FIREFOX]
    await restore(wm, snapshot, new)

    assert ("move", 3, 1) in wm.calls
    assert ("activate", 2) in wm.calls
    assert ("activate", 3) not in wm.calls


@pytest.mark.asyncio
async def test_restore_does_not_steal_focus_after_workspace_change() -> None:
    wm = FakeWM([SPOTIFY, FIREFOX])
    snapshot = await capture(wm)
    assert snapshot is not None

    new = Window(id=3, wm_class="Spotify", title="Spotify", pid=101, workspace=0)
    moved_firefox = Window(
        id=2, wm_class="firefox", title="Firefox", pid=200, workspace=2, focused=True
    )
    wm.windows = [new, moved_firefox]
    await restore(wm, snapshot, new)

    assert ("move", 3, 1) in wm.calls
    assert ("activate", 2) not in wm.calls


@pytest.mark.asyncio
async def test_restore_focuses_spotify_if_it_was_focused() -> None:
    spotify = Window(
        id=1, wm_class="Spotify", title="Spotify", pid=100, workspace=0, focused=True
    )
    wm = FakeWM([spotify])
    snapshot = await capture(wm)
    assert snapshot is not None

    new = Window(id=3, wm_class="Spotify", title="Spotify", pid=101, workspace=0)
    wm.windows = [new]
    await restore(wm, snapshot, new)

    assert ("activate", 3) in wm.calls


@pytest.mark.asyncio
async def test_restore_leaves_focus_if_previous_window_is_gone() -> None:
    wm = FakeWM([SPOTIFY, FIREFOX])
    snapshot = await capture(wm)
    assert snapshot is not None

    new = Window(id=3, wm_class="Spotify", title="Spotify", pid=101, workspace=0)
    wm.windows = [new]
    await restore(wm, snapshot, new)

    assert ("activate", 2) not in wm.calls
    assert ("activate", 3) not in wm.calls


@pytest.mark.asyncio
async def test_restore_refocuses_previous_when_spotify_steals_focus_on_its_workspace() -> None:
    wm = FakeWM([SPOTIFY, FIREFOX])
    snapshot = await capture(wm)
    assert snapshot is not None

    # Spotify relaunched on its original workspace and took focus there. This used
    # to look like a user workspace change, so focus was never restored.
    new = Window(
        id=3,
        wm_class="Spotify",
        title="Spotify",
        pid=101,
        workspace=1,
        focused=True,
    )
    previous = replace(FIREFOX, focused=False)
    wm.windows = [new, previous]
    await restore(wm, snapshot, new)

    assert ("move", 3, 1) not in wm.calls
    assert ("activate", 2) in wm.calls


@pytest.mark.asyncio
async def test_restore_focus_recheck_leaves_a_user_chosen_window_alone() -> None:
    wm = FakeWM([SPOTIFY, FIREFOX])
    snapshot = await capture(wm)
    assert snapshot is not None

    new = Window(id=3, wm_class="Spotify", title="Spotify", pid=101, workspace=0)
    user_window = replace(FIREFOX, focused=True)
    wm.windows = [new, user_window]
    await restore_focus(wm, snapshot, new, only_if_spotify_focused=True)

    assert wm.calls == []


@pytest.mark.asyncio
async def test_restore_focus_recheck_returns_focus_when_spotify_steals_it() -> None:
    wm = FakeWM([SPOTIFY, FIREFOX])
    snapshot = await capture(wm)
    assert snapshot is not None

    new = Window(
        id=3,
        wm_class="Spotify",
        title="Spotify",
        pid=101,
        workspace=1,
        focused=True,
    )
    previous = replace(FIREFOX, focused=False)
    wm.windows = [new, previous]
    await restore_focus(wm, snapshot, new, only_if_spotify_focused=True)

    assert ("activate", 2) in wm.calls


@pytest.mark.asyncio
async def test_restore_retries_when_spotify_steals_focus() -> None:
    class RacyWM(FakeWM):
        def __init__(self, windows: list[Window]) -> None:
            super().__init__(windows)
            self.activations = 0

        async def activate(self, window_id: int) -> None:
            self.calls.append(("activate", window_id))
            self.activations += 1
            if self.activations == 1:
                self.windows = [
                    replace(window, focused=False) for window in self.windows
                ]
            else:
                self.windows = [
                    replace(window, focused=(window.id == window_id))
                    for window in self.windows
                ]

    wm = RacyWM([SPOTIFY, FIREFOX])
    snapshot = await capture(wm)
    assert snapshot is not None

    new = Window(id=3, wm_class="Spotify", title="Spotify", pid=101, workspace=0)
    wm.windows = [new, FIREFOX]
    await restore(wm, snapshot, new)

    assert wm.activations == 2
    assert wm.calls[-1] == ("activate", 2)
