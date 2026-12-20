"""The Windows daemon: detect an ad, restart Spotify, restore state, resume."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from enum import StrEnum

from . import audio, spotify, state, windows_api
from .config import DEFAULT_STATE_DIR, Config
from .detect import AdDetector, AdEvent, MediaState, ad_identity
from .loopguard import LoopGuard
from .smtc import SmtcClient, SmtcState
from .windows_api import VK_MEDIA_NEXT_TRACK, VK_MEDIA_PLAY_PAUSE, WindowInfo

log = logging.getLogger(__name__)


class State(StrEnum):
    IDLE = "idle"
    SNAPSHOT = "snapshot"
    MUTE = "mute"
    QUIT = "quit"
    LAUNCH = "launch"
    RESTORE = "restore"
    RESUME = "resume"
    VERIFY = "verify"
    COOLDOWN = "cooldown"
    FALLBACK = "fallback"


class Daemon:
    def __init__(
        self,
        config: Config,
        *,
        dry_run: bool = False,
        smtc=None,
        spotify_ops=None,
        window_ops=None,
        audio_ops=None,
    ) -> None:
        self.config = config
        self.dry_run = dry_run
        self.smtc = smtc or SmtcClient()
        self.spotify_ops = spotify_ops or spotify
        self.window_ops = window_ops or windows_api
        self.audio_ops = audio_ops or audio
        self.detector = AdDetector(
            debounce_ms=config.detection.debounce_ms,
            ad_titles=tuple(config.detection.ad_titles),
            ad_artists=tuple(config.detection.ad_artists),
            title_pattern_heuristic=config.detection.title_pattern_heuristic,
            use_smtc_playback_gate=config.detection.use_smtc_playback_gate,
        )
        self.loopguard = LoopGuard(
            max_per_break=config.restart.max_per_break,
            max_per_hour=config.restart.max_per_hour,
            cooldown_s=config.restart.cooldown_s,
        )
        self._state = State.IDLE
        self._restart_lock = asyncio.Lock()
        self._stop = asyncio.Event()
        self._muted_for_fallback = False
        self._skip_next_track = False
        self.pending_file = DEFAULT_STATE_DIR / "restart.pending"
        self.last_ad: AdEvent | None = None
        self.last_track_identity: str | None = None
        self.last_play_sent = False
        self.restart_count = 0

    @property
    def state(self) -> State:
        return self._state

    def _set_state(self, new_state: State) -> None:
        if new_state != self._state:
            log.info("state: %s -> %s", self._state.value, new_state.value)
            self._state = new_state

    async def _start(self) -> None:
        self._recover_interrupted_restart()
        try:
            await self.smtc.connect()
        except Exception as exc:  # noqa: BLE001 - title-only mode still works
            log.warning("SMTC is unavailable; using window-title detection only: %s", exc)

    def _recover_interrupted_restart(self) -> None:
        """If we died between quitting and relaunching, bring Spotify back."""
        try:
            pending = self.pending_file.exists()
        except OSError:
            return
        if not pending:
            return
        if self.spotify_ops.is_running():
            self._clear_pending()
            return
        log.warning("Recovering from an interrupted restart; launching Spotify")
        executable = self.spotify_ops.resolve_executable(self.config.spotify.executable)
        self.spotify_ops.launch_spotify(executable)
        self._clear_pending()

    def _clear_pending(self) -> None:
        with contextlib.suppress(OSError):
            self.pending_file.unlink(missing_ok=True)

    def _mark_pending(self) -> None:
        with contextlib.suppress(OSError):
            self.pending_file.parent.mkdir(parents=True, exist_ok=True)
            self.pending_file.write_text("restart in progress", encoding="utf-8")

    async def run(self, duration: float = 0.0, force_restart: bool = False) -> None:
        await self._start()
        suffix = " (dry-run)" if self.dry_run else ""
        log.info("WarpStream is watching Spotify%s", suffix)

        deadline = time.monotonic() + duration if duration > 0 else None
        try:
            if force_restart:
                event = AdEvent(
                    identity="manual",
                    state=MediaState(),
                    detected_at=time.monotonic(),
                )
                await self._handle_ad(event)
            while not self._stop.is_set():
                if deadline is not None and time.monotonic() >= deadline:
                    break
                await self.poll_once()
                wait = self.config.detection.poll_interval_s
                if deadline is not None:
                    wait = min(wait, max(0.0, deadline - time.monotonic()))
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._stop.wait(), timeout=max(0.01, wait))
        finally:
            await self.shutdown()

    async def run_ad_test(self) -> bool:
        """Treat the current track as an ad and run the full restart sequence."""
        await self._start()
        try:
            media, smtc_state, _ = await self._sample()
            if smtc_state is None:
                log.error("Spotify is not publishing an SMTC session; start Spotify first")
                return False

            if self.dry_run:
                log.info(
                    "[dry-run] would treat this track as an ad: %s",
                    media.effective_title,
                )
                await self._dry_run_restart(
                    AdEvent(
                        identity="manual-test",
                        state=media,
                        detected_at=time.monotonic(),
                    )
                )
                return True

            if not smtc_state.playing:
                log.info("Starting playback before the ad test")
                await self.smtc.play()
                if not await self._wait_for_playback(10.0):
                    log.error("Could not start playback; the ad test needs Spotify playing")
                    return False
                media, smtc_state, _ = await self._sample()

            log.info("Treating the current track as an ad: %s", media.effective_title)
            self._skip_next_track = True
            event = AdEvent(
                identity="manual-test",
                state=media,
                detected_at=time.monotonic(),
            )
            result = await self._restart(event, skip_next_track=True)
            if result and self.last_play_sent:
                log.info("Ad test complete: Spotify restarted and playback resumed")
                return True
            log.error(
                "Ad test failed: restart=%s play_sent=%s", result, self.last_play_sent
            )
            return False
        except Exception:  # noqa: BLE001
            log.exception("Ad test failed")
            return False
        finally:
            self._skip_next_track = False
            await self.shutdown()

    async def shutdown(self) -> None:
        self._stop.set()
        if self._muted_for_fallback:
            await asyncio.to_thread(self.audio_ops.set_muted, False)
            self._muted_for_fallback = False

    def stop(self) -> None:
        self._stop.set()

    async def poll_once(self) -> None:
        media, smtc_state, _ = await self._sample()
        if self.config.detection.log_raw_metadata:
            log.debug(
                "raw state: window=%r smtc=%r status=%s",
                media.window_title,
                smtc_state,
                media.playback_status,
            )

        matched = self.detector.matches(media)
        if self._muted_for_fallback and not matched:
            if await asyncio.to_thread(self.audio_ops.set_muted, False):
                log.info("Ad ended; restored Spotify audio")
            self._muted_for_fallback = False
        if media.playback_status.upper() == "PLAYING" and not matched:
            self.last_track_identity = ad_identity(media)

        event = self.detector.feed(media)
        if event is not None and not self._restart_lock.locked():
            await self._handle_ad(event)

    async def _handle_ad(self, event: AdEvent) -> bool:
        result = False
        try:
            async with self._restart_lock:
                self.last_ad = event
                log.info("Ad detected: %s", event.state.effective_title or event.identity)
                if self.config.audio.mute_only:
                    log.info("Mute-only mode: muting Spotify instead of restarting")
                    await self._mute_for_ad()
                    return True
                decision = self.loopguard.check(event.identity)
                if not decision.allowed:
                    log.warning("Restart skipped: %s", decision.reason)
                    if decision.fallback:
                        await self._fallback()
                    return False

                self.loopguard.record(event.identity)
                self.restart_count += 1
                if self.dry_run:
                    await self._dry_run_restart(event)
                    result = True
                else:
                    result = await self._restart(
                        event, skip_next_track=self._skip_next_track
                    )
                    if not result:
                        await self._fallback()
                return result
        except Exception:  # noqa: BLE001 - a failed restart must not kill the daemon
            log.exception("Restart failed for %s", event.identity)
            self._set_state(State.IDLE)
            return False

    async def _dry_run_restart(self, event: AdEvent) -> None:
        self._set_state(State.SNAPSHOT)
        log.info("[dry-run] snapshot foreground window and Spotify window state")
        self._set_state(State.QUIT)
        log.info("[dry-run] quit Spotify")
        self._set_state(State.LAUNCH)
        log.info("[dry-run] launch Spotify minimized")
        self._set_state(State.RESTORE)
        log.info("[dry-run] restore Spotify window, desktop, and focus")
        self._set_state(State.RESUME)
        log.info("[dry-run] send Play")
        self._set_state(State.COOLDOWN)
        await asyncio.sleep(0.25)
        self._set_state(State.IDLE)

    async def _restart(self, event: AdEvent, *, skip_next_track: bool = False) -> bool:
        self._set_state(State.SNAPSHOT)
        previous_track = self.last_track_identity
        self.last_play_sent = False

        snapshot = None
        if self.config.restore.enabled:
            snapshot = state.capture(self.window_ops, self.spotify_ops)
            if snapshot.spotify is None:
                log.warning("Could not find the Spotify window; continuing without restoration")
        old_hwnd = snapshot.spotify.hwnd if snapshot and snapshot.spotify else None

        muted_before = None
        if self.config.audio.mute_during_restart:
            self._set_state(State.MUTE)
            muted_before = await asyncio.to_thread(self.audio_ops.is_muted)
            await asyncio.to_thread(self.audio_ops.set_muted, True)

        try:
            self._set_state(State.QUIT)
            self._mark_pending()
            if not await asyncio.to_thread(
                self.spotify_ops.quit_spotify, self.config.spotify.quit_timeout_s
            ):
                log.error("Spotify did not exit")
                return False
            # Cached WinRT objects point at the dead process and can return stale data.
            self.smtc.invalidate()

            self._set_state(State.LAUNCH)
            executable = self.spotify_ops.resolve_executable(
                self.config.spotify.executable
            )
            process = await asyncio.to_thread(self.spotify_ops.launch_spotify, executable)
            if process is None:
                return False

            new_window = await self._wait_for_new_window(
                old_hwnd, self.config.spotify.startup_timeout_s
            )
            if new_window is None:
                # A cold Store activation can race with the old instance's shutdown and
                # leave a launcher splash behind. Clear it and try once more.
                log.warning("Spotify did not open a window; retrying the launch once")
                await asyncio.to_thread(
                    self.spotify_ops.quit_spotify, self.config.spotify.quit_timeout_s
                )
                await asyncio.to_thread(self.spotify_ops.launch_spotify, executable)
                new_window = await self._wait_for_new_window(
                    old_hwnd, self.config.spotify.startup_timeout_s
                )
            if snapshot is not None and new_window is not None:
                self._set_state(State.RESTORE)
                # Hand focus back before moving Spotify. Moving a focused window can
                # follow it to another virtual desktop and leave the user there.
                if not snapshot.spotify_was_foreground:
                    state.restore_focus(
                        snapshot,
                        new_window,
                        window_ops=self.window_ops,
                        focus=self.config.restore.restore_focus,
                        attempts=self.config.restore.focus_restore_attempts,
                    )
                state.apply_window_state(
                    snapshot,
                    new_window,
                    window_ops=self.window_ops,
                    restore_window_state=self.config.restore.restore_window_state,
                    restore_virtual_desktop=self.config.restore.restore_virtual_desktop,
                )
                # Restore focus again before the slower SMTC/Play/verification work
                # gives Spotify time to steal it.
                state.restore_focus(
                    snapshot,
                    new_window,
                    window_ops=self.window_ops,
                    focus=self.config.restore.restore_focus,
                    attempts=self.config.restore.focus_restore_attempts,
                )
            elif new_window is None:
                log.warning("New Spotify window not found; skipping restoration")

            self._set_state(State.RESUME)
            self.smtc.invalidate()
            if await self._wait_for_smtc(self.config.spotify.startup_timeout_s):
                played = await self.smtc.play()
                self.last_play_sent = bool(played)
                if not played:
                    log.warning("SMTC Play was not delivered; sending a media key")
                    self.last_play_sent = self.window_ops.send_media_key(
                        VK_MEDIA_PLAY_PAUSE
                    )
            else:
                log.warning("Spotify SMTC did not return; sending a media key")
                self.last_play_sent = self.window_ops.send_media_key(
                    VK_MEDIA_PLAY_PAUSE
                )

            self._set_state(State.VERIFY)
            ok = await self._wait_for_music()
            if ok:
                if previous_track is not None and not skip_next_track:
                    await self._ensure_next_track(previous_track)
            else:
                log.warning("Playback did not resume to a non-ad track")

            # Spotify can steal focus again while it finishes starting. Only re-assert
            # focus if it actually did, so a user who switched apps is left alone.
            if snapshot is not None and new_window is not None:
                state.restore_focus(
                    snapshot,
                    new_window,
                    window_ops=self.window_ops,
                    focus=self.config.restore.restore_focus,
                    attempts=self.config.restore.focus_restore_attempts,
                    only_if_spotify_focused=True,
                )

            self._set_state(State.COOLDOWN)
            await asyncio.sleep(min(self.config.restart.cooldown_s, 5.0))
            return ok
        except Exception:  # noqa: BLE001
            log.exception("Restart sequence failed")
            return False
        finally:
            self._clear_pending()
            if muted_before is not None:
                await asyncio.to_thread(self.audio_ops.set_muted, muted_before)
            self._set_state(State.IDLE)

    async def _sample(self) -> tuple[MediaState, SmtcState | None, WindowInfo | None]:
        smtc_state = await self.smtc.read()
        windows = self.spotify_ops.find_windows()
        spotify_window = self.window_ops.choose_main_window(windows)
        window_title = spotify_window.title if spotify_window else ""
        window_pid = spotify_window.pid if spotify_window else None

        if smtc_state is None:
            return (
                MediaState(
                    title=window_title,
                    playback_status="UNKNOWN",
                    window_title=window_title,
                    window_pid=window_pid,
                ),
                None,
                spotify_window,
            )
        return (
            MediaState(
                title=smtc_state.title,
                artist=smtc_state.artist,
                album=smtc_state.album,
                playback_status=smtc_state.playback_status,
                source_app=smtc_state.source_app,
                window_title=window_title,
                window_pid=window_pid,
            ),
            smtc_state,
            spotify_window,
        )

    async def _wait_for_new_window(
        self, old_hwnd: int | None, timeout: float
    ) -> WindowInfo | None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            windows = self.spotify_ops.find_windows()
            candidates = [
                window
                for window in windows
                if window.hwnd != old_hwnd
                and window.visible
                and window.title
                and window.area > 0
            ]
            if candidates:
                return self.window_ops.choose_main_window(candidates)
            # Poll quickly: the new window appears on the user's current desktop and
            # activates itself, so every millisecond until it is moved matters.
            await asyncio.sleep(0.02)
        return None

    async def _wait_for_smtc(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if await self.smtc.read() is not None:
                return True
            await asyncio.sleep(0.2)
        return False

    async def _wait_for_playback(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            smtc_state = await self.smtc.read()
            if smtc_state is not None and smtc_state.playing:
                return True
            await asyncio.sleep(0.2)
        return False

    async def _wait_for_music(self, timeout: float = 10.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            media, smtc_state, _ = await self._sample()
            if (
                smtc_state is not None
                and smtc_state.playing
                and not self.detector.matches(media)
            ):
                return True
            await asyncio.sleep(0.2)
        return False

    async def _ensure_next_track(self, previous_track: str) -> None:
        media, smtc_state, _ = await self._sample()
        if smtc_state is None or not smtc_state.playing or self.detector.matches(media):
            return
        if ad_identity(media) != previous_track:
            return
        log.info("Restart resumed the previous track; skipping to the next one")
        if not await self.smtc.next():
            self.window_ops.send_media_key(VK_MEDIA_NEXT_TRACK)
        if not await self._wait_for_music():
            log.warning("Next track did not start")

    async def _mute_for_ad(self) -> bool:
        """Mute Spotify for the current ad without overriding a manual mute."""
        if self._muted_for_fallback:
            return True
        already_muted = await asyncio.to_thread(self.audio_ops.is_muted)
        if already_muted:
            log.debug("Spotify is already muted; leaving it alone")
            return False
        if await asyncio.to_thread(self.audio_ops.set_muted, True):
            self._muted_for_fallback = True
            return True
        return False

    async def _fallback(self) -> None:
        self._set_state(State.FALLBACK)
        policy = self.config.restart.fallback
        if policy == "next":
            log.info("Fallback: sending Next")
            if not await self.smtc.next():
                self.window_ops.send_media_key(VK_MEDIA_NEXT_TRACK)
        elif policy == "mute":
            log.info("Fallback: muting Spotify")
            await self._mute_for_ad()
        elif policy == "wait":
            log.info("Fallback: waiting for the ad to finish")
        else:
            log.info("Fallback: none")

        if (
            self.config.audio.mute_fallback
            and policy != "mute"
            and not self._muted_for_fallback
            and await self._mute_for_ad()
        ):
            log.info("Fallback: muted Spotify until the ad ends")
