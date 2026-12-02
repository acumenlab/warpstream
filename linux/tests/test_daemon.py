from __future__ import annotations

import asyncio
from typing import Any

from warpstream.config import Config
from warpstream.daemon import Daemon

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
