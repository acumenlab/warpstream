from __future__ import annotations

import asyncio
from typing import Any

import warpstream.daemon as daemon_module
from warpstream.config import Config
from warpstream.daemon import Daemon
from warpstream.detect import AdEvent
from warpstream.state import Snapshot
from warpstream.wm.base import Window

TRACK_A = {
    "mpris:trackid": "/com/spotify/track/a",
    "xesam:url": "https://open.spotify.com/track/a",
    "xesam:title": "Track A",
}

TRACK_B = {
    "mpris:trackid": "/com/spotify/track/b",
    "xesam:url": "https://open.spotify.com/track/b",
    "xesam:title": "Track B",
}


class FakeWatcher:
    def __init__(self, metadata: dict[str, Any], status: str = "Playing") -> None:
        self.metadata = metadata
        self.status = status
        self.next_calls = 0
        self.play_calls = 0

    async def get_state(self) -> tuple[dict[str, Any], str]:
        return self.metadata, self.status

    async def next_track(self) -> bool:
        self.next_calls += 1
        self.metadata = TRACK_B
        self.status = "Playing"
        return True

    async def play(self) -> bool:
        self.play_calls += 1
        return True


async def test_ensure_next_track_skips_a_resumed_previous_track() -> None:
    daemon = Daemon(Config())
    watcher = FakeWatcher(TRACK_A)
    daemon.watcher = watcher  # type: ignore[assignment]

    await daemon._ensure_next_track(TRACK_A["mpris:trackid"])

    assert watcher.next_calls == 1


async def test_ensure_next_track_leaves_a_different_track_alone() -> None:
    daemon = Daemon(Config())
    watcher = FakeWatcher(TRACK_B)
    daemon.watcher = watcher  # type: ignore[assignment]

    await daemon._ensure_next_track(TRACK_A["mpris:trackid"])

    assert watcher.next_calls == 0


async def test_ensure_next_track_ignores_a_paused_player() -> None:
    daemon = Daemon(Config())
    watcher = FakeWatcher(TRACK_A, status="Paused")
    daemon.watcher = watcher  # type: ignore[assignment]

    await daemon._ensure_next_track(TRACK_A["mpris:trackid"])

    assert watcher.next_calls == 0


async def test_detector_records_the_last_track_before_an_ad() -> None:
    daemon = Daemon(Config())

    async def ignore(event) -> None:
        return None

    daemon._handle_ad = ignore  # type: ignore[method-assign]

    daemon._on_mpris_event(TRACK_A, "Playing")
    assert daemon.last_track_identity == TRACK_A["mpris:trackid"]

    ad = {
        "mpris:trackid": "/com/spotify/ad/1",
        "xesam:url": "https://open.spotify.com/ad/1",
    }
    daemon._on_mpris_event(ad, "Playing")
    await asyncio.sleep(0)
    assert daemon.last_track_identity == TRACK_A["mpris:trackid"]


class RestartWatcher:
    def __init__(self, metadata: dict[str, Any] | None = None) -> None:
        self.metadata = metadata or TRACK_A
        self.status = "Playing"
        self.play_calls = 0
        self.next_calls = 0
        self.detach_calls = 0

    async def get_state(self) -> tuple[dict[str, Any], str]:
        return self.metadata, self.status

    async def play(self) -> bool:
        self.play_calls += 1
        return True

    async def next_track(self) -> bool:
        self.next_calls += 1
        return True

    async def wait_until_attached(self, timeout: float) -> bool:
        return True

    def force_detach(self, reason: str = "forced") -> None:
        self.detach_calls += 1


def _restart_config() -> Config:
    config = Config()
    config.restore.enabled = False
    config.restart.cooldown_s = 0
    return config


def _patch_restart(monkeypatch) -> None:
    async def noop_quit(*args, **kwargs) -> bool:
        return True

    async def fake_launch(command: list[str]):
        return object()

    monkeypatch.setattr(daemon_module, "find_main_pid", lambda: 123)
    monkeypatch.setattr(daemon_module, "quit_spotify", noop_quit)
    monkeypatch.setattr(daemon_module, "launch_spotify", fake_launch)


async def test_restart_sends_mpris_play(monkeypatch) -> None:
    _patch_restart(monkeypatch)
    daemon = Daemon(_restart_config())
    watcher = RestartWatcher()
    daemon.watcher = watcher  # type: ignore[assignment]

    ok = await daemon._restart(AdEvent(identity="test", metadata={}, detected_at=0))

    assert ok is True
    assert watcher.play_calls == 1
    assert daemon.last_play_sent is True
    assert watcher.detach_calls == 1


async def test_restart_skips_to_next_when_previous_track_resumes(monkeypatch) -> None:
    _patch_restart(monkeypatch)
    daemon = Daemon(_restart_config())
    watcher = RestartWatcher(TRACK_A)
    daemon.watcher = watcher  # type: ignore[assignment]
    daemon.last_track_identity = TRACK_A["mpris:trackid"]

    ok = await daemon._restart(AdEvent(identity="test", metadata={}, detected_at=0))

    assert ok is True
    assert watcher.play_calls == 1
    assert watcher.next_calls == 1


async def test_restart_can_skip_the_next_track_guard(monkeypatch) -> None:
    _patch_restart(monkeypatch)
    daemon = Daemon(_restart_config())
    watcher = RestartWatcher(TRACK_A)
    daemon.watcher = watcher  # type: ignore[assignment]
    daemon.last_track_identity = TRACK_A["mpris:trackid"]

    ok = await daemon._restart(
        AdEvent(identity="test", metadata={}, detected_at=0),
        skip_next_track=True,
    )

    assert ok is True
    assert watcher.play_calls == 1
    assert watcher.next_calls == 0


