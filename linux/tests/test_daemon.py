from __future__ import annotations

import asyncio
from typing import Any

import warpstream.daemon as daemon_module
from warpstream.config import Config
from warpstream.daemon import Daemon
from warpstream.detect import AdEvent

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
