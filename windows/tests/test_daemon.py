from __future__ import annotations

import asyncio
import dataclasses
from pathlib import Path

from warpstream.config import Config
from warpstream.daemon import Daemon
from warpstream.detect import AdEvent, MediaState
from warpstream.smtc import SmtcState
from warpstream.windows_api import WindowInfo


def window(hwnd: int, title: str = "Artist - Song", *, pid: int = 100) -> WindowInfo:
    return WindowInfo(
        hwnd=hwnd,
        pid=pid,
        title=title,
        class_name="Chrome_WidgetWin_1",
        rect=(0, 0, 800, 600),
        visible=True,
        minimized=False,
        maximized=False,
    )


class FakeSmtc:
    def __init__(self) -> None:
        self.state = SmtcState(
            title="Song",
            artist="Artist",
            album="Album",
            playback_status="PLAYING",
            source_app="Spotify.exe",
        )
        self.played = False
        self.skipped = False

    async def connect(self) -> None:
        return None

    def invalidate(self) -> None:
        return None

    async def read(self):
        return self.state

    async def play(self) -> bool:
        self.played = True
        self.state = dataclasses.replace(self.state, playback_status="PLAYING")
        return True

    async def next(self) -> bool:
        self.skipped = True
        return True


class FakeSpotify:
    def __init__(self) -> None:
        self.quit_called = False
        self.launched = False
        self.old_window = window(1, "Spotify", pid=100)
        self.new_window = window(2, "Spotify", pid=101)
        self.windows = [self.old_window]
        self.running = False

    def find_windows(self):
        return list(self.windows)

    def is_running(self):
        return self.running

    def choose_main_window(self, windows):
        return windows[0] if windows else None

    def quit_spotify(self, timeout):
        self.quit_called = True
        return True

    def resolve_executable(self, configured):
        return Path("Spotify.exe")

    def launch_spotify(self, executable):
        self.launched = True
        self.windows = [self.new_window]
        return object()


class FakeWindowOps:
    def __init__(self, foreground=None, windows=None) -> None:
        self.foreground = foreground
        self.windows = windows or []
        self.keys = []
        self.focused = []
        self.applied = []
        self.moved = []
        self.events = []
        self.focus_result = True
        self.move_result = True

    def choose_main_window(self, windows):
        return windows[0] if windows else None

    def send_media_key(self, vk):
        self.keys.append(vk)
        return True

    def get_foreground_window(self):
        return self.foreground

    def list_windows(self):
        return self.windows

    def get_window_desktop_id(self, hwnd):
        return b"desktop"

    def move_window_to_desktop(self, hwnd, desktop_id):
        self.moved.append((hwnd, desktop_id))
        self.events.append(("move", hwnd))
        return self.move_result

    def apply_window_state(self, window, **kwargs):
        self.applied.append((window, kwargs))
        self.events.append(("apply", window.hwnd))

    def focus_window(self, hwnd, attempts=5):
        self.focused.append(hwnd)
        self.events.append(("focus", hwnd))
        if self.focus_result:
            self.foreground = window(hwnd, "focused")
        return self.focus_result


class FakeAudio:
    def __init__(self) -> None:
        self.muted = []

    def is_muted(self):
        return False

    def set_muted(self, muted):
        self.muted.append(muted)
        return True


def test_restart_launches_and_resumes(tmp_path) -> None:
    config = Config()
    config.restore.enabled = False
    config.restart.cooldown_s = 0
    smtc = FakeSmtc()
    spotify = FakeSpotify()
    daemon = Daemon(
        config,
        smtc=smtc,
        spotify_ops=spotify,
        window_ops=FakeWindowOps(),
        audio_ops=FakeAudio(),
    )
    daemon.pending_file = tmp_path / "restart.pending"
    event = AdEvent(
        identity="test",
        state=MediaState(window_title="Advertisement", playback_status="PLAYING"),
        detected_at=0.0,
    )
    assert asyncio.run(daemon._restart(event))
    assert spotify.quit_called
    assert spotify.launched
    assert smtc.played
    assert daemon.last_play_sent
    assert not daemon.pending_file.exists()


def test_recovery_launches_spotify_after_interrupted_restart(tmp_path) -> None:
    config = Config()
    spotify = FakeSpotify()
    spotify.running = False
    daemon = Daemon(
        config,
        smtc=FakeSmtc(),
        spotify_ops=spotify,
        window_ops=FakeWindowOps(),
        audio_ops=FakeAudio(),
    )
    daemon.pending_file = tmp_path / "restart.pending"
    daemon.pending_file.write_text("restart in progress", encoding="utf-8")

    daemon._recover_interrupted_restart()

    assert spotify.launched
    assert not daemon.pending_file.exists()


def test_recovery_clears_marker_without_relaunching_when_spotify_runs(tmp_path) -> None:
    config = Config()
    spotify = FakeSpotify()
    spotify.running = True
    daemon = Daemon(
        config,
        smtc=FakeSmtc(),
        spotify_ops=spotify,
        window_ops=FakeWindowOps(),
        audio_ops=FakeAudio(),
    )
    daemon.pending_file = tmp_path / "restart.pending"
    daemon.pending_file.write_text("restart in progress", encoding="utf-8")

    daemon._recover_interrupted_restart()

    assert not spotify.launched
    assert not daemon.pending_file.exists()