async def test_restart_restores_focus_before_resuming_playback(monkeypatch) -> None:
    _patch_restart(monkeypatch)
    config = Config()
    config.restart.cooldown_s = 0
    daemon = Daemon(config)
    watcher = RestartWatcher()
    daemon.watcher = watcher  # type: ignore[assignment]

    snapshot = Snapshot(
        current_workspace=0,
        focused_window=Window(
            id=2, wm_class="firefox", title="Firefox", pid=200, workspace=0
        ),
        spotify_window=Window(
            id=1, wm_class="Spotify", title="Spotify", pid=100, workspace=1
        ),
        spotify_was_focused=False,
        spotify_workspace=1,
        spotify_minimized=False,
        spotify_maximized=False,
        spotify_sticky=False,
    )
    new_window = Window(
        id=3,
        wm_class="Spotify",
        title="Spotify",
        pid=101,
        workspace=0,
        focused=True,
    )
    order: list[str] = []
    focus_calls: list[dict[str, Any]] = []

    async def fake_capture(spotify_pid):
        return snapshot

    async def fake_wait(snapshot):
        return new_window

    async def fake_apply(*args, **kwargs):
        order.append("apply")

    async def fake_restore(*args, **kwargs):
        order.append("focus")
        focus_calls.append(kwargs)

    async def fake_attach(timeout):
        order.append("attach")
        return True

    async def fake_play():
        order.append("play")
        return True

    async def fake_wait_for_music(*args, **kwargs):
        order.append("wait_music")
        return True

    monkeypatch.setattr(daemon, "_capture_snapshot", fake_capture)
    monkeypatch.setattr(daemon, "_wait_for_new_window", fake_wait)
    monkeypatch.setattr(daemon, "_wait_for_music", fake_wait_for_music)
    monkeypatch.setattr(daemon_module, "apply_window_state", fake_apply)
    monkeypatch.setattr(daemon_module, "restore_focus", fake_restore)
    monkeypatch.setattr(watcher, "wait_until_attached", fake_attach)
    monkeypatch.setattr(watcher, "play", fake_play)

    ok = await daemon._restart(AdEvent(identity="test", metadata={}, detected_at=0))

    assert ok is True
    assert order.index("focus") < order.index("apply")
    assert order.index("focus") < order.index("attach")
    assert order.index("focus") < order.index("play")
    assert order.index("focus") < order.index("wait_music")
    assert focus_calls[-1]["only_if_spotify_focused"] is True


class StubBackend:
    def __init__(self, name: str) -> None:
        self.name = name
        self.shutdown_calls = 0

    async def shutdown(self) -> None:
        self.shutdown_calls += 1


class FakeBackendManager:
    def __init__(self, backend: StubBackend) -> None:
        self.backend = backend
        self.get_calls: list[float] = []
        self.refresh_calls = 0
        self.shutdown_calls = 0

    async def get(self, *, gnome_wait_s: float = 0.0):
        self.get_calls.append(gnome_wait_s)
        return self.backend

    async def refresh(self):
        self.refresh_calls += 1
        return self.backend

    async def shutdown(self) -> None:
        self.shutdown_calls += 1


async def test_ensure_backend_resolves_lazily(monkeypatch) -> None:
    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("XDG_SESSION_TYPE", "x11")
    daemon = Daemon(Config())
    backend = StubBackend("gnome")
    manager = FakeBackendManager(backend)
    daemon._backend = manager  # type: ignore[assignment]
    daemon._wm = None

    assert await daemon._ensure_backend() is backend
    assert manager.get_calls == [0.0]


async def test_ensure_backend_waits_for_gnome_on_wayland(monkeypatch) -> None:
    monkeypatch.setenv("XDG_SESSION_TYPE", "wayland")
    daemon = Daemon(Config())
    backend = StubBackend("x11")
    manager = FakeBackendManager(backend)
    daemon._backend = manager  # type: ignore[assignment]
    daemon._wm = None

    assert await daemon._ensure_backend() is backend
    assert manager.get_calls == [daemon_module.GNOME_RETRY_WAIT_S]


async def test_capture_snapshot_refreshes_once_after_a_failure(monkeypatch) -> None:
    daemon = Daemon(Config())
    backend = StubBackend("x11")
    manager = FakeBackendManager(backend)
    daemon._backend = manager  # type: ignore[assignment]
    daemon._wm = None

    results = iter([None, "snapshot"])
    calls: list[tuple[object, int | None]] = []

    async def fake_capture(wm, spotify_pid):
        calls.append((wm, spotify_pid))
        return next(results)

    monkeypatch.setattr(daemon_module, "capture", fake_capture)

    assert await daemon._capture_snapshot(42) == "snapshot"
    assert manager.refresh_calls == 1
    assert len(calls) == 2


async def test_injected_window_manager_is_never_replaced() -> None:
    backend = StubBackend("gnome")
    daemon = Daemon(Config(), wm=backend)  # type: ignore[arg-type]

    assert await daemon._ensure_backend() is backend
    assert daemon._backend is None


async def test_shutdown_closes_the_backend_manager() -> None:
    daemon = Daemon(Config())
    backend = StubBackend("gnome")
    manager = FakeBackendManager(backend)
    daemon._backend = manager  # type: ignore[assignment]
    daemon._wm = backend

    await daemon.shutdown()

    assert manager.shutdown_calls == 1
    assert daemon._backend is None
    assert daemon._wm is None
