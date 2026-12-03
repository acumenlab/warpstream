from __future__ import annotations

import asyncio
import dataclasses
from pathlib import Path

from warpstream.config import Config
from warpstream.daemon import Daemon
from warpstream.detect import AdEvent, MediaState
from warpstream.smtc import SmtcState
from warpstream.windows_api import WindowInfo


def window(hwnd: int, title: str = "Artist - Song") -> WindowInfo:
    return WindowInfo(
        hwnd=hwnd,
        pid=100,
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
        self.new_window = window(2)
        self.running = False

    def find_windows(self):
        return [self.new_window]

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
        return object()


class FakeWindowOps:
    def __init__(self) -> None:
        self.keys = []

    def choose_main_window(self, windows):
        return windows[0] if windows else None

    def send_media_key(self, vk):
        self.keys.append(vk)
        return True

    def get_foreground_window(self):
        return None

    def list_windows(self):
        return []

    def focus_window(self, hwnd, attempts=5):
        return True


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