def test_fallback_mutes_when_skip_fails() -> None:
    config = Config()
    config.restart.fallback = "next"
    config.audio.mute_fallback = True
    fake_audio = FakeAudio()
    daemon = Daemon(
        config,
        smtc=FakeSmtc(),
        spotify_ops=FakeSpotify(),
        window_ops=FakeWindowOps(),
        audio_ops=fake_audio,
    )
    asyncio.run(daemon._fallback())
    assert True in fake_audio.muted
    assert daemon._muted_for_fallback


def test_mute_only_skips_the_restart() -> None:
    config = Config()
    config.audio.mute_only = True
    spotify = FakeSpotify()
    fake_audio = FakeAudio()
    daemon = Daemon(
        config,
        smtc=FakeSmtc(),
        spotify_ops=spotify,
        window_ops=FakeWindowOps(),
        audio_ops=fake_audio,
    )
    event = AdEvent(
        identity="ad",
        state=MediaState(window_title="Advertisement", playback_status="PLAYING"),
        detected_at=0.0,
    )
    assert asyncio.run(daemon._handle_ad(event))
    assert not spotify.quit_called
    assert fake_audio.muted == [True]


def test_restart_restores_focus_before_and_after_moving_spotify(tmp_path) -> None:
    config = Config()
    config.restart.cooldown_s = 0
    config.restore.restore_virtual_desktop = True
    previous = window(10, "Editor", pid=500)
    spotify = FakeSpotify()
    ops = FakeWindowOps(foreground=previous, windows=[previous, spotify.new_window])
    daemon = Daemon(
        config,
        smtc=FakeSmtc(),
        spotify_ops=spotify,
        window_ops=ops,
        audio_ops=FakeAudio(),
    )
    daemon.pending_file = tmp_path / "restart.pending"
    event = AdEvent(
        identity="test",
        state=MediaState(window_title="Advertisement", playback_status="PLAYING"),
        detected_at=0.0,
    )

    assert asyncio.run(daemon._restart(event))

    focus_events = [
        index
        for index, item in enumerate(ops.events)
        if item == ("focus", previous.hwnd)
    ]
    move_index = ops.events.index(("move", spotify.new_window.hwnd))
    apply_index = ops.events.index(("apply", spotify.new_window.hwnd))
    assert focus_events[0] < move_index < apply_index < focus_events[1]
    # The final conditional restore is skipped because focus is already back.
    assert len(focus_events) == 2


def test_poll_once_does_not_restart_for_lagging_ad_window_after_ad_ends() -> None:
    config = Config()
    smtc = FakeSmtc()
    spotify = FakeSpotify()
    daemon = Daemon(
        config,
        dry_run=True,
        smtc=smtc,
        spotify_ops=spotify,
        window_ops=FakeWindowOps(),
        audio_ops=FakeAudio(),
    )

    smtc.state = dataclasses.replace(
        smtc.state, title="Old Song", artist="Old Artist", playback_status="PLAYING"
    )
    spotify.windows = [window(1, "Old Artist - Old Song", pid=100)]
    asyncio.run(daemon.poll_once())
    assert daemon.restart_count == 0

    # A third-party ad slot whose SMTC metadata has already caught up to the
    # creative must still be detected at its start.
    smtc.state = dataclasses.replace(
        smtc.state,
        title="Everywhere you want to be.",
        artist="Visa",
        playback_status="PLAYING",
    )
    spotify.windows = [window(1, "Everywhere you want to be.", pid=100)]
    asyncio.run(daemon.poll_once())
    assert daemon.restart_count == 1
    first_ad = daemon.last_ad
    assert first_ad is not None

    # The ad ends: SMTC moves to the next song while the window still shows the ad.
    smtc.state = dataclasses.replace(
        smtc.state, title="Next Song", artist="Next Artist", playback_status="PLAYING"
    )
    spotify.windows = [window(1, "Everywhere you want to be.", pid=100)]
    asyncio.run(daemon.poll_once())

    assert daemon.restart_count == 1
    assert daemon.last_ad == first_ad
    assert not spotify.quit_called
    assert not spotify.launched


def test_restart_keeps_spotify_focused_when_it_was_foreground(tmp_path) -> None:
    config = Config()
    config.restart.cooldown_s = 0
    spotify = FakeSpotify()
    ops = FakeWindowOps(
        foreground=spotify.old_window, windows=[spotify.old_window]
    )
    daemon = Daemon(
        config,
        smtc=FakeSmtc(),
        spotify_ops=spotify,
        window_ops=ops,
        audio_ops=FakeAudio(),
    )
    daemon.pending_file = tmp_path / "restart.pending"
    event = AdEvent(
        identity="test",
        state=MediaState(window_title="Advertisement", playback_status="PLAYING"),
        detected_at=0.0,
    )

    assert asyncio.run(daemon._restart(event))

    assert ("focus", spotify.old_window.hwnd) not in ops.events
    assert ops.events.count(("focus", spotify.new_window.hwnd)) == 2
